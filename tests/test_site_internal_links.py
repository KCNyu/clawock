"""Every internal link on the site must resolve to something the build emits.

The site-wide nav carried a `README` entry pointing at `/README.html`. That URL
worked while the repository root *was* the Jekyll source root: `README.md` sat
in the tree and Jekyll rendered it. #399 moved the site under `site/` and had
`ops/pages/stage_site.py` assemble the source tree instead, and the root README
is not part of it — so since 2026-08-08 every page on the site advertised a
404, in its header, to every visitor and every crawler. Nothing noticed,
because no check ever asked whether a link had a destination.

Crawl budget is this site's binding constraint, which makes a dead link in the
site-wide nav worse than a missing one: it is spent on a URL that cannot exist.
"""
from __future__ import annotations

import fnmatch
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"

# Some published URLs are not files in this checkout: the dashboard's own JSON
# lives on the data branch (#314) and is joined in during staging. What makes
# them real is the declaration, so that is what this reads — a link to an
# undeclared artifact is exactly the thing worth failing on.
PUBLIC = json.loads((ROOT / "config" / "pages-public.json").read_text())
PUBLISHED = set(PUBLIC["browser_data"]) | set(PUBLIC["required_pages"])


def _matches_glob(artifact_path: str, pattern: str) -> bool:
    """Match like `Path.glob`: `a/**/*` also covers direct children `a/file`."""
    if fnmatch.fnmatch(artifact_path, pattern):
        return True
    if "/**/" in pattern:
        return fnmatch.fnmatch(artifact_path, pattern.replace("/**/", "/"))
    return False


def published(artifact_path: str) -> bool:
    """Will the Pages artifact actually carry this path?

    Existence in `site/` is not the question. `site/decimap/index.html` existed,
    the nav linked to it, this check passed — and the page was a 404, because
    `artifact_include` is what decides which files reach the artifact and
    nothing compared the two. So the allowlist is the authority here.
    """
    if artifact_path in PUBLISHED:
        return True
    return (any(_matches_glob(artifact_path, pattern)
                for pattern in PUBLIC["artifact_include"])
            and not any(_matches_glob(artifact_path, pattern)
                        for pattern in PUBLIC["repository_only"]))

HREF = re.compile(r'href="([^"]+)"')
MARKDOWN_LINK = re.compile(r'(?<!!)\[[^\]]*\]\(([^)\s]+)')
# {{ '/briefs.html' | relative_url }} — a quoted literal. `{{ f.url | ... }}`
# is a loop variable with no static destination, so it is not one of these.
RELATIVE_URL = re.compile(r"^\{\{\s*'([^']+)'\s*\|\s*relative_url\s*\}\}$")

EXTERNAL = ("http://", "https://", "//", "mailto:", "data:")


def pages() -> list[Path]:
    return sorted(
        path for path in SITE.rglob("*")
        if path.suffix in {".html", ".md"} and path.is_file()
    )


def targets(text: str) -> list[str]:
    return HREF.findall(text) + MARKDOWN_LINK.findall(text)


def internal_links() -> list[tuple[Path, str]]:
    found = []
    for page in pages():
        for raw in targets(page.read_text(encoding="utf-8")):
            link = raw.strip()
            match = RELATIVE_URL.match(link)
            if match:
                link = match.group(1)
            if link.startswith(EXTERNAL) or link.startswith("#") or not link:
                continue
            if "{{" in link or "{%" in link:
                continue  # a Liquid variable; its destination is not static
            found.append((page, link.split("?")[0].split("#")[0]))
    return found


def resolves(link: str) -> bool:
    relative = link.lstrip("/")
    if relative in {"", "./"}:
        return (SITE / "index.html").exists() and published("index.html")
    if relative in PUBLISHED:
        return True
    candidate = SITE / relative
    if relative.endswith("/"):
        # A directory URL is served by its index. Both halves have to hold: the
        # source exists *and* the artifact carries it. `docs/` is staged from
        # repository root `docs/README.md` (rendered by jekyll-readme-index).
        staged_doc = ROOT / relative / "README.md"
        return ((any((candidate / f"index{s}").exists() for s in (".html", ".md"))
                 or (relative == "docs/" and staged_doc.is_file()))
                and published(f"{relative}index.html"))
    if candidate.is_file():
        return published(relative)
    if relative.endswith(".html"):
        # Jekyll emits page.html from page.md — but only for a *page*, and what
        # makes a markdown file a page is front matter. `optional_front_matter`
        # is deliberately off in _config.yml, so a file without it is copied as
        # a static file and no .html is ever produced. `site/README.md` is one:
        # it exists, which is why linking to /README.html looked safe, and
        # /README.html has never resolved.
        source = candidate.with_suffix(".md")
        return (source.exists()
                and source.read_text(encoding="utf-8").startswith("---")
                and published(relative))
    return False


def test_no_page_links_to_a_destination_the_build_will_not_emit():
    links = internal_links()
    # Without this the check would pass loudest exactly when the extraction
    # broke and it stopped seeing any link at all.
    assert len(links) >= 8, f"only found {len(links)} internal links to check"
    assert any(link.endswith("briefs.html") for _, link in links)
    # The second of these used to be `evidence.html`. It moved into the Reflect
    # tab on 2026-09-12 with the topbar link pointing at the in-page anchor, so
    # the pairing here is now "a page that still exists" rather than the retired
    # one — this assertion is an anti-vacuity guard, not a list of pages.
    assert any(link.endswith("faq.html") for _, link in links)

    dead = sorted({
        f"{page.relative_to(ROOT)} -> {link}"
        for page, link in links if not resolves(link)
    })
    assert dead == [], "internal links with no destination: " + "; ".join(dead)


def test_the_shared_nav_does_not_advertise_a_page_the_site_does_not_have():
    # The nav is on every page, so one dead entry there is one dead link per
    # page — the shape that made this cost three days of crawls unnoticed.
    layout = (SITE / "_layouts" / "default.html").read_text(encoding="utf-8")
    # The destinations live in the site menu now — one `<details>` disclosure
    # in the top-right, not a row of links — so the slice is its panel. The
    # point of the assertion is unchanged: every destination this control
    # advertises has to exist.
    start = layout.index('<nav class="site-menu-panel"')
    nav = layout[start:layout.index("</nav>", start)]
    for raw in HREF.findall(nav):
        match = RELATIVE_URL.match(raw.strip())
        if not match:
            continue
        assert resolves(match.group(1)), f"shared nav links to missing {match.group(1)}"


def test_no_page_repeats_an_id_and_every_anchor_resolves():
    """A duplicate id is not a warning: it silently retargets every link to it.

    Measured 2026-09-12 while moving the validation ledger into the Reflect tab —
    the new Overview card was pasted in carrying `id="ledger"`, so the header and
    footer links to `#ledger` jumped to a card about search visibility while the
    ledger they name stayed below the fold. Both ids existed, both looked right
    in isolation, and nothing else in the suite reads ids at all.
    """
    import re
    html = (ROOT / "site/index.html").read_text(encoding="utf-8")
    ids = re.findall(r'id="([^"]+)"', html)
    duplicates = sorted({name for name in ids if ids.count(name) > 1})
    assert duplicates == [], f"index.html repeats these ids: {duplicates}"

    anchors = set(re.findall(r'href="#([^"]+)"', html))
    missing = sorted(anchors - set(ids))
    assert missing == [], f"in-page links with no target: {missing}"


def test_the_retired_evidence_page_leaves_no_shortcut_behind():
    """Nothing links to the evidence page, and nothing needs a shortcut to the
    card that replaced it.

    It was a topbar entry in the shared layout, a topbar entry on the dashboard,
    and a footer line. All three pointed at a page with 0 impressions in 180 days
    (measured 2026-09-12). The content now lives in the Reflect tab, which the tab
    strip already reaches — a "quick jump" to a tab somebody can simply click is
    navigation that costs a line and saves nothing.
    """
    for relative in ("site/index.html", "site/_layouts/default.html"):
        text = (ROOT / relative).read_text(encoding="utf-8")
        assert "evidence.html" not in text, f"{relative} still links the retired page"
    dashboard = (ROOT / "site/index.html").read_text(encoding="utf-8")
    assert 'href="#ledger' not in dashboard, (
        "the dashboard still carries an in-page shortcut to the ledger; the tab "
        "strip is the way there")
