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
                ".field {", ".field--select {"):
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


def test_stylesheet_size_stays_within_round8_budget():
    """Round 8 Criterion #18: dashboard.css size must not exceed pre-refactor 298,931 bytes."""
    assert CSS_PATH.stat().st_size <= 298931
