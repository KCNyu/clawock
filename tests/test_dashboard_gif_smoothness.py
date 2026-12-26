"""Smoothness regression gate for the committed README dashboard GIF.

Guards against regressing back to the legacy 36-frame walkthrough (9% motion
share, 291 px/s velocity jumps). Metrics follow the r11 audit methodology:
- validate_gif enforces >= 120 frames, >= 12_000 ms total duration, and every
  frame duration > 0 ms.
- motion share (frames with duration <= 100 ms) >= 40% of total runtime.
- single-frame maximum vertical velocity step between consecutive moving frames
  <= 120 px/s.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

from clawock.publish import artifacts

ROOT = Path(__file__).resolve().parents[1]
GIF_PATH = ROOT / "site" / "assets" / "dashboard.gif"

MIN_MOTION_RATIO = 0.40
MAX_VELOCITY_STEP_PX_PER_S = 120.0
MOTION_FRAME_MS_CEILING = 100


def _best_vertical_shift(prev_rows: np.ndarray, cur_rows: np.ndarray, max_shift: int = 60) -> int:
    """Vertical shift in [-max_shift, max_shift] maximizing row-mean correlation."""
    best_shift = 0
    best_corr = 0.0
    n = prev_rows.shape[0]
    limit = min(max_shift, n - 2)
    for shift in range(-limit, limit + 1):
        if shift == 0:
            corr = 0.0
        elif shift > 0:
            x = prev_rows[:-shift]
            y = cur_rows[shift:]
            sx, sy = float(x.std()), float(y.std())
            corr = float(np.corrcoef(x, y)[0, 1]) if sx > 1e-6 and sy > 1e-6 else 0.0
        else:
            x = prev_rows[-shift:]
            y = cur_rows[:shift]
            sx, sy = float(x.std()), float(y.std())
            corr = float(np.corrcoef(x, y)[0, 1]) if sx > 1e-6 and sy > 1e-6 else 0.0
        if corr > best_corr:
            best_corr = corr
            best_shift = shift
    return best_shift


def analyze_gif_smoothness(path: Path) -> dict:
    """Decode every GIF frame with Pillow and measure motion share and velocity steps."""
    durations: list[int] = []
    velocities: list[float] = []
    prev_gray: np.ndarray | None = None
    prev_rows: np.ndarray | None = None

    with Image.open(path) as im:
        n_frames = getattr(im, "n_frames", 1)
        for idx in range(n_frames):
            im.seek(idx)
            dur = int(im.info.get("duration", 0))
            durations.append(dur)
            gray = np.asarray(im.convert("L"), dtype=np.float32)
            rows = gray.mean(axis=1)
            if prev_gray is not None and prev_rows is not None and dur > 0:
                changed_frac = float((np.abs(gray - prev_gray) > 12.0).mean())
                if changed_frac > 0.01:
                    shift = _best_vertical_shift(prev_rows, rows)
                    velocities.append(abs(shift) * 1000.0 / dur)
            prev_gray = gray
            prev_rows = rows

    total_ms = sum(durations)
    motion_ms = sum(d for d in durations if d <= MOTION_FRAME_MS_CEILING)
    motion_ratio = (motion_ms / total_ms) if total_ms > 0 else 0.0
    velocity_steps = [
        abs(velocities[i + 1] - velocities[i]) for i in range(len(velocities) - 1)
    ]
    max_velocity_step = max(velocity_steps) if velocity_steps else 0.0
    return {
        "frames": len(durations),
        "durations": durations,
        "total_ms": total_ms,
        "motion_ms": motion_ms,
        "motion_ratio": motion_ratio,
        "moving_transitions": len(velocities),
        "max_velocity_step": max_velocity_step,
    }


def assert_gif_smoothness(path: Path) -> dict:
    """Enforce both validate_gif and the motion/velocity smoothness thresholds."""
    artifacts.validate_gif(path)
    metrics = analyze_gif_smoothness(path)
    assert metrics["motion_ratio"] >= MIN_MOTION_RATIO, (
        f"{path}: motion share {metrics['motion_ratio']:.1%} < {MIN_MOTION_RATIO:.0%} "
        f"({metrics['motion_ms']} ms / {metrics['total_ms']} ms)"
    )
    assert metrics["max_velocity_step"] <= MAX_VELOCITY_STEP_PX_PER_S, (
        f"{path}: max velocity step {metrics['max_velocity_step']:.1f} px/s "
        f"> {MAX_VELOCITY_STEP_PX_PER_S:.1f} px/s"
    )
    return metrics


def _make_scrolling_gif(
    path: Path,
    offsets: list[int],
    durations: list[int],
    *,
    width: int = 320,
    height: int = 520,
) -> Path:
    """Build a synthetic vertically scrolling GIF with sharp horizontal bands."""
    canvas_h = height + max(offsets, default=0) + 80
    strip = Image.new("L", (width, canvas_h), 245)
    draw = ImageDraw.Draw(strip)
    # Deterministic asymmetric horizontal bands so row-mean correlation recovers shift uniquely.
    y = 20
    band = 0
    while y < canvas_h - 40:
        h = 10 + (band * 7) % 19
        shade = 35 if band % 2 == 0 else 110
        draw.rectangle((16, y, width - 16, y + h), fill=shade)
        y += h + 14 + (band * 11) % 23
        band += 1

    frames = [strip.crop((0, off, width, off + height)).convert("P") for off in offsets]
    frames[0].save(
        path, "GIF", save_all=True, append_images=frames[1:],
        duration=durations, loop=0, optimize=False,
    )
    if path.stat().st_size < 300_000:
        with path.open("ab") as fh:
            fh.write(b"\x00" * (300_000 - path.stat().st_size))
    return path


def test_committed_dashboard_gif_passes_smoothness_gate():
    metrics = assert_gif_smoothness(GIF_PATH)
    assert metrics["frames"] >= 120
    assert metrics["total_ms"] >= 12_000
    assert all(d > 0 for d in metrics["durations"])
    assert metrics["motion_ratio"] >= MIN_MOTION_RATIO
    assert metrics["max_velocity_step"] <= MAX_VELOCITY_STEP_PX_PER_S


def test_legacy_36_frame_gif_fails_validate_and_smoothness_gates(tmp_path):
    # Reproduces the legacy 36-frame cadence: 6 tabs x (1250ms hold + 4x50ms 15-18px jumps + 700ms hold).
    offsets: list[int] = []
    durations: list[int] = []
    for _tab in range(6):
        offsets.extend([0, 6, 21, 39, 54, 60])
        durations.extend([1250, 50, 50, 50, 50, 700])
    gif = _make_scrolling_gif(tmp_path / "legacy36.gif", offsets, durations)

    with pytest.raises(AssertionError, match="expected >= 120"):
        artifacts.validate_gif(gif)
    metrics = analyze_gif_smoothness(gif)
    assert metrics["motion_ratio"] < MIN_MOTION_RATIO
    assert metrics["max_velocity_step"] > MAX_VELOCITY_STEP_PX_PER_S


def test_smoothness_gate_rejects_low_motion_share(tmp_path):
    # 120 frames, >=12s total, smooth 3px steps, but >60% spent on long holds (>100ms).
    offsets = [i * 3 for i in range(120)]
    durations = [500 if i % 4 == 0 else 50 for i in range(120)]
    gif = _make_scrolling_gif(tmp_path / "low_motion.gif", offsets, durations)

    with pytest.raises(AssertionError, match="motion share"):
        assert_gif_smoothness(gif)


def test_smoothness_gate_rejects_velocity_spike(tmp_path):
    # 120 frames, >=12s total, >=40% motion share, with a sudden 18px/60ms jump (300 px/s).
    offsets = [0]
    for i in range(1, 120):
        step = 18 if i == 41 else 3
        offsets.append(offsets[-1] + step)
    # 90 * 60ms (5400ms) + 30 * 240ms (7200ms) = 12600ms (42.9% motion).
    # Frame 41 has duration 60ms -> 300 px/s vs adjacent 50 px/s => step 250 px/s > 120.
    durations = [240 if i % 4 == 0 else 60 for i in range(120)]
    gif = _make_scrolling_gif(tmp_path / "velocity_spike.gif", offsets, durations)

    with pytest.raises(AssertionError, match="max velocity step"):
        assert_gif_smoothness(gif)
