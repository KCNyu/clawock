"""Static contract tests for the Round 8 unified button & field primitive layer."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CSS_PATH = ROOT / "site" / "assets" / "css" / "dashboard.css"
INDEX_PATH = ROOT / "site" / "index.html"
LAYOUT_PATH = ROOT / "site" / "_layouts" / "default.html"
RENDER_JS = ROOT / "site" / "assets" / "js" / "dashboard.render.js"
UI_JS = ROOT / "site" / "assets" / "js" / "dashboard.ui.js"
DECIMAP_JS = ROOT / "site" / "assets" / "js" / "dashboard.decimap.js"
CHARTS_JS = ROOT / "site" / "assets" / "js" / "dashboard.charts.js"

RAW_CSS = CSS_PATH.read_text(encoding="utf-8")
CSS = re.sub(r"/\*.*?\*/", " ", RAW_CSS, flags=re.DOTALL)
RULES = [
    (re.sub(r"\s+", " ", m.group(1).strip()), m.group(2))
    for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", CSS)
]


def test_button_tokens_and_primitives_exist():
    required_tokens = (
        "--btn-radius",
        "--btn-radius-pill",
        "--btn-radius-round",
        "--btn-h-sm",
        "--btn-h-md",
        "--btn-h-lg",
        "--btn-h-touch",
        "--btn-h-icon",
        "--btn-font",
        "--btn-font-sm",
        "--btn-bg-1",
        "--btn-bg-2",
        "--btn-bg-3",
        "--btn-border-2",
        "--btn-shadow",
        "--btn-disabled-ink",
        "--btn-disabled-opacity",
        "--field-bg",
        "--field-border",
        "--field-chevron",
    )
    for token in required_tokens:
        assert f"{token}:" in CSS, f"missing button/field token {token}"

    for cls in (".btn {", ".btn--primary {", ".btn--secondary {", ".btn--ghost {",
                ".btn--icon {", ".btn--pill {", ".btn--sm {", ".btn--lg {",
                ".field {", ".field--select {", ".field--range {"):
        assert cls in CSS, f"missing primitive selector {cls}"


def test_mobile_elliptical_transparent_border_hack_is_removed():
    """Round 8 P0-1 & Criterion #6: never shrink painted button geometry with
    `border-block: 7px solid transparent` or elliptical slash border-radius."""
    assert "border-block: 7px solid transparent" not in CSS
    elliptical = [
        f"{sel} -> {m.group(1).strip()}"
        for sel, body in RULES
        for m in re.finditer(r"border-radius\s*:\s*([^;]+)", body)
        if "/" in m.group(1)
    ]
    assert elliptical == [], f"elliptical border-radius found: {elliptical}"


def test_button_hover_rules_do_not_translate_or_change_opacity():
    """Round 8 Criterion #8: hover feedback on buttons only changes background,
    border-color, or text color — never translateY, translate, or opacity."""
    offenders = []
    for sel, body in RULES:
        if ":hover" not in sel:
            continue
        # Only inspect button/control hover rules (skip non-button dot scale & link bars).
        if ".dm-dot" in sel or ".deck-dot" in sel or "::before" in sel or ".card" in sel:
            continue
        if re.search(r"(?<![-\w])translate\s*:", body):
            offenders.append(f"{sel} uses translate on hover")
        if re.search(r"translateY\(", body):
            offenders.append(f"{sel} uses translateY on hover")
        if re.search(r"(?<![-\w])opacity\s*:", body):
            offenders.append(f"{sel} changes opacity on hover")
    assert offenders == [], "disallowed hover effects:\n  " + "\n  ".join(offenders)


def test_global_disabled_baseline_covers_all_buttons():
    """Round 8 Criterion #10: disabled buttons share opacity <= 0.6 and not-allowed cursor."""
    disabled_rules = [body for sel, body in RULES if "button:disabled" in sel]
    assert disabled_rules, "missing global button:disabled rule"
    body = " ".join(disabled_rules)
    assert "cursor: not-allowed" in body
    assert "var(--btn-disabled-opacity)" in body
    m = re.search(r"--btn-disabled-opacity\s*:\s*([\d.]+)", CSS)
    assert m and float(m.group(1)) <= 0.6


def test_markup_and_renderers_apply_unified_primitives():
    index_html = INDEX_PATH.read_text(encoding="utf-8")
    layout_html = LAYOUT_PATH.read_text(encoding="utf-8")
    render_js = RENDER_JS.read_text(encoding="utf-8")
    ui_js = UI_JS.read_text(encoding="utf-8")
    decimap_js = DECIMAP_JS.read_text(encoding="utf-8")

    # P0-4 & Criterion #16: site-menu trigger uses secondary pill primitive on both templates.
    assert 'class="site-menu-btn btn btn--secondary btn--pill"' in index_html
    assert 'class="site-menu-btn btn btn--secondary btn--pill"' in layout_html

    # P1-7 & Criterion #13: drawer close controls share icon ghost primitive & 18px SVG.
    assert 'class="dm-close btn btn--icon btn--ghost"' in index_html
    assert 'class="cw-drawer-close btn btn--icon btn--ghost"' in index_html
    assert 'id="dm-close"' in index_html and 'id="cw-drawer-close"' in index_html

    # P1-8 & Criterion #17: retry button uses secondary button primitive.
    assert 'retry.className = "panel-load-retry btn btn--secondary btn--sm"' in ui_js
    assert 'class="panel-load-retry btn btn--secondary btn--sm"' in index_html

    # P0-3 dual-class merge: digest-drawer-btn merged into inline-detail-btn.
    assert "digest-drawer-btn" not in render_js

    # P2-1 & P2-2: Briefs search clear button & styled select primitive.
    assert "field-clear btn btn--icon btn--ghost" in layout_html
    assert 'id="book-sort" class="field field--select"' in index_html

    # Shared filter-tab primitive across dashboard, decimap, and briefs.
    assert 'class="filter-tab btn btn--ghost btn--pill"' in render_js
    assert 'class="filter-tab btn btn--ghost btn--pill"' in decimap_js
    assert 'btn.className = "filter-tab btn btn--ghost btn--pill"' in layout_html

    # P3-6: Reflect native equity range slider adopts the .field--range primitive.
    charts_js = CHARTS_JS.read_text(encoding="utf-8")
    assert 'class="field field--range"' in charts_js


def test_p3_wrapup_button_scale_and_edge_contracts():
    """Round 9 P3 wrap-up: lock alias semantics, touch targets, radii, row hover, and mobile tab parity."""
    # P3-7: --btn-radius (10px) & --btn-h-md (32px) resolved values and decoupling comments.
    assert re.search(r"--radius:\s*10px\b", CSS)
    assert re.search(r"--btn-radius:\s*var\(--radius\)", CSS)
    assert re.search(r"--control-height:\s*32px\b", CSS)
    assert re.search(r"--btn-h-md:\s*var\(--control-height\)", CSS)
    assert "decouple to literal 10px" in RAW_CSS
    assert "decouple to 32px" in RAW_CSS

    # P3-3: skip-link joins the 10px button radius and meets 44px touch height on all pages.
    skip_rule = next(body for sel, body in RULES if sel == ".skip-link")
    assert "border-radius: var(--btn-radius)" in skip_rule
    assert "min-height: var(--btn-h-touch)" in skip_rule
    assert "border-radius: var(--radius-sm)" not in skip_rule

    # P3-2: fold summaries share the unified coarse/narrow touch-target rule without duplicate @media.
    assert any(
        ".fold-inline > summary" in sel and ".fold-note > summary" in sel
        and "var(--btn-h-touch)" in body
        for sel, body in RULES
    )
    assert not re.search(
        r"@media\s*\(pointer:\s*coarse\)\s*\{[^{}]*\.fold-inline\s*>\s*summary",
        CSS,
        re.DOTALL,
    )

    # P3-4: .sig-row hover paints the <tr> directly (desktop + <640px card) and .add-cand-row guards inner buttons.
    assert any(sel == ".signal-matrix .sig-row:hover" for sel, _ in RULES)
    assert any(sel == ".holdings-table.signal-matrix tbody tr.sig-row:hover" for sel, _ in RULES)
    assert ".signal-matrix .sig-row:hover > td" not in CSS
    assert ".add-cand-row:hover:not(:has(button:hover))" in CSS
    assert ".add-cand-row:hover:has(button:hover)" in CSS

    # P3-1: .tab-btn keeps 13px (--fs-sm) down to 361px; <=360px ultra-narrow steps down to --fs-xs.
    assert not re.search(
        r"@media\s*\(max-width:\s*(?:1023|400)px\)[^{]*\{[^{}]*\.tab-btn\s*\{[^}]*font-size:\s*var\(--fs-xs\)",
        CSS,
        re.DOTALL,
    )
    assert re.search(
        r"@media\s*\(max-width:\s*360px\)\s*\{\s*\.topbar \.tabs \.tab-btn\s*\{[^}]*font-size:\s*var\(--fs-xs\)",
        CSS,
        re.DOTALL,
    )


def test_stylesheet_size_stays_within_round8_budget():
    """Round 8 Criterion #18: dashboard.css size must not exceed pre-refactor 298,931 bytes."""
    assert CSS_PATH.stat().st_size <= 298931
