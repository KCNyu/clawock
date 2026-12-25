"""Dashboard CSS specification — source checks complementary to the engine probes."""
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"
CSS = (SITE / "assets/css/dashboard.css").read_text(encoding="utf-8")
SPEC = (ROOT / "docs/design/dashboard-css-spec.md").read_text(encoding="utf-8")
HTML = (SITE / "index.html").read_text(encoding="utf-8")
JS = sorted((SITE / "assets/js").glob("dashboard.*.js"))
THEMES = [
    dict(re.findall(r"(--[\w-]+):\s*([^;]+);", body))
    for body in re.findall(r":root\s*\{([^{}]+)\}", CSS)[:2]
]


def test_c03_c35_theme_values_match_spec():
    table = SPEC.split("### 2.9 ")[1].split("### 2.10 ")[0]
    checked = set()
    for line in table.splitlines():
        if not line.startswith("| `--"):
            continue
        _, role, dark, light, *_ = line.split("|")
        keys = re.findall(r"`([\w.-]+)`", role)
        if keys == ["--viz-1..6"]:
            keys = [f"--viz-{i}" for i in range(1, 7)]
        for key in keys:
            if not key.startswith("--"):
                prefix = "--text" if keys[0] == "--text-primary" else keys[0]
                keys[keys.index(key)] = prefix + key
        for theme, cell in zip(THEMES, (dark, light), strict=True):
            for name, value in zip(keys, re.findall(r"`([^`]+)`", cell), strict=True):
                assert theme[name].replace(" ", "").lower() == value.lower(), name
                checked.add(name)
    assert len(checked) == 34


def test_c03_c16_c17_c18_type_and_motion_scales():
    sizes = {k: v for k, v in THEMES[0].items() if k.startswith("--fs-")}
    expected = dict(re.findall(r"`(--fs-[a-z]+)` (clamp\([^)]+\)|\d+px)", SPEC))
    assert len(set(sizes.values())) == len(expected) == 7
    assert {k: v.replace(" ", "") for k, v in sizes.items()} == expected
    durations = set(re.findall(r"`(--duration-[a-z]+)` (\d+)", SPEC))
    assert len(durations) == 8
    for key, ms in durations:
        assert THEMES[0][key] == ms + "ms"
    assert not re.search(r"font-size:\s*\.?\d+[\d.]*(?:px|em)\b", CSS)


@pytest.mark.parametrize("path", [SITE / "index.html", *JS])
def test_c02_c06_c13_c17_c38_template_styles(path):
    source = path.read_text(encoding="utf-8")
    for text in (CSS, source):
        assert not re.search(
            r"--(?:accent-2|fs-micro|line-[12]|glass-border(?:-hover|-strong)?|"
            r"field-border|control-border|border)(?![\w-])", text
        )
    for style in re.findall(r'\bstyle="([^"]*)"', source):
        # Initial visibility is synchronized with style.display by the renderers.
        assert not re.search(r"(?:^|;)\s*(?:color|font|margin|padding|background|border)[\w-]*:", style)
    assert not re.search(r"\.style\.(?:color|fontSize|margin|padding|background|border|cssText)\s*=", source)


def test_c05_c06_c08_c11_c12_surfaces_and_status():
    for theme in THEMES:
        assert re.fullmatch("#[a-fA-F0-9]{6}", theme["--surface-1"])
        for role in ("panel", "card", "deck", "thin", "verdict"):
            assert theme[f"--glass-{role}"] == "var(--surface-1)"
    assert "--viz-2)" not in CSS
    assert ".kpi-cell:has(.val.neg) .lbl" not in CSS
    assert "#guardrail-list .risk-alert.is-elev::before" not in CSS
    for selectors, body in re.findall(r"([^{}]+)\{([^{}]+)\}", re.sub(r"/\*.*?\*/", "", CSS, flags=re.S)):
        if re.search(r"var\(--elev-[12]\)", body):
            assert all(".overview-command" in selector for selector in selectors.split(",")), selectors
    sheet = CSS.split(".card, .dashboard .panel :is(.section-group, .book-group) {", 1)[1].split("}", 1)[0]
    assert "background: transparent;" in sheet and "border-radius: 0;" in sheet and "box-shadow: none;" in sheet
    assert ".dashboard .panel:not(#panel-hero) > :is(.book-group, .section-group)::before" in CSS
    assert ".dashboard .panel:not(#panel-hero) > .section-group ~ .section-group::before{content:none;}" in CSS
    assert ".dashboard .panel:not(#panel-hero) > .section-group ~ .section-group{border-top:1px solid var(--border-subtle);}" in CSS
    assert ".dashboard .panel :is(.deck-dots, .seg) {" in CSS
    assert "#equity-bench-toggles" not in CSS
    assert ".add-counts > .add-chip::before" not in CSS
    for selector in (
        ".dashboard #guardrail-list .risk-alert.is-elev {",
        ".dashboard #panel-reflect .mkt-card {",
        "#changes :is(.mover-card,.anomaly,.add-campaign-leg){",
    ):
        body = CSS.split(selector, 1)[1].split("}", 1)[0]
        assert "background: transparent" in body or "background:transparent" in body, selector
        assert "border-radius: 0" in body or "border-radius:0" in body, selector
    # P1-3 / P1-4: single reading-section separator rhythm & consolidated overrides.
    assert ".panel:not(#panel-hero) .reading-section + .reading-section" not in CSS
    assert ".dashboard .panel .section-group > .reading-section + .reading-section" not in CSS
    assert len(re.findall(r"(?m)^\s*\.status-banner\s*\{", CSS)) == 1
    assert len(re.findall(r"(?m)^\.dashboard \.topbar \.tabs\{", CSS)) == 1
    assert len(re.findall(r"(?m)^\s*\.verdict-deck \.deck-card:first-child\s*\{", CSS)) == 2
    assert not re.search(r"(?m)^\s*\.verdict-deck\s*\{[^}]*min-height:", CSS)


def test_c15_c21_c22_c25_c26_c29_c30_controls():
    assert not re.search(r"border-radius:\s*[1-5]px\b", CSS)
    assert not re.search(r"\bgap:\s*(?:[23567]|10)px\b", CSS)
    assert THEMES[0]["--btn-h-touch"] == "44px"
    assert not re.search(r"\bmin-height:\s*44px", CSS)
    panels = HTML.split('<section class="panel')[1:]
    assert [panel.count("btn--primary") for panel in panels] == [1, 0, 0, 0, 0, 0]
    assert "add-chip btn" not in (SITE / "assets/js/dashboard.render.js").read_text(encoding="utf-8")
    rule = CSS.split(".dashboard .wf-node > span,", 1)[1].split("}", 1)[0]
    for role in "mkt-chip risk-age tier outcome infl-tag infl-chip infl-who dbt-lbl bear-lbl tr-chip".split():
        assert "." + role in rule
    assert all(token in rule for token in ("--radius-sm", "border: 0", "--fs-xs"))
    dot = CSS.split(".risk-alert .icon {", 1)[1].split("}", 1)[0]
    assert "width: 7px" in dot and "height: 7px" in dot
    assert ".risk-alert.is-elev .icon" not in CSS
