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
import sys

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from clawock.publish import artifacts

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


if __name__ == "__main__":
    print(assert_gif_smoothness(GIF_PATH))
