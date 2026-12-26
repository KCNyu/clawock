"""Contracts for technical SEO, structured data (JSON-LD), and GEO metadata."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ops" / "pages"))
import prepare_pages_artifact  # noqa: E402
import stage_site  # noqa: E402


def _extract_jsonld_blocks(html: str) -> list[dict]:
    blocks = re.findall(
        r'<script\s+type="application/ld\+json">\s*([\s\S]*?)\s*</script>',
        html,
    )
    assert blocks, "expected at least one JSON-LD script block"
    return [json.loads(block) for block in blocks]


def test_homepage_jsonld_graph_and_seo_meta():
    html = (ROOT / "site/index.html").read_text(encoding="utf-8")
    assert 'name="robots" content="index, follow, max-image-preview:large' in html
    assert 'property="og:locale:alternate" content="zh_CN"' in html
    assert 'rel="alternate" type="text/plain" href="llms-full.txt"' in html
    assert 'href="docs/"' in html

    graphs = _extract_jsonld_blocks(html)
    assert len(graphs) == 1
    nodes = graphs[0]["@graph"]
    types = set()
    for node in nodes:
        t = node["@type"]
        if isinstance(t, list):
            types.update(t)
        else:
            types.add(t)
    assert {"Person", "WebSite", "SoftwareApplication", "SoftwareSourceCode", "Dataset"} <= types

    dataset = next(n for n in nodes if n["@type"] == "Dataset")
    urls = {d["contentUrl"] for d in dataset["distribution"]}
    assert "https://kcnyu.github.io/clawock/assets/data/dashboard.json" in urls
    assert "https://kcnyu.github.io/clawock/assets/data/evidence.json" in urls


def test_decimap_stub_has_single_canonical_and_noindex():
    decimap = (ROOT / "site/decimap/index.html").read_text(encoding="utf-8")
    assert "robots: noindex, follow" in decimap
    assert "sitemap: false" in decimap
    assert "redirect_to: /#reflect" in decimap
    assert '<link rel="canonical"' not in decimap
    assert 'http-equiv="refresh"' not in decimap


def test_custom_404_page_is_rendered_noindex_and_excluded_from_sitemap():
    page_404 = ROOT / "site/404.html"
    assert page_404.is_file()
    text = page_404.read_text(encoding="utf-8")
    assert "sitemap: false" in text
    assert "robots: noindex, follow" in text
    assert "briefs.html" in text
    assert "faq.html" in text
    assert "docs/" in text
    assert "llms.txt" in text
    assert "404.html" in prepare_pages_artifact.rendered_pages(ROOT)


def test_default_layout_has_structured_data_hooks_without_nested_liquid_if():
    layout = (ROOT / "site/_layouts/default.html").read_text(encoding="utf-8")
    assert "max-image-preview:large" in layout
    assert "page.redirect_to" in layout
    assert "site.data.faq_schema" in layout
    assert '"@type": "BreadcrumbList"' in layout
    assert '"@type": "Article"' in layout
    assert '"@type": "TechArticle"' in layout
    assert "/docs/" in layout

    # Guard against nested {% if %} inside {% if %} which would break the
    # lightweight Liquid resolver in tests/site_layout_mobile.spec.js.
    depth = 0
    for token in re.findall(r"\{%\s*(if|endif)\b", layout):
        if token == "if":
            depth += 1
            assert depth == 1, "nested {% if %} breaks site_layout_mobile.spec.js renderer"
        else:
            depth -= 1
    assert depth == 0


def test_stage_site_generates_faq_schema_and_backfills_archive_metadata(tmp_path):
    source = tmp_path / "repo"
    (source / "site").mkdir(parents=True)
    (source / "config").mkdir()
    (source / "docs/architecture").mkdir(parents=True)
    (source / "docs/reference").mkdir(parents=True)
    (source / "memory/weekly").mkdir(parents=True)
    (source / "assets/data").mkdir(parents=True)

    (source / "config/pages-public.json").write_text('{"site_url":"https://kcnyu.github.io/clawock"}')
    (source / "site/index.html").write_text("---\nlayout: null\n---\n<html></html>\n")
    (source / "site/briefs.md").write_text("---\nlayout: default\ntitle: Briefs\n---\n# Briefs\n")
    (source / "site/llms.txt").write_text("# clawock\n")
    (source / "site/faq.md").write_text((ROOT / "site/faq.md").read_text(encoding="utf-8"))
    (source / "docs/architecture/runtime-protocol.md").write_text("# Protocol\n")
    (source / "docs/reference/commands.md").write_text("---\nlayout: default\ntitle: Commands\n---\n# Commands\n")
    (source / "assets/data/overview.json").write_text('{"generated_at":"2026-12-26T08:00:00Z"}')
    old_brief = source / "memory/2026-05-16-pre-open.md"
    old_brief.write_text("---\nlayout: default\ntitle: 盘前深度简报 · 2026-05-16\n---\n# Body\n67%[47–82](n=24) [ref](report.md)\n")
    old_weekly = source / "memory/weekly/2026-W47.md"
    old_weekly.write_text("---\nlayout: default\ntitle: 周复盘 · 2026-W47\n---\n# Body\n")

    import hashlib
    digest = hashlib.sha256(old_weekly.read_bytes().strip()).hexdigest()
    english = old_weekly.with_name("2026-W47-en.md")
    english.write_text(f"---\nlang: en\nsource_sha256: {digest}\n---\n# Summary")
    english.with_name("2026-W46-en.md").write_text(english.read_text())
    out = tmp_path / "staged"
    stage_site.stage(out, source_root=source)

    faq_schema = json.loads((out / "_data/faq_schema.json").read_text(encoding="utf-8"))
    assert faq_schema["@type"] == "FAQPage"
    faq_headings = re.findall(r"^##\s+(.+)$", (ROOT / "site/faq.md").read_text(encoding="utf-8"), re.M)
    assert len(faq_schema["mainEntity"]) == len(faq_headings) >= 8
    assert all(q["@type"] == "Question" and q["acceptedAnswer"]["text"] for q in faq_schema["mainEntity"])

    staged_index = (out / "index.html").read_text(encoding="utf-8")
    assert "last_modified_at: 2026-12-26" in staged_index
    staged_briefs = (out / "briefs.md").read_text(encoding="utf-8")
    assert "last_modified_at: 2026-11-22" in staged_briefs

    staged_brief = (out / "memory/2026-05-16-pre-open.md").read_text(encoding="utf-8")
    assert "date: 2026-05-16" in staged_brief
    assert "clawock 盘前深度简报 2026-05-16" in staged_brief
    assert r"67%\[47–82](n=24) [ref](report.md)" in staged_brief
    # Source file must never be mutated.
    assert "date:" not in old_brief.read_text(encoding="utf-8")

    staged_weekly = (out / "memory/weekly/2026-W47.md").read_text(encoding="utf-8")
    assert "date: 2026-11-22" in staged_weekly
    assert "clawock 2026-W47 周度组合复盘" in staged_weekly
    assert "paired_week: 2026-W47" in staged_weekly
    assert "paired_week: 2026-W47" in (out / "memory/weekly/2026-W47-en.md").read_text()
    assert not (out / "memory/weekly/2026-W46-en.md").exists()
    layout = (ROOT / "site/_layouts/default.html").read_text()
    for lang in ("en", "zh-CN", "x-default"):
        assert f'hreflang="{lang}"' in layout


def test_robots_and_llms_geo_contracts():
    robots = (ROOT / "site/robots.txt").read_text(encoding="utf-8")
    for agent in ("*", "GPTBot", "OAI-SearchBot", "PerplexityBot", "ClaudeBot", "Google-Extended"):
        assert f"User-agent: {agent}" in robots
    assert "Sitemap: https://kcnyu.github.io/clawock/sitemap.xml" in robots

    llms = (ROOT / "site/llms.txt").read_text(encoding="utf-8")
    for required in (
        "## Canonical facts & entity summary",
        "## Public verifiable data endpoints (JSON)",
        "assets/data/dashboard.json",
        "assets/data/evidence.json",
        "docs/glossary.md",
        "docs/architecture/harness.md",
        "claude-code-stock-analysis.html",
        "ai-decision-audit.html",
    ):
        assert required in llms


def test_public_guides_distinguish_simulated_results_and_portable_skills():
    for name in ("llms.txt", "faq.md", "ai-decision-audit.md"):
        text = (ROOT / "site" / name).read_text(encoding="utf-8")
        assert "shadow_portfolio.json" in text and "net_cumulative_diff" in text
        assert "not beaten buy-and-hold" not in text
    guide = (ROOT / "site/claude-code-stock-analysis.md").read_text(encoding="utf-8")
    assert "examples/openclaw-skills --list" in guide
    assert "/master/skills/" not in guide


def test_evergreen_guide_pages_and_community_health():
    contract = json.loads((ROOT / "config/pages-public.json").read_text(encoding="utf-8"))
    index_html = (ROOT / "site/index.html").read_text(encoding="utf-8")
    layout = (ROOT / "site/_layouts/default.html").read_text(encoding="utf-8")

    for slug in ("claude-code-stock-analysis", "ai-decision-audit"):
        md_path = ROOT / "site" / f"{slug}.md"
        html_name = f"{slug}.html"
        assert md_path.is_file(), f"missing guide page {md_path}"
        text = md_path.read_text(encoding="utf-8")
        assert text.startswith("---\n") and "layout: default" in text
        metadata = yaml.safe_load(text.split("---\n", 2)[1])
        assert metadata["lang"] == "en" and metadata["description"]
        assert html_name in contract["required_pages"]
        assert html_name in contract["artifact_include"]
        assert html_name in index_html
        assert slug in layout

    assert (ROOT / "CODE_OF_CONDUCT.md").is_file()
