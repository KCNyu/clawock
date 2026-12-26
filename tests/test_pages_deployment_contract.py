"""Contracts for what the published Pages artifact may and must contain.

2026-09-06: two tests in here passed only because of a side effect.
`test_builder_stages_only_public_consumers` and
`test_site_staging_joins_owned_source_and_runtime_inputs` both needed
`assets/data/overview.json`, which is gitignored — the manifest-listed dashboard payloads
left master in #314 — so a clean checkout does not carry it. What supplied it
was `tests/test_dashboard_payload_size.py`, which sorts earlier by path and
rebuilds against the real tree on purpose (it is the single entry in conftest's
`TOLERATED_WRITERS`). Run this file alone: two failures. Run the whole suite:
green. CI has only ever run the suite, so nothing said so.

Both are now built from the repository alone, and the enforcement the first one
leans on has a test of its own — deleting the `missing_pages` raise used to
leave this module entirely green.
"""
import fnmatch
import json
import os
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET

import pytest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ops" / "pages"))
import prepare_pages_artifact  # noqa: E402
from prepare_pages_artifact import rendered_pages  # noqa: E402
CONTRACT = json.loads((ROOT / "config/pages-public.json").read_text())
WORKFLOW = (ROOT / ".github/workflows/pages.yml").read_text()
UI = (ROOT / "site/assets/js/dashboard.ui.js").read_text()
INDEX = (ROOT / "site/index.html").read_text()
DECIMAP = (ROOT / "site/decimap/index.html").read_text()
INDEXNOW_KEY = "4fb2df1611ed42e5b67fd6171a237acb.txt"
GOOGLE_VERIFICATION = "google7be5b41525cebe9d.html"



def _copy_repo_data(destination, **kwargs):
    """Copy the checkout's assets/data, minus what other xdist workers write and remove.

    `money_checker.sh` writes `assets/data/integrity_report.json` into the checkout
    and `restores_untracked_artifact` deletes it again (conftest `TOLERATED_PATHS`).
    Under `-n` a copytree here can list the file and then find it gone:
    `shutil.Error … No such file or directory` (CI 2026-09-12, an unrelated PR).
    Neither file is a Pages input, so skipping them tests the same artifact.
    """
    def transient(_directory, names):
        return [name for name in names
                if name == "integrity_report.json" or name.startswith(".tmp-")]
    shutil.copytree(ROOT / "assets/data", destination, ignore=transient, **kwargs)

def _sidecar_keys() -> set[str]:
    block = UI.split("const SIDECAR_TAB = {", 1)[1].split("};", 1)[0]
    return set(re.findall(r"([a-z][a-z0-9_]+)\s*:", block))


def _page_fetches(source: str) -> set[str]:
    """`assets/data/...json` a page fetches by literal name."""
    return set(re.findall(r"'(assets/data/[a-z0-9_]+\.json)'", source))


def test_every_browser_fetch_is_declared_public():
    expected = {"assets/data/overview.json", "assets/data/dashboard.json"}
    expected.update(f"assets/data/{key}.json" for key in _sidecar_keys())
    # The dashboard is no longer the only page that fetches. `decimap` reads
    # `decision_map.json` and shipped with it undeclared: a glob in
    # `artifact_include` happened to publish it, so the page would have worked
    # right up until the day the glob narrowed, with no gate in between.
    expected.update(_page_fetches(DECIMAP))

    assert set(CONTRACT["browser_data"]) == expected
    for asset in (
        "assets/css/dashboard.css",
        "assets/data/overview.json",
        "assets/js/dashboard.core.js",
        "assets/js/dashboard.charts.js",
        "assets/js/dashboard.hero.js",
        "assets/js/dashboard.render.js",
        # 决策地图搬进 Reflect 之后由 render.js 在运行时注入。它不在任何一份
        # 静态 <script> 里，所以只有这条列表能保证部署带上它 —— 漏了它，那张
        # 卡在线上是空的，本地一切正常。
        "assets/js/dashboard.decimap.js",
        "assets/js/dashboard.ui.js",
        "assets/js/site-menu.js",
        "assets/js/echarts.min.js",
    ):
        assert asset in CONTRACT["required_pages"]


def test_dashboard_gif_is_a_required_shipped_asset():
    """The README, PyPI description, and public Pages site all expose these visual assets."""
    for rel in ("assets/dashboard.gif", "assets/architecture.svg", "assets/shadow-backtest.png"):
        assert (ROOT / "site" / rel).is_file()
        assert rel in CONTRACT["artifact_include"]
        assert rel not in CONTRACT["repository_only"]


def test_linked_web_manifest_is_required_and_triggers_deploy():
    manifest = re.search(
        r'<link\s+rel="manifest"\s+href="([^"]+)"', INDEX
    ).group(1)

    assert manifest in CONTRACT["required_pages"]
    assert manifest in CONTRACT["artifact_include"]
    assert WORKFLOW.count("'site/**'") == 2


def test_llms_txt_is_required_public_and_linked():
    # #667: llms.txt shipped in site/ but the allowlist never published it, so
    # the deploy was green while the URL 404'd. Pin source, allowlist, and the
    # FAQ link it promises (llms.txt links faq.html; the link must not dangle).
    assert (ROOT / "site" / "llms.txt").is_file()
    assert "llms.txt" in CONTRACT["required_pages"]
    assert "llms.txt" in CONTRACT["artifact_include"]
    assert "faq.html" in (ROOT / "site" / "llms.txt").read_text()
    for name in ("llms-full.txt", "faq.html.md"):
        assert name in CONTRACT["required_pages"]
        assert name in CONTRACT["artifact_include"]
        assert name in (ROOT / "site/llms.txt").read_text()
    assert WORKFLOW.count("'site/**'") == 2


def test_faq_page_is_required_public_and_has_an_entry_point():
    # #667: faq.md builds to faq.html in _site (same as briefs.md);
    # the deployed page needs an in-site link so it is reachable and crawlable.
    assert (ROOT / "site" / "faq.md").is_file()
    assert "faq.html" in CONTRACT["required_pages"]
    assert "faq.html" in CONTRACT["artifact_include"]
    assert 'href="faq.html"' in INDEX
    assert WORKFLOW.count("'site/**'") == 2


def test_briefs_liquid_loops_iterate_defined_collections():
    """#1047: `{% for f in sorted %}` iterated a variable nobody ever assigned.

    Liquid renders zero passes for a nil iterable and raises nothing, so the
    Daily Notes and Plan archive sections shipped as bare headings from the day
    the page was created — while the front-matter description promised both.
    Every ``for`` iterable in a site markdown page must therefore be either a
    Jekyll-provided collection (``site.*``) or a name the same file assigns
    (or an outer loop variable) before use.
    """
    pages = sorted((ROOT / "site").glob("*.md"))
    liquid_pages = [p for p in pages if "{%" in p.read_text()]
    assert liquid_pages, (
        "no site markdown page carries Liquid anymore — this test has stopped "
        "following the templates"
    )
    for page in liquid_pages:
        text = page.read_text()
        assigned = set(re.findall(r"{%-?\s*assign\s+(\w+)\s*=", text))
        loop_vars: list[str] = []
        problems = []
        loops = 0
        for m in re.finditer(r"{%-?\s*for\s+(\w+)\s+in\s+([\w.]+)", text):
            var, iterable = m.groups()
            base = iterable.split(".")[0]
            loops += 1
            if base in assigned or base == "site" or base in loop_vars:
                loop_vars.append(var)
                continue
            problems.append(f"{page.name}: for {var} in {iterable}")
            loop_vars.append(var)
        if loops:
            assert problems == [], (
                f"{problems} iterate undefined Liquid variables — nil renders "
                f"zero passes, so the section silently ships empty (#1047). "
                f"Assign the variable first or iterate site.* directly."
            )


def test_indexnow_key_is_required_public_and_triggers_deploy():
    """The key proves ownership to IndexNow; without it every submit 403s.

    Retired with the submitter in #592/#679 and restored in #767 — the key file,
    the deploy contract and the submitter have to come back together or the
    feature is green-but-dead again.
    """
    assert (ROOT / "site" / INDEXNOW_KEY).read_text().strip() == INDEXNOW_KEY.removesuffix(".txt")
    assert INDEXNOW_KEY in CONTRACT["required_pages"]
    assert INDEXNOW_KEY in CONTRACT["artifact_include"]
    assert WORKFLOW.count("'site/**'") == 2


def test_repository_only_patterns_cannot_match_browser_data():
    for path in CONTRACT["browser_data"]:
        assert any(
            fnmatch.fnmatch(path, pattern)
            for pattern in CONTRACT["artifact_include"]
        )
        assert not any(
            fnmatch.fnmatch(path, pattern)
            for pattern in CONTRACT["repository_only"]
        )


def test_all_action_data_and_rendered_briefs_trigger_pages_build():
    # assets/data/** is deliberately broad: producer ownership can grow without
    # requiring a synchronized workflow edit before the new output deploys.
    for path in (
        "'assets/data/**'",
        "'memory/*-pre-open.md'",
        "'memory/weekly/**'",
        "'config/pages-public.json'",
        "'ops/pages/**'",
    ):
        assert WORKFLOW.count(path) == 2


def test_workflow_uses_official_non_committing_pages_flow():
    # Assert the official action and a pinned major, not which major. The
    # invariant here is the non-committing flow below; pinning the digits made
    # every dependabot major bump a guaranteed red that said nothing about it.
    for action in (
        "actions/configure-pages",
        "actions/jekyll-build-pages",
        "actions/upload-pages-artifact",
        "actions/deploy-pages",
    ):
        assert re.search(rf"uses: {re.escape(action)}@v\d+\b", WORKFLOW), action
    assert "pages: write" in WORKFLOW
    assert "id-token: write" in WORKFLOW
    assert "git push" not in WORKFLOW
    assert "CLAWOCK_PUBLISH_SSH_KEY" not in WORKFLOW
    assert "github.event_name == 'push'" in WORKFLOW


def test_the_data_plane_is_fetched_before_jekyll_reads_the_checkout():
    """Jekyll builds `_site` from the checkout, so a generation that arrives
    after it is a generation the site does not serve. Ordering, not presence, is
    the invariant — the step can be moved without breaking anything visible until
    a publish lands between the two."""
    steps = [line for line in WORKFLOW.splitlines()
             if "fetch_data_plane.py" in line or "actions/jekyll-build-pages@" in line]

    assert len(steps) == 2, f"expected one fetch and one Jekyll build, got {steps}"
    assert "fetch_data_plane.py" in steps[0], (
        "the data plane must be in the checkout before Jekyll reads it")


def test_the_reader_and_the_writer_cannot_disagree_about_the_branch():
    """A rename that updated only one side would publish to one ref and serve
    from another, with every gate green and the site frozen at whatever it last
    built. The reader imports the name; nothing restates it."""
    reader = (ROOT / "ops/pages/fetch_data_plane.py").read_text()

    assert "from publish_data_branch import DATA_BRANCH" in reader
    assert '"data-plane"' not in reader and "'data-plane'" not in reader


def test_the_browser_reads_the_same_branch_and_files_the_publisher_writes():
    """The browser reaches the data branch by URL, which no import can follow.
    Both halves fail soft, which is what makes them worth pinning: a renamed
    branch leaves the poll 404-ing and falling back to this origin, and a file
    the publisher moved onto the branch but the browser still asks Pages for
    goes back to being a deployment behind. Either way the site quietly stops
    refreshing and every gate stays green."""
    import sys

    sys.path.insert(0, str(ROOT / "ops/publish"))
    from publish_data_branch import (
        DATA_BRANCH, DATA_PLANE_FILES, DATA_PLANE_OPTIONAL,
    )

    from clawock.publish.sidecars import PUBLIC
    browser_data = json.loads((ROOT / "config/pages-public.json").read_text())["browser_data"]

    origin = re.search(r'DATA_PLANE_ORIGIN\s*=\s*"([^"]+)"', UI).group(1)
    assert origin.endswith(f"/{DATA_BRANCH}/"), (
        f"the browser polls {origin}, the publisher writes {DATA_BRANCH}")

    block = UI.split("const DATA_PLANE_FILES = new Set([", 1)[1].split("]);", 1)[0]
    browser = set(re.findall(r'"([^"]+)"', block))
    # Optional members are published too: they are on the branch whenever they
    # exist at all, and the point of the split is that the browser may ask for one
    # before the first weekly run has written it. Leaving them out here would make
    # the check pass by looking at less.
    published = {
        Path(name).stem for name in set(DATA_PLANE_FILES + DATA_PLANE_OPTIONAL)
        | PUBLIC.intersection(browser_data)
    }
    assert browser == published, (
        f"browser reads {sorted(browser)}, publisher writes {sorted(published)}")


def _stage_publishable_site(site):
    """A `_site/` that the preparer should accept, built from nothing but the repo.

    Extracted so the fixture has one definition: two tests need a site that
    satisfies the whole contract, and a second hand-maintained copy of it is how
    they would drift apart.
    """
    shutil.copytree(ROOT / "site/assets", site / "assets")
    _copy_repo_data(site / "assets/data")
    (site / "assets/data/crawl_visibility_summary.json").write_text("{}")
    (site / "index.html").write_text("ok")
    for path in (
        "briefs.html", "faq.html", "llms.txt",
        "robots.txt", "manifest.webmanifest",
        INDEXNOW_KEY, GOOGLE_VERIFICATION,
    ):
        (site / path).write_text("ok")
    # The preparer refuses to publish an artifact missing a required page, and
    # both `required_pages` and `browser_data` name runtime outputs a clean
    # checkout does not carry (the manifest-listed dashboard payloads left master in #314
    # and are gitignored). Write them here so this fixture stands on its own:
    # what is under test is the contract — every required page present, every
    # repository_only path excluded — not whether a previous test happened to
    # leave a dashboard rebuild in the checkout.
    for required in (*CONTRACT["required_pages"], *CONTRACT["browser_data"]):
        target = site / required
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("{}" if required.endswith(".json") else "ok")
    # Every page Jekyll renders out of site/ has to exist here, because the
    # preparer now refuses to publish an artifact that is missing one.
    for emitted in rendered_pages():
        (site / emitted).parent.mkdir(parents=True, exist_ok=True)
        (site / emitted).write_text("ok")
    (site / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        '<url><loc>https://kcnyu.github.io/clawock/</loc></url>'
        '<url><loc>https://kcnyu.github.io/clawock/tests/private.html</loc></url>'
        '</urlset>'
    )
    (site / "tests").mkdir()
    (site / "tests/private.txt").write_text("not public")
    (site / "memory").mkdir()
    (site / "memory/decisions.jsonl").write_text("{}\n")
    (site / "docs").mkdir()
    (site / "docs/architecture.md").write_text("ok")



def test_builder_stages_only_public_consumers(tmp_path):
    site = tmp_path / "_site"
    output = tmp_path / "_pages"
    shutil.copytree(ROOT / "site/assets", site / "assets")
    _copy_repo_data(site / "assets/data")
    (site / "assets/data/crawl_visibility_summary.json").write_text("{}")
    (site / "index.html").write_text("ok")
    for path in (
        "briefs.html", "faq.html", "llms.txt",
        "robots.txt", "manifest.webmanifest",
        INDEXNOW_KEY, GOOGLE_VERIFICATION,
    ):
        (site / path).write_text("ok")
    # The preparer refuses to publish an artifact missing a required page, and
    # both `required_pages` and `browser_data` name runtime outputs a clean
    # checkout does not carry (the manifest-listed dashboard payloads left master in #314
    # and are gitignored). Write them here so this fixture stands on its own:
    # what is under test is the contract — every required page present, every
    # repository_only path excluded — not whether a previous test happened to
    # leave a dashboard rebuild in the checkout.
    for required in (*CONTRACT["required_pages"], *CONTRACT["browser_data"]):
        target = site / required
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("{}" if required.endswith(".json") else "ok")
    # Every page Jekyll renders out of site/ has to exist here, because the
    # preparer now refuses to publish an artifact that is missing one.
    for emitted in rendered_pages():
        (site / emitted).parent.mkdir(parents=True, exist_ok=True)
        (site / emitted).write_text("ok")
    (site / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        '<url><loc>https://kcnyu.github.io/clawock/</loc></url>'
        '<url><loc>https://kcnyu.github.io/clawock/tests/private.html</loc></url>'
        '</urlset>'
    )
    (site / "tests").mkdir()
    (site / "tests/private.txt").write_text("not public")
    (site / "memory").mkdir()
    (site / "memory/decisions.jsonl").write_text("{}\n")
    (site / "docs").mkdir()
    (site / "docs/architecture.md").write_text("ok")
    source_gif_size = (ROOT / "site/assets/dashboard.gif").stat().st_size
    source_jsonl = sorted((ROOT / "assets/data").glob("*.jsonl"))

    result = subprocess.run(
        [
            "python3",
            str(ROOT / "ops/pages/prepare_pages_artifact.py"),
            "--site-dir",
            str(site),
            "--output-dir",
            str(output),
        ],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )

    assert not (output / "assets/data/crawl_visibility_summary.json").exists()
    assert (site / "assets/dashboard.gif").is_file()
    assert list((site / "assets/data").glob("*.jsonl"))
    assert (output / "assets/dashboard.gif").is_file()
    assert (output / "assets/dashboard.gif").stat().st_size == source_gif_size
    assert (output / "assets/architecture.svg").is_file()
    assert (output / "assets/shadow-backtest.png").is_file()
    assert not list((output / "assets/data").glob("*.jsonl"))
    assert not (output / "memory/decisions.jsonl").exists()
    assert not (output / "tests").exists()
    # Ops-side measurement artifacts (#993): written by cron workflows and read
    # back from the checkout/raw paths — no page or script fetches them from
    # Pages, so the *.json include must not carry them into the artifact.
    assert (site / "assets/data/schedule-drift.json").is_file()
    assert (site / "assets/data/repo-traffic.json").is_file()
    assert not (output / "assets/data/schedule-drift.json").exists()
    assert not (output / "assets/data/repo-traffic.json").exists()
    assert (output / "docs/architecture.md").is_file()
    sitemap_locs = [
        node.text for node in ET.parse(output / "sitemap.xml").getroot().iter()
        if node.tag.rsplit("}", 1)[-1] == "loc"
    ]
    assert sitemap_locs == ["https://kcnyu.github.io/clawock/"]
    assert (output / INDEXNOW_KEY).is_file()
    assert (output / GOOGLE_VERIFICATION).is_file()
    assert (output / "faq.html").is_file()
    assert (output / "decimap/index.html").is_file()
    assert (output / "llms.txt").is_file()
    assert (output / "assets/data/dashboard.json").is_file()
    assert (output / "assets/data/overview.json").is_file()
    assert (ROOT / "site/assets/dashboard.gif").stat().st_size == source_gif_size
    assert all(path.is_file() for path in source_jsonl)
    assert "Pages artifact:" in result.stdout


def _minimal_site(site: Path) -> None:
    """The smallest `_site` the preparer accepts: everything required_pages names."""
    shutil.copytree(ROOT / "site/assets", site / "assets")
    _copy_repo_data(site / "assets/data", dirs_exist_ok=True)
    for path in CONTRACT["required_pages"]:
        target = site / path
        if target.exists():
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("ok")
    (site / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        '<url><loc>https://kcnyu.github.io/clawock/</loc></url>'
        '</urlset>'
    )


def test_a_page_that_never_reaches_the_artifact_fails_the_build(tmp_path):
    """The shape that made /decimap/ a 404 for its first hours on the site.

    `site/decimap/index.html` existed, the shared nav linked to it, and the link
    checker was satisfied because the *source* file was there. What decides
    whether a URL exists is `artifact_include`, and nothing compared the two —
    so the page was staged into `_site`, dropped on the way to `_pages`, and
    every gate stayed green.
    """
    source_root = tmp_path / "repo"
    (source_root / "site").mkdir(parents=True)
    (source_root / "site" / "index.html").write_text("---\nlayout: null\n---\nok")
    (source_root / "site" / "newpage.md").write_text("---\ntitle: new\n---\nbody")

    site = tmp_path / "_site"
    site.mkdir()
    _minimal_site(site)
    (site / "newpage.html").write_text("ok")

    with pytest.raises(ValueError) as failure:
        prepare_pages_artifact.prepare(site, tmp_path / "_pages",
                                       source_root=source_root)
    assert "newpage.html" in str(failure.value)
    assert "artifact_include" in str(failure.value)


def test_a_static_file_without_front_matter_is_not_treated_as_a_page(tmp_path):
    """`optional_front_matter` is off, so Jekyll emits no page for one."""
    source_root = tmp_path / "repo"
    (source_root / "site").mkdir(parents=True)
    (source_root / "site" / "index.html").write_text("---\nlayout: null\n---\nok")
    (source_root / "site" / "README.md").write_text("# Website source\n")
    assert set(prepare_pages_artifact.rendered_pages(source_root)) == {"index.html"}


def test_every_page_in_the_site_source_is_published_or_declared_internal():
    """The same check the builder runs, against the checkout's own contract."""
    includes = CONTRACT["artifact_include"]
    blocked = CONTRACT["repository_only"]
    unreachable = sorted(
        emitted for emitted in rendered_pages()
        if not any(fnmatch.fnmatch(emitted, pattern) for pattern in includes)
        and not any(fnmatch.fnmatch(emitted, pattern) for pattern in blocked)
    )
    assert unreachable == [], (
        "pages exist under site/ that the Pages artifact never publishes: "
        f"{unreachable}")


def test_readme_gif_stays_available_from_repository():
    readme = (ROOT / "README.md").read_text()
    assert (
        "https://raw.githubusercontent.com/KCNyu/clawock/refs/heads/master/"
        "site/assets/dashboard.gif"
    ) in readme


def test_seo_logo_resolves_once_to_a_real_asset():
    """jekyll-seo-tag prepends url+baseurl to `logo` itself, so a baseurl-
    prefixed value shipped clawock/clawock/… (404) in every rendered page's
    JSON-LD publisher block (#974). The value must be site-root relative and
    must land on an asset the Pages artifact actually ships."""
    config = (ROOT / "site/_config.yml").read_text()
    baseurl = re.search(r"^baseurl:\s*(\S+)", config, re.M).group(1)
    logo = re.search(r"^logo:\s*(\S+)", config, re.M).group(1)
    assert logo.startswith("/")
    assert not logo.startswith(f"/{baseurl.strip('/')}")
    assert (ROOT / "site" / logo.lstrip("/")).is_file()


def test_the_preparer_refuses_an_artifact_missing_a_required_page(tmp_path):
    """The claim `test_builder_stages_only_public_consumers` leans on, asserted.

    That test writes every `required_pages` entry into its fixture so it stands
    on its own, which is only safe while the preparer actually enforces the list.
    Measured 2026-09-06: replacing the `missing_pages` raise with `if False`
    left the whole module green — the enforcement was load-bearing and untested,
    so it could have been deleted by anyone tidying the preparer.
    """
    site = tmp_path / "_site"
    output = tmp_path / "_pages"
    _stage_publishable_site(site)
    # A required page the *unreachable* check cannot also catch. Deleting
    # `faq.html` proved nothing: it is rendered out of `site/`, so removing it
    # trips "a page nobody can reach is a build failure" whether or not
    # `required_pages` is enforced at all — the mutation stayed green.
    (site / "assets/data/overview.json").unlink()

    result = subprocess.run(
        ["python3", str(ROOT / "ops/pages/prepare_pages_artifact.py"),
         "--site-dir", str(site), "--output-dir", str(output)],
        capture_output=True, text=True,
    )
    assert result.returncode != 0, "a missing required page published anyway"
    assert "overview.json" in result.stderr, (
        f"the failure does not name the page that is missing: {result.stderr[-400:]}")


def test_site_staging_joins_owned_source_and_runtime_inputs(tmp_path):
    output = tmp_path / "site-source"
    subprocess.run(
        [
            "python3",
            str(ROOT / "ops/pages/stage_site.py"),
            "--output-dir",
            str(output),
        ],
        cwd=ROOT,
        check=True,
    )

    assert (output / "index.html").is_file()
    assert (output / "_config.yml").is_file()
    faq = (ROOT / "site/faq.md").read_text().split("\n---\n", 1)[1].lstrip()
    assert (output / "faq.html.md").read_text() == faq
    full = (output / "llms-full.txt").read_text()
    assert faq.rstrip() in full
    assert (ROOT / "docs/architecture/runtime-protocol.md").read_text().rstrip() in full
    assert (output / "assets/js/dashboard.core.js").is_file()
    # A runtime input that is TRACKED, so the join is proven from a clean
    # checkout. This used to assert `overview.json`, which is gitignored (the
    # manifest-listed dashboard outputs left master in #314) — so the assertion only held
    # when something else had already written it into the checkout, and the
    # something else was `test_dashboard_payload_size.py`, which sorts earlier by
    # path and rebuilds against the real tree on purpose. Run this file alone and
    # both tests in it failed; run the suite and they passed. See the module
    # docstring.
    assert (output / "assets/data/benchmark.json").is_file()
    if (ROOT / "assets/data/overview.json").is_file():
        assert (output / "assets/data/overview.json").is_file(), (
            "the data plane is materialised in this checkout but staging dropped it")
    assert (output / "docs/architecture/harness.md").is_file()
    assert not (output / "portfolio.json").exists()


def test_machine_docs_follow_source_edits_and_exclude_unselected_files(tmp_path):
    import stage_site

    source = tmp_path / "repo"
    (source / "site").mkdir(parents=True)
    (source / "docs/architecture").mkdir(parents=True)
    (source / "config").mkdir()
    (source / "config/pages-public.json").write_text('{"site_url":"https://example.org/project"}')
    (source / "site/llms.txt").write_text("# Overview\n")
    faq = source / "site/faq.md"
    faq.write_text("---\ntitle: hidden metadata\n---\n\n# FAQ\n\n## Why?\n\nAn answer.\n")
    (source / "docs/architecture/runtime-protocol.md").write_text("# Protocol\n")
    (source / "portfolio.json").write_text('"PRIVATE SENTINEL"')
    (source / "site/unselected.txt").write_text("UNSELECTED SENTINEL")
    output = tmp_path / "out"
    output.mkdir()
    stage_site._write_machine_docs(output, source)
    first = (output / "llms-full.txt").read_text()
    assert "hidden metadata" not in first
    assert "SENTINEL" not in first
    assert "https://example.org/project/faq.html" in first
    faq.write_text("# FAQ\n\n## Why?\n\nA changed answer.\n")
    stage_site._write_machine_docs(output, source)
    assert (output / "faq.html.md").read_text() == faq.read_text()
    second = (output / "llms-full.txt").read_text()
    assert "A changed answer." in second
    assert "An answer." not in second


def _github_path_filter(pattern):
    """GitHub `paths:` glob → regex: `**` crosses `/`, `*` and `?` don't."""
    out = ""
    for token in re.split(r"(\*\*|\*|\?)", pattern):
        out += {"**": ".*", "*": "[^/]*", "?": "[^/]"}.get(token, re.escape(token))
    return re.compile(out + r"\Z")


def test_every_tracked_file_staging_publishes_triggers_a_pages_build(tmp_path, monkeypatch):
    """#1588: `stage()` copies LICENSE, NOTICE and THIRD_PARTY_LICENSES/ into the
    site, but neither `paths:` block matched them, so a change to only those
    started no run and the live copies stayed stale behind a green board. The
    list in the test above is hand-kept too, so it could not see that. This
    records what `stage()` actually copies and requires every tracked file
    under it to start a build, for push and pull_request alike."""
    import yaml
    import stage_site

    copied = [ROOT / "site"]  # shutil.copytree'd directly, not through _copy
    # Record only: copying the live assets/data races other xdist workers
    # (see _copy_repo_data), and the sources are all this needs.
    monkeypatch.setattr(stage_site, "_copy", lambda source, _dest: copied.append(Path(source)))
    stage_site.stage(tmp_path / "site-source", source_root=ROOT)
    sources = sorted({str(path.resolve().relative_to(ROOT)) for path in copied})
    assert {"LICENSE", "NOTICE", "THIRD_PARTY_LICENSES", "docs", "site"} <= set(sources), sources

    tracked = subprocess.run(["git", "ls-files", "--", *sources], cwd=ROOT,
                             capture_output=True, text=True, check=True).stdout.split()
    assert tracked, "no tracked file under the staged sources"
    triggers = yaml.safe_load(WORKFLOW)
    triggers = triggers.get("on", triggers.get(True))  # YAML 1.1 reads `on` as true
    for event in ("push", "pull_request"):
        filters = [_github_path_filter(p) for p in triggers[event]["paths"]]
        silent = [path for path in tracked if not any(f.match(path) for f in filters)]
        assert not silent, f"pages.yml {event} paths never fire for staged {silent}"


def test_python_inputs_to_the_pages_build_trigger_both_events(tmp_path):
    import yaml

    # A fresh interpreter excludes imports made by pytest or unrelated tests.
    # Exercise the normal weekly index and the guarded data-plane failure import.
    # Keep the latter's degradation ledger inside the test workspace.
    probe = """
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, "ops/pages")
import fetch_data_plane
import stage_site

stage_site.weekly_index()
os.environ["CLAWOCK_WORKSPACE"] = sys.argv[1]
fetch_data_plane.note_failure("test read failure")
assert "clawock.automation.workflow_outcomes" in sys.modules
root = Path.cwd()
print(json.dumps(sorted(str(Path(module.__file__).relative_to(root))
                        for name, module in sys.modules.items()
                        if name == "clawock" or name.startswith("clawock."))))
"""
    env = os.environ.copy()
    env.pop("CLAWOCK_WORKSPACE", None)
    loaded = json.loads(subprocess.check_output(
        [sys.executable, "-c", probe, str(tmp_path)], cwd=ROOT, text=True, env=env,
    ))
    triggers = yaml.safe_load(WORKFLOW)
    triggers = triggers.get("on", triggers.get(True))
    for event in ("push", "pull_request"):
        filters = [_github_path_filter(p) for p in triggers[event]["paths"]]
        silent = [path for path in loaded if not any(f.match(path) for f in filters)]
        assert not silent, f"pages.yml {event} paths never fire for imports {silent}"


def test_moved_markdown_url_survives_jekyll_and_links_to_the_published_owner(tmp_path):
    source = tmp_path / "repo"
    docs = source / "docs"
    docs.mkdir(parents=True)
    (docs / "old.md").write_text(
        "---\ntitle: moved\n---\n\n# Moved\n\n[Owner](owner.md#contract)\n")
    (docs / "owner.md").write_text("---\ntitle: owner\n---\n# Contract\n")
    output = tmp_path / "artifact"
    (output / "docs").mkdir(parents=True)
    (output / "docs/old.html").write_text("rendered migration page")
    # Use the production recursive glob: Path.glob includes root docs too.
    contract = {"artifact_include": ["docs/**/*"], "repository_only": []}

    assert prepare_pages_artifact.preserve_moved_markdown(output, source, contract) == ["docs/old.md"]
    assert (output / "docs/old.md").read_text() == "# Moved\n\n[Owner](owner.html#contract)\n"
    assert (output / "docs/old.html").read_text() == "rendered migration page"


@pytest.mark.parametrize("published,blocked", [(False, []), (True, ["docs/old.md"])])
def test_raw_migration_pointer_cannot_bypass_the_pages_allowlist(tmp_path, published, blocked):
    source = tmp_path / "repo"
    (source / "docs").mkdir(parents=True)
    (source / "docs/old.md").write_text("---\ntitle: moved\n---\n\n# Moved\n")
    output = tmp_path / "artifact"
    (output / "docs").mkdir(parents=True)
    if published:
        (output / "docs/old.html").write_text("rendered")
    contract = {"artifact_include": ["docs/*"], "repository_only": blocked}

    assert prepare_pages_artifact.preserve_moved_markdown(output, source, contract) == []
    assert not (output / "docs/old.md").exists()


def test_published_docs_omit_host_absolute_paths_and_credential_files(tmp_path):
    site = tmp_path / "_site"
    output = tmp_path / "_pages"
    _stage_publishable_site(site)
    # Repository-owned docs are staged into Jekyll's source unchanged.
    shutil.copytree(ROOT / "docs", site / "docs", dirs_exist_ok=True)

    prepare_pages_artifact.prepare(site, output)

    forbidden = re.compile(r"/root(?:/|(?=[\s<>`]|$))|/home/[^\s/<>`]+/|\.credentials\.yaml|notify\.env|_authToken")
    docs = list((output / "docs").rglob("*.md"))
    assert docs
    offenders = [path.relative_to(output).as_posix() for path in docs
                 if forbidden.search(path.read_text(encoding="utf-8"))]
    assert not offenders


def test_reconcile_sitemap_drops_verification_files_and_stamps_archive_lastmod(tmp_path):
    """Verification/error HTML stays in the artifact but is excluded from sitemap.xml,
    and dated brief/weekly pages receive deterministic <lastmod> dates."""
    output = tmp_path / "_pages"
    (output / "memory" / "weekly").mkdir(parents=True)
    (output / "index.html").write_text("ok")
    (output / GOOGLE_VERIFICATION).write_text("google-site-verification: " + GOOGLE_VERIFICATION)
    (output / "404.html").write_text("not found")
    (output / "memory" / "2026-12-11-pre-open.html").write_text("brief")
    (output / "memory" / "2026-12-10-pre-open.html").write_text("brief-with-lastmod")
    (output / "memory" / "weekly" / "2026-W47-en.html").write_text("summary")
    (output / "memory" / "weekly" / "2026-W47.html").write_text("weekly")
    (output / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        '<url><loc>https://kcnyu.github.io/clawock/</loc></url>'
        f'<url><loc>https://kcnyu.github.io/clawock/{GOOGLE_VERIFICATION}</loc></url>'
        '<url><loc>https://kcnyu.github.io/clawock/404.html</loc></url>'
        '<url><loc>https://kcnyu.github.io/clawock/memory/2026-12-11-pre-open.html</loc></url>'
        '<url><loc>https://kcnyu.github.io/clawock/memory/2026-12-10-pre-open.html</loc>'
        '<lastmod>2026-12-10T00:05:00+00:00</lastmod></url>'
        '<url><loc>https://kcnyu.github.io/clawock/memory/weekly/2026-W47-en.html</loc>'
        '<lastmod>2026-12-26</lastmod></url>'
        '<url><loc>https://kcnyu.github.io/clawock/memory/weekly/2026-W47.html</loc></url>'
        '</urlset>',
        encoding="utf-8",
    )

    removed = prepare_pages_artifact.reconcile_sitemap(output, CONTRACT["site_url"])
    assert removed == 2
    # Verification file itself stays published on disk.
    assert (output / GOOGLE_VERIFICATION).is_file()

    root = ET.parse(output / "sitemap.xml").getroot()
    entries = {}
    for url in root:
        loc = next(n.text for n in url if n.tag.rsplit("}", 1)[-1] == "loc")
        lastmod = next((n.text for n in url if n.tag.rsplit("}", 1)[-1] == "lastmod"), None)
        entries[loc] = lastmod

    assert f"https://kcnyu.github.io/clawock/{GOOGLE_VERIFICATION}" not in entries
    assert "https://kcnyu.github.io/clawock/404.html" not in entries
    assert entries["https://kcnyu.github.io/clawock/"] is None
    assert entries["https://kcnyu.github.io/clawock/memory/2026-12-11-pre-open.html"] == "2026-12-11"
    assert entries["https://kcnyu.github.io/clawock/memory/2026-12-10-pre-open.html"] == "2026-12-10T00:05:00+00:00"
    assert entries["https://kcnyu.github.io/clawock/memory/weekly/2026-W47-en.html"] == "2026-12-26"
    assert entries["https://kcnyu.github.io/clawock/memory/weekly/2026-W47.html"] == "2026-11-22"


def test_discovery_docs_describe_code_graded_not_self_graded_scorecard():
    """The core contract is that the model never grades itself."""
    for rel in ("site/llms.txt", "site/faq.md"):
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert "self-graded" not in text.lower(), f"{rel} still says 'self-graded'"
        assert "code-graded scorecard" in text.lower(), f"{rel} should name 'code-graded scorecard'"
