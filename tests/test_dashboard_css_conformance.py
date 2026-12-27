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
    assert len(checked) == 40
    assert {"--page-light", "--canvas-band", "--book-light", "--pnl-light", "--glass-hover", "--glass-press"} <= checked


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
    assert "--elev-1" not in CSS and "--elev-2" not in CSS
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


def test_r117_r121_float_surfaces_and_zero_root_duplicates():
    """P1-5 / P1-7 / P2-4 / P2-11: all floating layers share the topbar exemplar
    material without scale() entrances or root-scope duplicate definitions."""
    css_nc = re.sub(r"/\*.*?\*/", "", CSS, flags=re.S)
    # 1. Zero root-scope duplicates for floating layers & selector controls.
    root_sels = {}
    depth, buf = 0, []
    for ch in css_nc:
        if ch == "{":
            if depth == 0:
                header = "".join(buf).strip()
                if header and not header.startswith("@"):
                    parts, cur, parens = [], [], 0
                    for c in header:
                        if c == "(":
                            parens += 1
                        elif c == ")":
                            parens -= 1
                        if c == "," and parens == 0:
                            parts.append(re.sub(r"\s+", " ", "".join(cur).strip()))
                            cur = []
                        else:
                            cur.append(c)
                    if cur:
                        parts.append(re.sub(r"\s+", " ", "".join(cur).strip()))
                    for sel in parts:
                        root_sels[sel] = root_sels.get(sel, 0) + 1
                buf = []
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                buf = []
        elif depth == 0:
            buf.append(ch)
    float_keys = (
        "site-menu", "view-menu", "cw-popover", "cw-spark-tip",
        "cw-cmdk", "native-equity-tooltip", "risk-dd-tooltip", ".seg",
    )
    dups = {
        sel: count for sel, count in root_sels.items()
        if count > 1 and any(k in sel for k in float_keys)
    }
    assert dups == {}, f"root-scope duplicate float/selector rules: {dups}"

    # 2. All floating layers align to the topbar exemplar (--glass-topbar + radial sheen + --border-strong + --radius).
    for sel in (".site-menu-panel", ".cw-popover", ".cw-spark-tip", ".cw-cmdk", ".cw-toast",
                ".native-equity-tooltip, .risk-dd-tooltip"):
        m = re.search(rf"(?m)^[ \t]*{re.escape(sel)}\s*\{{([^}}]*)\}}", css_nc)
        assert m, f"missing rule for {sel}"
        body = m.group(1)
        assert "var(--glass-topbar)" in body, sel
        assert "radial-gradient(ellipse at top right, var(--glass-lens), transparent 68%)" in body, sel
        assert "var(--border-strong)" in body, sel
        assert "border-radius: var(--radius)" in body or "border-radius:var(--radius)" in body, sel
        assert "scale(" not in body, f"{sel} must not use scale() entrance"

    # 2b. Drawer aligns with spec R-22 (saturate(135%) + --border-strong).
    drawer = css_nc.split(".cw-drawer {", 1)[1].split("}", 1)[0]
    assert "blur(10px) saturate(135%)" in drawer and "145%" not in drawer
    assert "var(--border-strong)" in drawer

    # 3. No scale() on .cw-popover.is-open or floating entrance keyframes (R-121).
    pop_open = css_nc.split(".cw-popover.is-open{", 1)[1].split("}", 1)[0]
    assert "scale(" not in pop_open
    cmdk_kf = css_nc.split("@keyframes cw-cmdk-in", 1)[1].split("}", 1)[0]
    assert "scale(" not in cmdk_kf and "-4px" in cmdk_kf

    # 4. P2-4: Holdings view switch breakpoint folded into the 1023px chain.
    assert "@media (min-width: 1024px) { #book-view{display:none;} }" in CSS
    assert "@media (max-width: 1023px) { #book-view-seg{display:none;} }" in CSS


def test_c53_table_alignment_sort_lens_headings_and_line_height_tiers():
    """P1-8 / P1-9 / P1-10 / P2-15: class-driven table alignment, inner .sort-lbl
    lens, unified h4 sub-headings, and 3-tier unitless line-height scale."""
    css_nc = re.sub(r"/\*.*?\*/", "", CSS, flags=re.S)
    # P1-8: .holdings-table aligns via .num / .txt instead of brittle :nth-child(2).
    assert ".holdings-table th:nth-child(2)" not in css_nc
    assert ".holdings-table th.txt, .holdings-table td.txt" in css_nc
    assert "#book-table th.book-status{text-align:right;}" in css_nc
    assert "#timing-events th{text-align:right;}" in css_nc

    # P1-9: active sort lens attaches to inner .sort-lbl, not full-column .sort-btn.
    assert 'th:is([aria-sort="ascending"], [aria-sort="descending"]) .sort-btn .sort-lbl' in css_nc
    assert 'th:is([aria-sort="ascending"], [aria-sort="descending"]) .sort-btn)' not in css_nc
    render_js = (SITE / "assets/js/dashboard.render.js").read_text(encoding="utf-8")
    assert '<span class="sort-lbl">变化' in render_js
    assert 'lbl.className = "sort-lbl"' in render_js

    # P1-10: peer h4 sub-headings unified to --fs-md / 600 / --lh-heading (1.4).
    camp_h4 = css_nc.split(".add-campaign-leg h4, .campaign-market h4 {", 1)[1].split("}", 1)[0]
    assert "var(--fs-md)" in camp_h4 and "font-weight: 600" in camp_h4 and "var(--lh-heading)" in camp_h4
    assert "var(--mono)" not in camp_h4

    # P1-6 / R-47: strict 3-tier line-height tokens (only >=21px display numbers may use 1..1.2).
    assert THEMES[0]["--lh-tight"] == "1.3"
    assert THEMES[0]["--lh-heading"] == "1.4"
    assert THEMES[0]["--lh-body"] == "1.5"
    allowed_lh = {"var(--lh-tight)", "var(--lh-heading)", "var(--lh-body)", "1.3", "1.4", "1.5"}
    display_fs = ("--fs-xl", "--fs-xxl", "--fs-display")
    bad_lh = []
    for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", css_nc):
        sel = re.sub(r"\s+", " ", m.group(1).strip())
        body = m.group(2)
        if sel.startswith(":root") or sel.startswith("@"):
            continue
        is_display = any(tok in body for tok in display_fs) or "#kpi-floatpct" in sel
        vals = [v.strip() for v in re.findall(r"(?<![-\w])line-height\s*:\s*([^;]+)", body)]
        vals += [v.strip() for v in re.findall(r"(?<![-\w])font\s*:\s*[^;]+/([^\s;]+)", body)]
        for val in vals:
            if val in allowed_lh:
                continue
            if is_display and re.fullmatch(r"1(?:\.\d+)?", val) and 1.0 <= float(val) <= 1.2:
                continue
            bad_lh.append(f"{sel} -> {val}")
    assert bad_lh == [], f"off-scale / px / normal line-height values remain (R-47/C-53): {bad_lh}"


def test_c27_c28_borderless_underline_selection_paradigm_and_chart_zoom_clearance():
    """R-63 / R-64: abolish capsule tracks and solid --glass-lens selection blocks
    across segmented controls, filter tabs, sort headers, disclosure triggers, and
    KPI cards; separate outer .review-switch from inner .traces-sub-switch; keep
    Reflect Daily P&L dataZoom cleanly above the legend."""
    css_nc = re.sub(r"/\*.*?\*/", "", CSS, flags=re.S)

    # 1. Segmented controls & deck dots drop pill track fills and 999px corners.
    seg_track = css_nc.split(".dashboard .panel :is(.deck-dots, .seg) {", 1)[1].split("}", 1)[0]
    assert "background: transparent" in seg_track and "border-radius: 0" in seg_track
    assert "--fill-inset" not in seg_track and "--btn-radius-pill" not in seg_track

    # 2. Unified ink + 2px baseline selection state (no --glass-lens block, no background shorthand reset).
    active_sel = css_nc.split('.seg-btn[aria-pressed="true"],\n.filter-tab[aria-pressed="true"] {', 1)[1].split("}", 1)[0]
    assert "background-color: transparent" in active_sel
    assert "linear-gradient(var(--selected-border), var(--selected-border))" in active_sel
    assert "--glass-lens" not in active_sel
    assert not re.search(r"(?<![-\w])background\s*:", active_sel), "background shorthand would reset background-clip: padding-box"

    # 3. No solid --glass-lens selection fills on disclosure toggles, sort headers, dm-actionbar, add-chip, or selection-slide.
    for selector in (
        ':is(.dbt-more, .pt-fold)[aria-expanded="true"]',
        ':is(.fold-inline, .fold-note)[open] > summary',
        '.dm-actionbar button[aria-pressed="true"]',
        '.holdings-table.signal-matrix thead th:is([aria-sort="ascending"], [aria-sort="descending"]) .sort-btn',
        '.dashboard .panel th:is([aria-sort="ascending"], [aria-sort="descending"]) .sort-btn .sort-lbl',
        '.dashboard #panel-plan .add-counts > button.add-chip[aria-pressed="true"]',
        '.selection-slide',
    ):
        body = css_nc.split(selector + " {", 1)[1].split("}", 1)[0]
        assert "--glass-lens" not in body, f"{selector} still paints a --glass-lens block"

    # 4. Outer .review-switch (rail + --fs-md) vs inner .traces-sub-switch (no rail + --fs-sm).
    outer_rail = css_nc.split(".dashboard .panel .review-switch {", 1)[1].split("}", 1)[0]
    assert "border-bottom: 1px solid var(--border-subtle)" in outer_rail and "width: 100%" in outer_rail
    outer_btn = css_nc.split(".dashboard .review-switch .seg-btn {", 1)[1].split("}", 1)[0]
    assert "font-size: var(--fs-md)" in outer_btn
    inner_btn = css_nc.split(".traces-sub-switch .seg-btn{", 1)[1].split("}", 1)[0]
    assert "font-size:var(--fs-sm)" in inner_btn and "var(--text-tertiary)" in inner_btn

    # 5. Reflect Daily P&L slider sits cleanly above the legend (no bottom-band collision).
    charts_js = (SITE / "assets/js/dashboard.charts.js").read_text(encoding="utf-8")
    m_zoom = re.search(r"function chartDataZoom\(start,\s*bottom\s*=\s*(\d+)\)", charts_js)
    m_leg = re.search(r"legend:\s*\{\s*data:\s*\[`\$\{period\} P&L`,\s*cumName\],\s*textStyle:\s*\{[^}]*\},\s*bottom:\s*(\d+)", charts_js)
    assert m_zoom and m_leg, "missing Daily P&L dataZoom or legend bottom offset"
    assert int(m_zoom.group(1)) - int(m_leg.group(1)) >= 32, (
        f"dataZoom bottom ({m_zoom.group(1)}) too close to legend bottom ({m_leg.group(1)})"
    )


def test_r24_deblocked_surfaces_and_filled_block_budget():
    """R-24 / C-51 (P1-1): remove non-semantic grey blocks across Overview,
    Signals, Plan, and table headers; restrict --fill-inset-2 to functional
    tracks/n-a/sparkline/skeletons; enforce spec same-screen filled block cap."""
    css_nc = re.sub(r"/\*.*?\*/", "", CSS, flags=re.S)
    assert "同屏实底色块上限 ≤ 3 处" in SPEC

    # 1. --fill-inset-2 is restricted strictly to tracks, n/a cells, sparkline area, and skeletons.
    allowed_fill_inset_2 = {
        ".mkt-bar", ".dm-skel-bar", ".dm-skel > div", ".deck-card .hl-mv-bar",
        ".tr-t1.na", ".tr-align.na", ".spark-area",
    }
    used_fill_inset_2 = {
        re.sub(r"\s+", " ", m.group(1).strip())
        for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", css_nc)
        if "var(--fill-inset-2)" in m.group(2)
    }
    assert used_fill_inset_2 <= allowed_fill_inset_2, (
        f"disallowed --fill-inset-2 grey blocks: {sorted(used_fill_inset_2 - allowed_fill_inset_2)}"
    )

    # 2. Overview rail, hl-chip, market-cell, Signals macro-pill, Plan add-chip sit on transparent paper + hairlines.
    for selector, expected in (
        (".hero-rail summary{", ("background:transparent", "border-top:1px solid var(--border-subtle)")),
        (".dashboard #hero-rail .hero-rail-cell{", ("background:transparent", "border-top:1px solid var(--border-subtle)")),
        (".deck-card .hl-chip {", ("background: transparent", "border-top: 1px solid var(--border-subtle)")),
        (".overview-market .market-cell{", ("background:transparent", "border-left:1px solid var(--border-subtle)")),
        (".macro-pill {", ("background: transparent", "border-top: 1px solid var(--border-subtle)")),
        ("button.macro-pill.is-zero {", ("background-color: transparent",)),
        (".dashboard #panel-plan .add-counts > .add-chip {", ("background: transparent", "border-top: 1px solid var(--border-subtle)")),
    ):
        body = css_nc.split(selector, 1)[1].split("}", 1)[0]
        for token in expected:
            assert token in body, f"{selector} missing {token}"
        assert "--fill-inset" not in body and "--surface-0" not in body, f"{selector} still carries a grey fill"

    # 3. Table headers drop grey bars (transparent for non-sticky, opaque canvas --bg for sticky masking).
    assert ".dashboard .panel th{background-color:transparent;font-size:var(--fs-xs);}" in css_nc
    for sticky_head in (".holdings-table thead th {", "#book-table thead th {", ".dm-board thead th {"):
        body = css_nc.split(sticky_head, 1)[1].split("}", 1)[0]
        assert "background: var(--bg)" in body, sticky_head
        assert "--fill-inset" not in body, sticky_head

    # 4. Track slot .mkt-bar drops double-encoded border (C-51).
    mkt_bar = css_nc.split(".mkt-bar{", 1)[1].split("}", 1)[0]
    assert "border:0" in mkt_bar and "border:1px" not in mkt_bar


def test_r60_r69_primary_boundary_ghost_hover_and_topbar_alignment():
    """R-60 / R-69 / C-24 / C-32 (P1-2 / P1-3 / P1-4): primary button carries
    a semantic border (documented in spec R-60), button hover never paints a
    --glass-track wash, and >=1280px topbar uses a two-row grid without the
    hardcoded 320px tab margin."""
    css_nc = re.sub(r"/\*.*?\*/", "", CSS, flags=re.S)

    # P1-2: spec defines .btn--primary / --btn-bg-1 / --btn-border-1 and CSS applies it in both themes.
    assert ".btn--primary" in SPEC and "--btn-bg-1" in SPEC and "--btn-border-1" in SPEC
    assert THEMES[0]["--btn-border-1"] == "color-mix(in srgb, var(--accent) var(--tint-edge), transparent)"
    assert THEMES[1]["--btn-border-1"] == "var(--selected-border)"
    primary = css_nc.split(".btn--primary {", 1)[1].split("}", 1)[0]
    assert "border-color: var(--btn-border-1)" in primary

    # P1-3: button hover never uses --glass-track wash; ghost hover uses text + 2px hairline indicator.
    assert THEMES[0]["--btn-bg-2-hover"] == "transparent"
    assert THEMES[0]["--btn-bg-3-hover"] == "transparent"
    ghost_hover = css_nc.split('.btn--ghost:hover:not(:disabled):not([aria-disabled="true"]) {', 1)[1].split("}", 1)[0]
    assert "background-color: transparent" in ghost_hover and "--glass-track" not in ghost_hover
    assert "body .btn--danger:hover:enabled" in css_nc
    danger_hover = css_nc.split("body .btn--danger:hover:enabled {", 1)[1].split("}", 1)[0]
    assert "--glass-track" not in danger_hover

    # P1-4: >=1280px topbar drops the hardcoded 320px margin and 1-row grid overlap.
    assert "margin-left:320px" not in css_nc and "margin-left: 320px" not in css_nc
    assert "grid-area: 1 / 1" not in css_nc
    assert "grid-row: 2;" in css_nc
    # Open site-menu trigger keeps its --glass-lens fill even while pointer hovers it.
    assert ".site-menu[open] > .site-menu-btn.btn--secondary:hover:not(:disabled)" in css_nc


def test_p2_polish_pack_contracts():
    """R4/R3 P2 polish pack: semantic negative chart bars/lines, balanced Plan
    dual columns & Reflect KPI weights, equal market cards, unified 5-tab
    entrance & fold translateY reveal, upright transparent empty states,
    390px #timing-events cardification, prose measure cap, and CJK paren nowrap."""
    css_nc = re.sub(r"/\*.*?\*/", "", CSS, flags=re.S)
    charts_js = (SITE / "assets/js/dashboard.charts.js").read_text(encoding="utf-8")
    core_js = (SITE / "assets/js/dashboard.core.js").read_text(encoding="utf-8")

    # 1. Negative chart values use semantic --negative, never --accent blue.
    assert "ctx.strokeStyle = last.val >= 0 ? pos : neg;" in charts_js
    assert "ctx.fillStyle = last.val >= 0 ? pos : neg;" in charts_js
    assert "color: v < 0 ? red : posColor" in charts_js

    # 2. Plan dual-column balance (5fr/6fr), Reflect KPI hierarchy (24/21/17px), equal market split.
    assert "grid-template-columns: minmax(0, 5fr) minmax(0, 6fr)" in css_nc
    assert "#curve-card #kpi-floatpct{font-size:var(--fs-xxl);line-height:1.15;}" in css_nc
    assert "#curve-card .kpi-grid:not(.kpi-grid--sub) .kpi-cell .val{font-size:var(--fs-xl);line-height:1.2;}" in css_nc
    assert ".mkt-cards{display:grid;grid-template-columns:repeat(2, minmax(0, 1fr));gap:var(--space-3);}" in css_nc

    # 3. Unified 5-tab subtle entrance & fold reveal displacement (both gated by reduced-motion).
    assert ".dashboard .panel.active > :is(.section-group, .book-group, .reading-fold)" in css_nc
    assert ":is(.section-group, .book-group, .reading-fold):nth-of-type" not in css_nc
    assert ":nth-child(2 of .section-group,.book-group,.reading-fold)" in css_nc
    assert "@keyframes fold-reveal { from { opacity: 0; transform: translateY(-4px); } }" in css_nc
    assert "animation: fold-reveal var(--duration-enter) var(--ease-out) backwards;" in css_nc

    # 4. Upright transparent empty state (no italic, no grey fill, no shadow, no floating global border-top).
    m_empty = re.search(r"(?m)^\s*\.empty-state\{([^}]*)\}", css_nc)
    assert m_empty, "missing base .empty-state rule"
    empty = m_empty.group(1)
    assert "font-style:normal" in empty and "italic" not in empty
    assert "border-top" not in empty
    # P2-04b: .kpi-grid--sub shares the card block with primary KPIs without an extra hairline.
    m_sub_kpi = re.search(r"(?m)^\s*\.kpi-grid--sub\{([^}]*)\}", css_nc)
    assert m_sub_kpi and "border-top" not in m_sub_kpi.group(1)
    # P2-02: view-switching .seg--views carries a subtle bottom rail distinct from filter .seg.
    assert ".dashboard .panel .seg.seg--views" in css_nc
    # P2-12 / P2-13 / P2-14: narrow-screen fold summary wrap, 320px left-edge tab alignment, 44px footer links.
    assert ".dashboard .topbar .tabs{margin-left:0;margin-right:-6px;}" in css_nc
    assert ".site-footer-links details > a{min-height:var(--btn-h-touch);}" in css_nc

    # 5. Narrow-screen #timing-events cardification, prose measure cap, and CJK status paren nowrap.
    assert "#timing-events .delta-table td::before{content:attr(data-label);}" in css_nc
    assert ".add-why,.lg-reading{max-width:65ch;}" in css_nc
    assert "u-white-space-nowrap" in core_js


def test_g7_continuous_canvas():
    assert "G-7 同色通透光影" in SPEC
    assert "--paper-surface" not in CSS


def test_font_weight_scale_and_topbar_single_separator():
    """Font weights stay within {400, 500, 600, 700} (no 650/760 or UA bolder->900);
    topbar uses 1px --border-subtle bottom hairline only with --shadow-topbar retired."""
    css_nc = re.sub(r"/\*.*?\*/", "", CSS, flags=re.S)
    assert "b, strong{font-weight:700;}" in css_nc
    allowed_weights = {"400", "500", "600", "700", "inherit"}
    off_fw = [
        val for val in re.findall(r"(?<![-\w])font-weight\s*:\s*([^;}\s]+)", css_nc)
        if val not in allowed_weights
    ]
    assert off_fw == [], f"off-scale font-weight declarations: {off_fw}"
    off_short = [
        val for val in re.findall(r"(?<![-\w])font\s*:\s*(\d{3})\b", css_nc)
        if val not in allowed_weights
    ]
    assert off_short == [], f"off-scale font shorthand weights: {off_short}"

    assert "--shadow-topbar" not in css_nc
    topbar = css_nc.split(".topbar {", 1)[1].split("}", 1)[0]
    assert "border-bottom: 1px solid var(--border-subtle)" in topbar
    assert "box-shadow: none" in topbar
    body_topbar = css_nc.split("body .topbar {", 1)[1].split("}", 1)[0]
    assert "border-bottom-color: var(--border-subtle)" in body_topbar
    assert "box-shadow: none" in body_topbar
    assert "顶栏（`.topbar`）仅用单条 1px `--border-subtle` 底发丝线分隔正文并固定 `box-shadow: none`" in SPEC
