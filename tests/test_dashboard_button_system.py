"""Static contract tests for the Round 8 unified button & field primitive layer."""
from __future__ import annotations

import json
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
        "--border-strong",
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
    """Principle 11: disabled buttons use solid color-step tokens (never dimming via
    low opacity) with not-allowed cursor and no shadow."""
    disabled_rules = [body for sel, body in RULES if "button:disabled" in sel]
    assert disabled_rules, "missing global button:disabled rule"
    body = " ".join(disabled_rules)
    assert "cursor: not-allowed" in body
    assert "var(--btn-disabled-bg)" in body
    assert "var(--btn-disabled-border)" in body
    assert "var(--btn-disabled-ink)" in body
    assert "var(--btn-disabled-opacity)" in body
    m = re.search(r"--btn-disabled-opacity\s*:\s*([\d.]+)", CSS)
    assert m and float(m.group(1)) == 1.0


def test_markup_and_renderers_apply_unified_primitives():
    index_html = INDEX_PATH.read_text(encoding="utf-8")
    layout_html = LAYOUT_PATH.read_text(encoding="utf-8")
    render_js = RENDER_JS.read_text(encoding="utf-8")
    ui_js = UI_JS.read_text(encoding="utf-8")
    decimap_js = DECIMAP_JS.read_text(encoding="utf-8")

    # P0-4 & Criterion #16: site-menu trigger uses secondary primitive on both templates.
    assert 'class="site-menu-btn btn btn--secondary"' in index_html
    assert 'class="site-menu-btn btn btn--secondary"' in layout_html
    # Holdings keeps desktop segmented control (#book-view-seg) + mobile popover (#book-view).
    assert '<div class="seg book-view-seg" id="book-view-seg"' in index_html
    assert '<details class="site-menu view-menu" id="book-view">' in index_html
    assert 'id="book-view-trigger"' in index_html
    assert 'aria-controls="book-view-panel"' in index_html
    assert 'id="book-view-panel" role="listbox"' in index_html
    assert "ClawockSelect" not in ui_js and "ClawockSelect" not in render_js
    assert ".cw-select" not in CSS and ".cw-select" not in index_html

    # P1-7 & Criterion #13: single unified drawer close control uses icon ghost primitive & 18px SVG.
    assert 'id="dm-drawer"' not in index_html and 'id="dm-scrim"' not in index_html
    assert 'class="cw-drawer-close btn btn--icon btn--ghost"' in index_html
    assert 'id="cw-drawer-close"' in index_html

    # P1-8 & Criterion #17: retry button uses secondary button primitive.
    assert 'retry.className = "panel-load-retry btn btn--secondary btn--sm"' in ui_js
    assert 'class="panel-load-retry btn btn--secondary btn--sm"' in index_html

    # P0-3 dual-class merge: digest-drawer-btn merged into inline-detail-btn.
    assert "digest-drawer-btn" not in render_js

    # P2-1 & P2-2: Briefs search clear button; Holdings no longer owns a custom select.
    assert "field-clear btn btn--icon btn--ghost" in layout_html

    # Shared borderless filter-tab primitive across dashboard, decimap, and briefs (R-64, no btn--pill capsule).
    assert 'class="filter-tab btn btn--ghost"' in render_js
    assert 'class="filter-tab btn btn--ghost"' in decimap_js
    assert 'btn.className = "filter-tab btn btn--ghost"' in layout_html
    assert "btn--pill" not in index_html
    assert "btn--pill" not in render_js
    assert "btn--pill" not in decimap_js
    assert "btn--pill" not in layout_html

    # P3-6: Reflect native equity range slider adopts the .field--range primitive.
    charts_js = CHARTS_JS.read_text(encoding="utf-8")
    assert 'class="field field--range"' in charts_js


def test_p3_wrapup_button_scale_and_edge_contracts():
    """Round 9 P3 wrap-up: lock alias semantics, touch targets, radii, row hover, and mobile tab parity."""
    # P3-7 & Round 10 P1-1: --btn-radius (10px) & --btn-h-md (30px) resolved values and decoupling comments.
    assert re.search(r"--radius:\s*10px\b", CSS)
    assert re.search(r"--btn-radius:\s*var\(--radius\)", CSS)
    assert re.search(r"--control-height:\s*30px\b", CSS)
    assert re.search(r"--btn-h-md:\s*var\(--control-height\)", CSS)
    assert re.search(r"--btn-h-sm:\s*26px\b", CSS)
    assert re.search(r"--btn-h-lg:\s*34px\b", CSS)
    assert re.search(r"--btn-h-icon:\s*30px\b", CSS)
    assert "decouple to literal 10px" in RAW_CSS
    assert "decouple to 30px" in RAW_CSS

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
    """Round 8 Criterion #18 & native-controls audit: dashboard.css stays tightly bounded.

    Baseline was 298,931 B before Round 8 and 283,982 B after Round 10. The former
    Holdings `.cw-select` listbox and bottom-sheet branch are gone; the remaining
    scrollbar theming, reduced-transparency fallback, and search-cancel suppression
    keep the stylesheet under the same ceiling (<= 285,300 B; the view reveal
    that opens out of the tab cost 213 B and no more).
    """
    assert CSS_PATH.stat().st_size <= 285300


def test_native_controls_audit_contracts():
    """Regression gates for the site-wide native form/interactive controls audit."""
    index_html = INDEX_PATH.read_text(encoding="utf-8")
    hero_js = (ROOT / "site" / "assets" / "js" / "dashboard.hero.js").read_text(encoding="utf-8")
    ui_js = UI_JS.read_text(encoding="utf-8")

    # 1. Only sr-only internal bridge <select>s remain in site/index.html; both stay display:none.
    selects = re.findall(r"<select\b[^>]*>", index_html)
    assert len(selects) == 2, f"unexpected <select> tags: {selects}"
    for tag in selects:
        assert 'class="sr-only"' in tag, f"visible native <select> found: {tag}"
    assert "#book-filter, #dm-ticker { display: none; }" in CSS

    # 2. Holdings view menu delegates to shared site-menu.js listbox contract + keyboard/IME guard.
    assert '<details class="site-menu view-menu" id="book-view">' in index_html
    assert 'id="book-view-trigger" aria-label="持仓显示范围" aria-haspopup="listbox" aria-controls="book-view-panel"' in index_html
    assert index_html.count('role="option"') == 2
    site_menu_js = (ROOT / "site" / "assets" / "js" / "site-menu.js").read_text(encoding="utf-8")
    view_impl = ui_js[ui_js.index('const bookView = document.getElementById("book-view")'):
                      ui_js.index("if (pager) {")]
    assert "wireSiteMenu(bookView" in view_impl and "listbox: true" in view_impl
    assert "positionBookView" not in ui_js and "_menuApi?.floatBounds ||" not in ui_js
    for token in ("ArrowDown", "ArrowUp", "Home", "End", "Escape", "Tab",
                  "isComposing", "229", "aria-selected", "closeMenu(true)", "focus"):
        assert token in site_menu_js, f"shared site-menu.js missing {token}"

    # 3. Command palette & field search inputs suppress native webkit cancel/decoration chrome.
    assert re.search(r"\.cw-cmdk-input\s*\{[^}]*appearance:\s*none", CSS)
    assert "::-webkit-search-cancel-button" in CSS and "::-webkit-search-decoration" in CSS
    assert ".cw-cmdk-input" in CSS.split("::-webkit-search-cancel-button")[0].splitlines()[-1]

    # 4. Reflect range slider thumb scaling is disabled under prefers-reduced-motion.
    assert ".field--range:active::-webkit-slider-thumb" in CSS
    rm_blocks = re.findall(r"@media\s*\(prefers-reduced-motion:\s*reduce\)\s*\{([\s\S]*?)\n\}", CSS)
    assert any(".field--range:active::-webkit-slider-thumb" in b and "transform: none" in b for b in rm_blocks)

    # 5. No bare unstyled <details> in dashboard.hero.js or dashboard.render.js.
    hero_details = re.findall(r"<details\b[^>]*>", hero_js)
    assert hero_details, "expected <details> elements in dashboard.hero.js"
    for tag in hero_details:
        assert "fold-inline" in tag or "hero-rail-island" in tag, (
            f"unstyled native <details> in dashboard.hero.js: {tag}")
    render_js = (ROOT / "site" / "assets" / "js" / "dashboard.render.js").read_text(encoding="utf-8")
    for tag in re.findall(r"<details\b[^>]*>", render_js):
        assert any(cls in tag for cls in ("fold-inline", "reading-fold", "fold-note")), (
            f"unstyled native <details> in dashboard.render.js: {tag}")
    assert ".hero-rail summary{" in CSS
    # R5 interaction diversification contracts (A1-A6):
    # - Reflect secondary KPI strip directly visible (no redundant fold-note)
    # - Decision Map caveat uses ClawockPopover trigger instead of layout-shifting fold
    # - Signals tape card uses borderless .seg switcher; Debates accordion is mutually exclusive
    # - Evidence ledger auto-opens first/warn/bad + provides expand/collapse all
    index_html = INDEX_PATH.read_text(encoding="utf-8")
    assert 'class="kpi-grid kpi-grid--sub"' in index_html
    assert 'data-popover-target="dm-caveat-pop"' in index_html
    assert 'id="tape-view-seg"' in index_html
    assert 'id="changes-summary-meta"' in index_html
    assert 'id="plan-timeline-meta"' in index_html
    # D-1: Overview system status fold stays in DOM and auto-expands only on warn/bad.
    assert 'id="data-health"' in index_html and 'id="health-summary"' in index_html
    assert 'if ((tone === "warn" || tone === "bad") && !fold.dataset.userToggled)' in hero_js
    # D-2: Gold DCA breaks 3-layer fold-inline nesting into ClawockPopover + R-63 .seg switcher.
    assert "fold-inline" not in hero_js, "nested fold-inline disclosures must not remain in dashboard.hero.js"
    assert 'data-popover-target="gold-hist-pop"' in hero_js
    assert 'id="gold-calc-seg"' in hero_js
    assert 'class="wl-more-btn btn btn--ghost btn--sm"' in render_js
    assert 'class="infl-more-btn btn btn--ghost btn--sm"' in render_js
    assert 'button.classList.contains("dbt-toggle")' in render_js
    assert 'lg-toggle-all' in render_js

    # 6. Themed thin scrollbars cover drawers, command palette, and decimap board.
    for cls in (".cw-drawer-body", ".cw-cmdk-list", ".dm-board-wrap"):
        assert cls in CSS and "scrollbar-color: var(--scrollbar-thumb) transparent" in CSS


def test_no_bottom_sheet_or_scrim_controls_remain():
    """C-48: Holdings menus stay anchored popovers at every width."""
    sources = {
        str(path.relative_to(ROOT)): path.read_text(encoding="utf-8")
        for path in (INDEX_PATH, LAYOUT_PATH, CSS_PATH,
                     *sorted((ROOT / "site" / "assets" / "js").glob("dashboard.*.js")))
    }
    banned = (
        'data-placement="sheet"', "cw-select-scrim", "dataset.placement",
        "cw-select-menu", "cw-select-opt", "ClawockSelect", "inset:auto 0 0",
        "#book-sort", "#book-sort-menu", "#book-clear-sort", "#book-filters",
        "site-menu-scrim",
    )
    for label, source in sources.items():
        for token in banned:
            assert token not in source, f"{label} still carries {token}"
    assert "恢复默认排序（需动作优先）" in sources["site/index.html"]


def test_floating_layers_use_one_width_real_top_gap_and_clean_animation():
    """R-119..R-121 / C-50..C-52: one width rule, 8/10px trigger gap, no scrim,
    single non-scaling entrance and no redundant card/header rules."""
    assert "calc(100% + 52px)" not in CSS
    assert "calc(100dvh - 102px)" not in CSS
    assert "site-menu-scrim" not in CSS
    width_rules = [
        (sel, body) for sel, body in RULES
        if ".site-menu-panel" in sel and "::" not in sel
        and re.search(r"(?<![-\w])width\s*:", body)
    ]
    assert len(width_rules) == 1, width_rules
    panel_width = width_rules[0][1]
    for token in ("width: max-content;", "min-width: 140px;",
                  "max-width: min(220px, calc(100dvw - 2 * var(--gutter)));"):
        assert token in panel_width, token
    tops = re.findall(r"top:\s*calc\(100%\s*\+\s*(\d+)px\)", CSS)
    assert set(tops) == {"8", "10"}, tops
    assert "top: calc(100% + 8px); max-height: min(60dvh, 380px); overflow-y: auto;" in CSS
    keyframes = CSS.split("@keyframes site-menu-in", 1)[1].split("}", 1)[0]
    assert "scale(" not in keyframes and "translateY(-4px)" in keyframes
    assert "details[data-opening][open] > :not(summary):not(.site-menu-panel)" in CSS
    assert re.search(
        r"@media \(prefers-reduced-motion: reduce\)\s*\{\s*\.site-menu-panel,\s*\.site-menu-item",
        CSS,
    )
    card_rule = next(
        body for sel, body in RULES
        if sel == ".card, .dashboard .panel :is(.section-group, .book-group)"
    )
    assert "border: 0;" in card_rule
    assert "border: 1px solid var(--card-border)" not in card_rule
    d1 = CSS.split("#book-heat-block,#book-structure-card,#changes {", 1)[1].split("}", 1)[0]
    assert "border-top" not in d1
    thead = CSS.split("#book-table thead th {", 1)[1].split("}", 1)[0]
    assert "border-bottom:1px solid var(--border-subtle);" in thead
    assert "--border-strong" not in thead
    topbar = CSS.split(".topbar {", 1)[1].split("}", 1)[0]
    assert "env(safe-area-inset-right)" in topbar
    assert "env(safe-area-inset-left)" in topbar


def test_eleven_design_principles_contracts():
    """Regression gates for kcn's 11 design principles across Dashboard, Briefs, and FAQ."""
    index_html = INDEX_PATH.read_text(encoding="utf-8")
    layout_html = LAYOUT_PATH.read_text(encoding="utf-8")
    briefs_md = (ROOT / "site" / "briefs.md").read_text(encoding="utf-8")
    hero_js = (ROOT / "site" / "assets" / "js" / "dashboard.hero.js").read_text(encoding="utf-8")
    render_js = RENDER_JS.read_text(encoding="utf-8")
    ui_js = UI_JS.read_text(encoding="utf-8")
    decimap_js = DECIMAP_JS.read_text(encoding="utf-8")
    charts_js = CHARTS_JS.read_text(encoding="utf-8")

    # 1. Occam's razor: no duplicate verdict-deck risk jump, no redundant FAQ TOC, no spotlight glow.
    verdict = index_html.split('id="verdict-deck"', 1)[1].split("</section>", 1)[0]
    assert verdict.count('data-jump-tab="risk"') == 1
    assert verdict.count('data-jump-tab="plan"') == 1
    assert "faq-jump-pills" not in layout_html and "faq-jump-pills" not in CSS
    assert "wireCardSpotlight" not in ui_js and ".is-spot" not in CSS

    # 2 & 5. Reading-page restraint + single focus (no purple glow, no pulsing/breathing halos, <=1 primary).
    assert 'faq-toggle-all btn btn--ghost btn--sm' in layout_html
    assert "--hero-field-b" not in CSS
    assert "risk-breathe" not in CSS and "end-halo" not in CSS
    assert "--risk-glow-crit" not in CSS and "--risk-glow-high" not in CSS
    assert index_html.count("btn--primary") == 1
    assert 'overview-jump btn btn--primary" type="button" data-jump-tab="plan"' in index_html
    assert 'btn--ghost btn--sm" id="dm-reset"' in index_html
    assert 'resetBtn.className = "btn btn--ghost btn--sm"' in layout_html
    assert layout_html.count("btn--primary") <= 1

    # 4. Hierarchy & Apple Round 10 P1-1/P1-2/P1-3/P2-1/P2-2/P3-1:
    #    no outer bordered card wrapping Briefs toolbar; shadow grading; pill restraint;
    #    reading-page ghost chrome; destructive token; separated visual vs touch hit area.
    briefs_bar_rule = next(body for sel, body in RULES if sel == ".briefs-toolbar")
    assert "border:" not in briefs_bar_rule and "background:" not in briefs_bar_rule
    btn_sm_rule = next(body for sel, body in RULES if sel == ".btn--sm")
    assert "box-shadow" not in btn_sm_rule
    assert "--shadow-chip: none" in CSS and "--shadow-surface:" in CSS
    assert "--btn-danger:" in CSS and ".btn--danger {" in CSS
    assert "body[data-page] .topbar .site-menu-btn" in CSS
    assert "body[data-page] .btn" in CSS and "box-shadow: none" in CSS
    assert 'class="tab-btn btn btn--ghost active"' in index_html
    assert "sd-chip btn btn--secondary\"" in render_js
    touch_hit_rule = next(
        (body for sel, body in RULES if ".btn:not(.shadow-toggle):not(.add-chip)" in sel),
        "",
    )
    assert "var(--btn-h-touch)" in touch_hit_rule
    assert "min-width:" in touch_hit_rule and "min-height:" in touch_hit_rule
    assert "position: absolute" not in touch_hit_rule

    # 6 & 7. Intuition first & clear naming: no kickers on Briefs/FAQ, no self-evident UI hints, action+object labels.
    assert "page-kicker" not in briefs_md
    assert "FAQ · Workflow & Scorecard" not in layout_html
    render_code = re.sub(r"//.*", "", render_js)
    for noise in ("点击日期列按当日收益排序", "悬停色段看标的", "关注度 · 点击查看明细",
                  "点击标的开抽屉", "悬停预览依据，点行开抽屉"):
        assert noise not in index_html and noise not in render_code
    assert ">重试<" in index_html
    assert ">展开全部信号<" in index_html and ">重置筛选<" in index_html
    assert "展开全部问题" in layout_html and "收起全部问题" in layout_html
    assert "查看依据" in render_js

    # 8. Conventions: clickable logo home on Dashboard, ⌘K on Dashboard/Briefs/FAQ, Esc dismissal.
    assert 'class="brand-home" href="#panel-hero"' in index_html
    assert 'id="cw-cmdk"' in index_html
    assert 'e.metaKey || e.ctrlKey' in ui_js and 'e.metaKey || e.ctrlKey' in layout_html

    # 9. Immediate feedback: all interaction durations <= 250ms, press after hover, tab top-alignment, locked retry width.
    durations = re.findall(r"(--duration-[\w-]+)\s*:\s*(\d+)ms", CSS)
    assert durations, "no duration tokens found"
    over_250 = [(name, int(ms)) for name, ms in durations if int(ms) > 250]
    assert over_250 == [], f"interaction durations exceed 250ms: {over_250}"
    hover_idx = CSS.index(".btn--ghost:hover:not(:disabled)")
    press_idx = CSS.index(".btn--ghost:active:not(:disabled)")
    assert press_idx > hover_idx, "press rule must come after hover rule so mouse press shows feedback"
    assert "_lockLoadingBtn" in ui_js
    assert 'window.scrollTo({ top: 0, behavior: "auto" })' in ui_js

    # 10. Forgiving & reversible: non-blocking undo toast wired, clear Chinese empty states.
    assert "ClawockToast" in ui_js and "ClawockToast" in decimap_js
    assert "No index data." not in hero_js
    assert "重置筛选" in layout_html

    # 11. Accessible: min font >= 12px, no opacity dimming on zero pills/charts, prefers-contrast, IME composition guard.
    fs_xs = re.search(r"--fs-xs\s*:\s*(\d+)px", CSS)
    assert fs_xs and int(fs_xs.group(1)) >= 12
    assert "button.macro-pill.is-zero { opacity" not in CSS
    assert not re.search(r'type:\s*"text"[\s\S]{0,160}opacity\s*:', charts_js)
    assert "@media (prefers-contrast: more)" in CSS
    for name, src in (("default.html", layout_html), ("dashboard.ui.js", ui_js),
                      ("dashboard.render.js", render_js), ("dashboard.decimap.js", decimap_js)):
        assert "isComposing" in src and "229" in src, f"{name} missing Chinese IME composition guard"


def test_dashboard_effect_budget():
    budget = json.loads((ROOT / "tests/dashboard_effects.json").read_text())
    assert CSS.count("box-shadow:") <= budget["maxShadowDeclarations"]
    for selector, body in RULES:
        if re.search(r"animation[^:]*:[^;]*infinite", body):
            assert selector in budget["loopingSelectors"]
        for value in re.findall(r"backdrop-filter:\s*([^;]+)", body):
            if value.strip() == "none":
                continue
            blur = re.match(r"blur\(([\d.]+)px\)", value)
            assert blur and float(blur[1]) <= budget["maxBlurPx"], selector
            for surface in selector.split(","):
                assert surface.split()[-1] in budget["blurSurfaces"], surface
    assert "color(srgb" not in CSS


def test_dashboard_control_hierarchy():
    """Generic hover must never repaint the CTA ink or add a ring to ghost actions."""
    assert "button:not(.btn):not(:disabled):not(.dm-dot)" in CSS
    assert "body .btn:hover:enabled" not in CSS
    primary = next(body for sel, body in RULES if sel == ".btn--primary")
    assert "var(--accent-halo)" not in primary
    assert "border-color: var(--btn-border-1)" in primary
    assert "--btn-ink-1: var(--accent-ink)" in CSS
    assert "--btn-bg-1: var(--accent-soft)" in CSS
    assert "--btn-border-1:" in CSS
    assert "--btn-bg-3-hover: transparent" in CSS
    assert "--btn-shadow: none" in CSS
    assert "body .btn:active:enabled:not(:focus-visible)" not in CSS
    secondary = next(body for sel, body in RULES if sel == ".btn--secondary")
    assert "background: transparent" in secondary and "border-color: var(--border-subtle)" in secondary
    assert ".site-menu:not([open]) > .site-menu-btn" in CSS
    panel = next(body for sel, body in RULES if sel == ".site-menu-panel")
    assert "var(--glass-topbar)" in panel and "radial-gradient(ellipse at top right, var(--glass-lens), transparent 68%)" in panel
    assert "border-radius: var(--radius)" in panel and "padding: 4px" in panel
    current_item = next(body for sel, body in RULES if sel == ".site-menu-item.is-current")
    assert "background:transparent" in current_item and "var(--accent-ink)" in current_item
    site_item_active = next(body for sel, body in RULES if sel == ".site-menu-item:active")
    assert "scale(" not in site_item_active
    trigger = next(body for sel, body in RULES if sel == ".card-head > .pop-trigger")
    assert "width: fit-content" in trigger
    assert "height: 2px" in next(body for sel, body in RULES if sel == ".tab-lens")


def test_dashboard_sort_and_stale_quotes_do_not_use_emoji_glyphs():
    assert "↕" not in CSS and "⚠" not in CSS
    sort = re.search(r'#book-table \[aria-sort="none"\] .sort-btn::after\s*\{([^}]+)', CSS)
    assert sort and "currentColor" in sort[1] and "clip-path" in sort[1]
    hero = RENDER_JS.with_name("dashboard.hero.js").read_text(encoding="utf-8")
    assert 'stale ? "行情已过期 ' in hero
