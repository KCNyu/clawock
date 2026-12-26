"""Exercise the same GIF gate used by screenshot-refresh before publication."""
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from clawock.publish import artifacts
from ops.ci.gif_smoothness import (
    GIF_PATH, MAX_VELOCITY_STEP_PX_PER_S, MIN_MOTION_RATIO,
    analyze_gif_smoothness, assert_gif_smoothness,
)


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
