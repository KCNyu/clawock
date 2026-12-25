"""Overview hero rail: a Dynamic-Island-style compact/expanded metric island.

The rail keeps one primary metric visible by default and expands in place to
the full four-cell breakdown. Native <details>/<summary> carries keyboard,
focus and no-JS behaviour; the script only enhances the height morph and keeps
the open state across same-generation re-renders.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CSS_PATH = ROOT / "site/assets/css/dashboard.css"
HERO = ROOT / "site/assets/js/dashboard.hero.js"
CSS = CSS_PATH.read_text(encoding="utf-8")
JS = HERO.read_text(encoding="utf-8")


def _function_body(name: str) -> str:
    start = JS.index(f"  function {name}(")
    depth = 0
    for index in range(JS.index("{", start), len(JS)):
        if JS[index] == "{":
            depth += 1
        elif JS[index] == "}":
            depth -= 1
            if depth == 0:
                return JS[start:index + 1]
    raise AssertionError(f"unbalanced body for {name}")


def test_rail_uses_native_details_with_one_compact_primary_metric():
    fn = _function_body("renderCommandDeck")
    assert '<details class="hero-rail-island"' in fn
    assert "<summary>" in fn
    assert '<div class="hero-rail-grid">' in fn
    assert '<span class="hr-peek">' in fn
    assert 'const peek = peakCell' in fn
    assert 'label: "距峰值"' in fn and 'label: "美股"' in fn
    # Closed by default; re-renders keep the reader's open state and focus.
    assert 'railWasOpen ? " open" : ""' in fn
    assert "railHadFocus" in fn and 'focus({ preventScroll: true })' in fn


def test_rail_morph_is_gated_on_reduced_motion_and_uses_motion_tokens():
    fn = _function_body("hydrateHeroRailIsland")
    assert "prefers-reduced-motion: reduce" in fn
    assert 'getPropertyValue("--duration-fold")' in fn
    assert 'getPropertyValue("--ease-spring")' in fn
    assert not re.search(r"duration\s*:\s*\d", fn), "duration must come from --duration-fold"
    assert "e.preventDefault()" in fn
    assert "fold.animate(" in fn
    assert "fold._railAnim.cancel()" in fn, "the morph must be interruptible"
    assert "if (!fold.animate) return;" in fn, "keep the native details fallback"


def test_rail_css_contract_and_budget():
    summary = CSS.split(".hero-rail summary{", 1)[1].split("}", 1)[0]
    assert "min-height:var(--btn-h-touch)" in summary
    assert "padding:0" in summary
    assert "border-radius:0" in summary
    assert "background:transparent" in summary
    assert "border-top:1px solid var(--border-subtle)" in summary
    assert "list-style:none" in summary
    assert ".hero-rail summary::-webkit-details-marker{display:none;}" in CSS
    assert ".hero-rail-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));" in CSS
    assert ".hero-rail-grid{grid-template-columns:repeat(2, minmax(0, 1fr));}" in CSS
    assert "#hero-rail{background:transparent;padding:var(--space-2) var(--card-inset) var(--space-3);min-height:64px;}" in CSS
    assert "#hero-rail details:not([open]) .hr-close,#hero-rail details[open] :is(.hr-peek,.hr-open){display:none;}" in CSS
    assert CSS_PATH.stat().st_size <= 285200


def _tokens() -> dict[str, dict[str, str]]:
    css = re.sub(r"/\*.*?\*/", " ", CSS, flags=re.S)
    root = re.search(r":root\s*\{([^{}]*)\}", css).group(1)
    light = re.search(
        r"@media \(prefers-color-scheme: light\)\s*\{\s*:root\s*\{([^{}]*)\}", css).group(1)
    grab = lambda block: dict(re.findall(r"(--[\w-]+)\s*:\s*(#[0-9A-Fa-f]{6})\b", block))
    dark = grab(root)
    return {"dark": dark, "light": {**dark, **grab(light)}}


def _luminance(hex_colour: str) -> float:
    rgb = [int(hex_colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in rgb]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def _contrast(a: str, b: str) -> float:
    high, low = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def test_compact_rail_inks_meet_aa_on_the_canvas_in_both_themes():
    for theme, tokens in _tokens().items():
        surface = tokens["--bg"]
        for ink in ("--text-primary", "--text-secondary", "--text-tertiary",
                    "--positive", "--negative", "--accent-ink"):
            ratio = _contrast(tokens[ink], surface)
            assert ratio >= 4.5, f"{theme} {ink} on --bg is {ratio:.2f}:1"
