#!/usr/bin/env python3
"""assemble_dashboard_gif.py — stitch the cover and per-tab dashboard frames shot
by shoot_dashboard.js into site/assets/dashboard.gif (the README hero animation).

Run right after shoot_dashboard.js:
    node site/tools/shoot_dashboard.js
    python3 site/tools/assemble_dashboard_gif.py

When shoot_dashboard.js writes a 960x540 cover frame (.gifframes/cover.png) plus
one 16:9 first-screen capture per tab (f{0..5}_0.png), this script produces a
clean 7-frame 960x540 walkthrough (1 cover + 6 tabs, <= 1.8 MB) with a pinned
consistent navigation bar across the 6 live views.

When no cover.png is present (e.g. legacy multi-step scroll fixtures), it keeps
the per-tab scroll + horizontal slide transition with the same pinned nav bar.
"""
import glob
import json
import os
import re
import sys
from PIL import Image

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
FRAME_DIR = os.environ.get("FRAME_DIR", os.path.join(ROOT, ".gifframes"))
OUT = os.environ.get("GIF_OUT") or os.path.join(ROOT, "site", "assets", "dashboard.gif")

# Must agree with TABS in site/tools/shoot_dashboard.js and the tab buttons in site/index.html.
TAB_COUNT = 6

OW = 960
COLORS = 128
TWEENS = 4
HOLD_COVER_MS = 2200
HOLD_TOP_MS = 1250
HOLD_TOP_REFLECT_MS = 1650
HOLD_BOTTOM_MS = 700
VSCROLL_MS = 120
SLIDE_MS = 55
MIN_GIF_BYTES = 300_000
MAX_GIF_BYTES = 1_750_000

SEED_GLOBS = [
    os.path.join("site", "assets", "css", "dashboard.css"),
    os.path.join("site", "_layouts", "default.html"),
    os.path.join("site", "assets", "js", "*.js"),
]


def _ui_seed_colors():
    """Exact chromatic hex colors the shipped dashboard sources define."""
    found = set()
    for pattern in SEED_GLOBS:
        for path in glob.glob(os.path.join(ROOT, pattern)):
            try:
                text = open(path, encoding="utf-8", errors="ignore").read()
            except OSError:
                continue
            for hx in re.findall(r"#[0-9a-fA-F]{6}\b", text):
                color = tuple(int(hx[i:i + 2], 16) for i in (1, 3, 5))
                if max(color) - min(color) > 40:
                    found.add(color)
    return sorted(found)


def _ease(t):
    return 4 * t ** 3 if t < 0.5 else 1 - (-2 * t + 2) ** 3 / 2


def _load_tab(i):
    """Ordered, uniform-width frames for tab i (f{i}_0, f{i}_1, …)."""
    paths = glob.glob(os.path.join(FRAME_DIR, f"f{i}_*.png"))
    if not paths:
        print(f"  ✗ no frames for tab {i} (run shoot_dashboard.js first)", file=sys.stderr)
        sys.exit(1)
    paths.sort(key=lambda p: int(re.search(r"_(\d+)\.png$", p).group(1)))
    out = []
    for p in paths:
        im = Image.open(p).convert("RGB")
        out.append(im.resize((OW, int(round(im.height * OW / im.width))), Image.LANCZOS))
    return out


tabs = [_load_tab(i) for i in range(TAB_COUNT)]
VH = tabs[0][0].height
with open(os.path.join(FRAME_DIR, "capture-manifest.json"), encoding="utf-8") as manifest_file:
    manifest = json.load(manifest_file)
chrome = manifest["chrome"]
scale = OW / chrome["width"]
nav_height = round(chrome["height"] * scale)
if not 0 < nav_height < VH or len(chrome["buttons"]) != TAB_COUNT:
    raise ValueError("invalid sticky navigation geometry in capture manifest")
buttons = [tuple(round(box[key] * scale) for key in ("left", "top", "right", "bottom"))
           for box in chrome["buttons"]]

# Pin one navigation bar across tab states so only the active tab highlight changes.
nav_base = tabs[0][0].crop((0, 0, OW, nav_height))
for i, box in enumerate(buttons):
    inactive = tabs[(i + 1) % TAB_COUNT][0].crop(box)
    nav_base.paste(inactive, box[:2])
navs = []
for i, box in enumerate(buttons):
    nav = nav_base.copy()
    nav.paste(tabs[i][0].crop(box), box[:2])
    navs.append(nav)


def _with_nav(frame, nav):
    composed = frame.copy()
    composed.paste(nav, (0, 0))
    return composed


cover_path = os.path.join(FRAME_DIR, "cover.png")
has_cover = os.path.isfile(cover_path)

frames, durations = [], []
if has_cover:
    # 7-frame mode: 1 editorial cover frame + 6 crisp 16:9 tab first-screen frames.
    cover = Image.open(cover_path).convert("RGB").resize((OW, VH), Image.LANCZOS)
    frames.append(cover)
    durations.append(HOLD_COVER_MS)
    for i in range(TAB_COUNT):
        frames.append(_with_nav(tabs[i][0], navs[i]))
        durations.append(HOLD_TOP_REFLECT_MS if i == TAB_COUNT - 1 else HOLD_TOP_MS)
else:
    for i in range(TAB_COUNT):
        seq, nxt_top = tabs[i], tabs[(i + 1) % TAB_COUNT][0]
        for j, fr in enumerate(seq):
            frames.append(_with_nav(fr, navs[i]))
            if j == 0:
                durations.append(HOLD_TOP_REFLECT_MS if i == TAB_COUNT - 1 else HOLD_TOP_MS)
            elif j == len(seq) - 1:
                durations.append(HOLD_BOTTOM_MS)
            else:
                durations.append(VSCROLL_MS)
        out_frame = seq[-1]
        for k in range(1, TWEENS + 1):
            progress = _ease(k / (TWEENS + 1))
            off = int(OW * progress)
            canvas = Image.new("RGB", (OW, VH))
            canvas.paste(out_frame.crop((0, nav_height, OW, VH)), (-off, nav_height))
            canvas.paste(nxt_top.crop((0, nav_height, OW, VH)), (OW - off, nav_height))
            canvas.paste(Image.blend(navs[i], navs[(i + 1) % TAB_COUNT], progress), (0, 0))
            frames.append(canvas)
            durations.append(SLIDE_MS)

# One global palette seeded with the dashboard's exact chromatic colors so accents stay vivid.
# Step down palette size cleanly only if needed to respect the <= 1.8 MB README budget
# while preserving every smooth scroll and eased horizontal slide frame.
_stack = Image.new("RGB", (OW, VH * len(frames)))
for _i, _f in enumerate(frames):
    _stack.paste(_f, (0, VH * _i))
_seeds = _ui_seed_colors()


def _encode(color_budget, dither=Image.Dither.NONE):
    _fill = _stack.quantize(colors=max(24, color_budget - min(len(_seeds), color_budget // 2)),
                            method=Image.MEDIANCUT).getpalette()
    _palette, _seen = [], set()
    _seed_limit = min(len(_seeds), color_budget // 2)
    for _c in _seeds[:_seed_limit] + list(zip(_fill[0::3], _fill[1::3], _fill[2::3])):
        if _c not in _seen:
            _seen.add(_c)
            _palette.append(_c)
    _pal = Image.new("P", (1, 1))
    _flat = [v for _c in _palette[:color_budget] for v in _c]
    _pal.putpalette(_flat + [0] * (768 - len(_flat)))
    q = [f.quantize(palette=_pal, dither=dither) for f in frames]
    q[0].save(OUT, save_all=True, append_images=q[1:],
              duration=durations, loop=0, optimize=True, disposal=1)
    return q


q_frames = _encode(COLORS)
for _fallback_colors in (96, 64, 48):
    if os.path.getsize(OUT) <= MAX_GIF_BYTES:
        break
    q_frames = _encode(_fallback_colors)
# Keep rich gradient rendering when a 7-frame GIF compresses below the validate_gif size floor.
if has_cover and os.path.getsize(OUT) < MIN_GIF_BYTES:
    q_frames = _encode(COLORS, dither=Image.Dither.FLOYDSTEINBERG)
print(f"✓ wrote {OUT} ({os.path.getsize(OUT)//1024} KB, {q_frames[0].size}, {len(q_frames)} frames)")
