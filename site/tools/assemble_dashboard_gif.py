#!/usr/bin/env python3
"""assemble_dashboard_gif.py — stitch the cover and per-tab dashboard frames shot
by shoot_dashboard.js into site/assets/dashboard.gif (the README hero animation).

Run right after shoot_dashboard.js:
    node site/tools/shoot_dashboard.js
    python3 site/tools/assemble_dashboard_gif.py

When shoot_dashboard.js writes a 960x540 cover frame (.gifframes/cover.png) plus
one 16:9 first-screen capture per tab (f{0..5}_0.png), this script produces a
clean 7-frame 960x540 walkthrough (1 cover + 6 tabs) with a pinned
consistent navigation bar across the 6 live views.

Without a cover, play short vertical previews with eased reveals between tabs.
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
COLORS = 256
HOLD_COVER_MS = 2200
HOLD_TOP_MS = 950
HOLD_TOP_REFLECT_MS = 1350
HOLD_BOTTOM_MS = 350
VSCROLL_MS = 50
TWEENS = 10
REVEAL_MS = 40
MIN_GIF_BYTES = 300_000
MAX_GIF_BYTES = 7_500_000
DASHBOARD_CSS = os.path.join(ROOT, "site", "assets", "css", "dashboard.css")


def _parse_css_rgb(value):
    """Parse a CSS #RRGGBB or rgb(r, g, b) color into an (r, g, b) tuple."""
    text = (value or "").strip()
    hex_match = re.fullmatch(r"#([0-9a-fA-F]{6})", text)
    if hex_match:
        raw = hex_match.group(1)
        return tuple(int(raw[i:i + 2], 16) for i in (0, 2, 4))
    rgb_match = re.fullmatch(r"rgb\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)", text, re.I)
    if rgb_match:
        return tuple(int(part) for part in rgb_match.groups())
    raise ValueError(f"unsupported CSS accent color: {value!r}")


def _resolve_seam_color(manifest):
    """Resolve the tab-reveal seam color from the capture manifest or light --accent CSS token."""
    accent = (manifest.get("theme") or {}).get("accent") or manifest.get("accent")
    if accent:
        return _parse_css_rgb(accent)
    css = open(DASHBOARD_CSS, encoding="utf-8").read()
    light_block = css.split("prefers-color-scheme: light", 1)[1]
    match = re.search(r"--accent\s*:\s*([^;]+);", light_block)
    if not match:
        raise ValueError("light-theme --accent token not found in dashboard.css")
    return _parse_css_rgb(match.group(1))


def _quantize_bucket(pixels, n_colors):
    """Quantize a list of RGB tuples into at most n_colors representative entries."""
    if not pixels or n_colors <= 0:
        return []
    step = max(1, len(pixels) // 120_000)
    sampled = pixels[::step]
    w = min(512, len(sampled))
    h = max(1, len(sampled) // w)
    img = Image.new("RGB", (w, h))
    img.putdata(sampled[:w * h])
    pal = img.quantize(colors=n_colors, method=Image.MEDIANCUT).getpalette()
    return list(zip(pal[0::3], pal[1::3], pal[2::3]))[:n_colors]


def _build_palette(key_frames, color_budget):
    """Build a hue-stratified global palette from actual rendered key frames.

    A pure MEDIANCUT on light-mode dashboard frames spends most slots on the large
    ice-blue canvas and drops small-area semantic reds/ambers into neutral grey.
    Reserving balanced sub-budgets for red, amber, green, and vivid blue pixels
    actually present in the frames keeps semantic accents vivid while dedicating
    over half the palette to smooth background gradients and crisp typography.
    """
    stack = Image.new("RGB", (OW, VH * len(key_frames)))
    for idx, frame in enumerate(key_frames):
        stack.paste(frame, (0, VH * idx))

    red_px, amber_px, green_px, blue_px = [], [], [], []
    for frame in key_frames:
        for r, g, b in frame.getdata():
            spread = max(r, g, b) - min(r, g, b)
            if spread < 24:
                continue
            if r - g > 30 and r > b + 20:
                red_px.append((r, g, b))
            elif r >= g > b + 15 and spread >= 28:
                amber_px.append((r, g, b))
            elif g > r + 10 and g >= b:
                green_px.append((r, g, b))
            elif b > r + 25 and spread > 45:
                blue_px.append((r, g, b))

    red_n = max(8, int(color_budget * 0.14)) if red_px else 0
    amber_n = max(6, int(color_budget * 0.10)) if amber_px else 0
    green_n = max(8, int(color_budget * 0.12)) if green_px else 0
    blue_n = max(8, int(color_budget * 0.12)) if blue_px else 0
    base_n = max(24, color_budget - red_n - amber_n - green_n - blue_n)

    base_raw = stack.quantize(colors=base_n, method=Image.MEDIANCUT).getpalette()
    base_cols = list(zip(base_raw[0::3], base_raw[1::3], base_raw[2::3]))[:base_n]
    candidates = (
        _quantize_bucket(red_px, red_n)
        + _quantize_bucket(amber_px, amber_n)
        + _quantize_bucket(green_px, green_n)
        + _quantize_bucket(blue_px, blue_n)
        + base_cols
    )
    palette, seen = [], set()
    for color in candidates:
        if color not in seen:
            seen.add(color)
            palette.append(color)
    if len(palette) < color_budget:
        extra = stack.quantize(colors=color_budget, method=Image.MEDIANCUT).getpalette()
        for color in zip(extra[0::3], extra[1::3], extra[2::3]):
            if color not in seen:
                seen.add(color)
                palette.append(color)
                if len(palette) >= color_budget:
                    break
    # Browser dithering on the bright canvas otherwise consumes most of
    # the GIF budget. Keep hue-specific inks and a few broad paper tones.
    if not has_cover:
        paper = [(245, 246, 248), (255, 255, 255), (237, 243, 251),
                 (216, 221, 228), (229, 234, 241), (203, 215, 240)]
        if color_budget >= 160:
            paper.append((223, 236, 252))
        if seam_color not in paper:
            paper.append(seam_color)
        palette = paper + [color for color in palette if min(color) < 200 and color != seam_color]
    pal = Image.new("P", (1, 1))
    flat = [v for c in palette[:color_budget] for v in c]
    pal.putpalette(flat + [0] * (768 - len(flat)))
    return pal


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
seam_color = _resolve_seam_color(manifest)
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
        seq = tabs[i]
        for j, fr in enumerate(seq):
            frames.append(_with_nav(fr, navs[i]))
            if j == 0:
                durations.append(HOLD_TOP_REFLECT_MS if i == TAB_COUNT - 1 else HOLD_TOP_MS)
            elif j == len(seq) - 1:
                durations.append(HOLD_BOTTOM_MS)
            else:
                durations.append(VSCROLL_MS)
        # A moving seam keeps both pages pixel-aligned. Only the newly
        # exposed strip needs encoding. Include the last-to-first loop.
        following = (i + 1) % TAB_COUNT
        outgoing = frames[-1]
        incoming = tabs[following][0]
        for k in range(1, TWEENS + 1):
            t = k / (TWEENS + 1)
            edge = round(OW * t * t * (3 - 2 * t))
            frame = _with_nav(outgoing, navs[i if t < .5 else following])
            frame.paste(incoming.crop((0, nav_height, edge, VH)), (0, nav_height))
            frame.paste(seam_color, (edge, nav_height, edge + 2, VH))
            frames.append(frame)
            durations.append(REVEAL_MS)


# Sample real endpoints once per tab. Adjacent captures overlap almost entirely.
_key_frames = frames if has_cover else [frame for seq in tabs for frame in (seq[0], seq[-1])]


def _encode(color_budget, dither=Image.Dither.NONE):
    _pal = _build_palette(_key_frames, color_budget)
    q = [f.quantize(palette=_pal, dither=dither) for f in frames]
    q[0].save(OUT, save_all=True, append_images=q[1:],
              duration=durations, loop=0, optimize=True, disposal=1)
    print(f"{color_budget} colors, {len(q)} frames: {os.path.getsize(OUT)} bytes")
    return q


q_frames = _encode(COLORS)
for _fallback_colors in (192, 160, 128, 96):
    if os.path.getsize(OUT) <= MAX_GIF_BYTES:
        break
    q_frames = _encode(_fallback_colors)
# Keep rich gradient rendering when a 7-frame GIF compresses below the validate_gif size floor.
if has_cover and os.path.getsize(OUT) < MIN_GIF_BYTES:
    q_frames = _encode(COLORS, dither=Image.Dither.FLOYDSTEINBERG)
if os.path.getsize(OUT) > MAX_GIF_BYTES:
    raise ValueError(f"dashboard GIF exceeds {MAX_GIF_BYTES} bytes")
if not has_cover and "captures" in manifest:
    # Check playback after GIF quantization (Pillow can coalesce frames).
    captures = manifest["captures"]
    if len(captures) != TAB_COUNT:
        raise ValueError("incomplete walkthrough")
    for seq, capture in zip(tabs, captures):
        offsets = capture["offsets"]
        if (len(offsets) != len(seq) or not 17 <= len(seq) <= 21 or offsets[0] != 0
                or any(b - a not in (4, 8) for a, b in zip(offsets, offsets[1:]))):
            raise ValueError(f"unexpected scroll path: {offsets}")
    with Image.open(OUT) as decoded:
        if decoded.size != (960, 540) or decoded.n_frames != len(durations):
            raise ValueError("walkthrough dimensions or frame count changed")
        for index, delay in enumerate(durations):
            decoded.seek(index)
            if decoded.info["duration"] != delay:
                raise ValueError(f"unexpected delay at {index}")
    print(f"verified {len(durations)} frames in {sum(durations)} ms")
print(f"✓ wrote {OUT} ({os.path.getsize(OUT)//1024} KB, {q_frames[0].size}, {len(q_frames)} frames)")
