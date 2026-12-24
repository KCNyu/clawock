"""Structural checks complement the two-engine geometry and interaction suite."""
from pathlib import Path

SITE = Path(__file__).resolve().parents[1] / "site"
CSS = (SITE / "assets/css/dashboard.css").read_text()
HTML = (SITE / "index.html").read_text()
JS = (SITE / "assets/js/dashboard.render.js").read_text()


def test_filters():
    assert ".book-tools, .dm-ticker-row" not in CSS
    assert "#book-filters" not in CSS and "#book-filters" not in HTML
    assert 'id="book-view"' in HTML and "#book-filters" not in JS


def test_group():
    group = HTML.split('class="book-group desktop-wide"')[1].split("</article>")[0]
    for name in ("book-card", "book-heat-block", "book-structure-card", "changes"):
        assert f'id="{name}"' in group
    assert "#panel-drill :is(.table-wrap" not in CSS
    assert "prefers-reduced-transparency" in CSS and "prefers-contrast: more" in CSS


def test_density():
    assert "name-cell col-p2" not in JS
    assert "book-date" in HTML and "book-date" in JS
    assert "book-session" in JS + HTML and "book-status" in CSS


def test_heat():
    assert ".bh-c.is-empty { background: transparent" in CSS


def test_risk():
    assert 'class="bd-risk"' in JS
    assert ".cw-drawer-body :is(.mover-card,.anomaly) { background:none; border-radius:0;" in CSS
    for level in ("critical", "elevated", "positive"):
        assert f"#book-table .{level}" in CSS


def test_loading_and_sort():
    assert "#panel-drill .skeleton" in CSS
    assert "book-empty" in JS
    assert "仅排序" not in HTML and "按列排序" not in JS
    assert "点击行看依据" not in JS and "点击行看依据" not in HTML
    assert "从右侧抽屉" not in JS
    assert 'filter.value === "all" ? "" : `${activeLabel} · ${count}/${rows.length}`' in JS
    assert len(CSS.encode()) <= 285200
