#!/usr/bin/env python3
"""Stage a public allowlist from an already-built GitHub Pages site.

This script never edits source data. Jekyll first builds ``_site`` from the
complete checkout; public files are then copied into a fresh ``_pages`` tree.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import re
import shutil
import xml.etree.ElementTree as ET
from datetime import date
from pathlib import Path
from urllib.parse import unquote, urlsplit


ROOT = Path(__file__).resolve().parents[2]
CONTRACT_PATH = ROOT / "config/pages-public.json"

# Static verification/error files that must stay reachable in the published
# artifact (see `required_pages`) but are not content pages to advertise in
# sitemap.xml or submit to IndexNow.
_SITEMAP_EXCLUDE = frozenset({"google7be5b41525cebe9d.html", "404.html"})
_BRIEF_SITEMAP_RE = re.compile(r"^memory/(\d{4}-\d{2}-\d{2})-pre-open\.html$")
_WEEKLY_SITEMAP_RE = re.compile(r"^memory/weekly/(\d{4})-W(\d{2})\.html$")


def _archive_lastmod(relative: str) -> str | None:
    """Deterministic ISO date for dated archive pages that lack front-matter dates."""
    brief = _BRIEF_SITEMAP_RE.match(relative)
    if brief:
        try:
            return date.fromisoformat(brief.group(1)).isoformat()
        except ValueError:
            return None
    weekly = _WEEKLY_SITEMAP_RE.match(relative)
    if weekly:
        try:
            return date.fromisocalendar(int(weekly.group(1)), int(weekly.group(2)), 7).isoformat()
        except ValueError:
            return None
    return None


def load_contract() -> dict:
    return json.loads(CONTRACT_PATH.read_text())


def reconcile_sitemap(output_dir: Path, site_url: str) -> int:
    """Drop sitemap URLs that the allowlisted artifact does not publish."""
    sitemap = output_dir / "sitemap.xml"
    tree = ET.parse(sitemap)
    root = tree.getroot()
    public = urlsplit(site_url.rstrip("/"))
    base_path = public.path.rstrip("/")
    namespace = root.tag.partition("}")[0].removeprefix("{") if root.tag.startswith("{") else ""
    lastmod_tag = f"{{{namespace}}}lastmod" if namespace else "lastmod"
    removed = 0
    for entry in list(root):
        loc = next(
            (node for node in entry if node.tag.rsplit("}", 1)[-1] == "loc"),
            None,
        )
        target = urlsplit((loc.text or "").strip()) if loc is not None else None
        if target is None or target.scheme != public.scheme or target.netloc != public.netloc:
            root.remove(entry)
            removed += 1
            continue
        path = unquote(target.path)
        if path in (base_path, f"{base_path}/"):
            relative = ""
        elif path.startswith(f"{base_path}/"):
            relative = path[len(base_path) + 1:]
        else:
            root.remove(entry)
            removed += 1
            continue
        if relative in _SITEMAP_EXCLUDE:
            root.remove(entry)
            removed += 1
            continue
        candidates = [output_dir / relative]
        if not relative or relative.endswith("/"):
            candidates.append(output_dir / relative / "index.html")
        if not any(candidate.is_file() for candidate in candidates):
            root.remove(entry)
            removed += 1
            continue
        has_lastmod = any(node.tag.rsplit("}", 1)[-1] == "lastmod" for node in entry)
        if not has_lastmod:
            inferred = _archive_lastmod(relative)
            if inferred:
                ET.SubElement(entry, lastmod_tag).text = inferred
    if namespace:
        ET.register_namespace("", namespace)
    tree.write(sitemap, encoding="utf-8", xml_declaration=True)
    return removed



def preserve_moved_markdown(output_dir: Path, source_root: Path, contract: dict) -> list[str]:
    """Keep old raw Markdown URLs alongside Jekyll's rendered migration pages."""
    added = []
    for source in sorted((source_root / "docs").rglob("*.md")):
        relative = source.relative_to(source_root)
        text = source.read_text(encoding="utf-8")
        if not text.startswith("---\n") or "\n# Moved" not in text:
            continue
        # Only augment a document the allowlisted artifact already publishes.
        if not (output_dir / relative.with_suffix(".html")).is_file():
            continue
        name = relative.as_posix()
        if (not any(source in source_root.glob(p) for p in contract["artifact_include"])
                or any(fnmatch.fnmatch(name, p) for p in contract["repository_only"])):
            continue
        destination = output_dir / relative
        if destination.exists():
            continue

        def published_link(match):
            link = urlsplit(match.group(1))
            if link.scheme or link.netloc or not link.path.endswith(".md"):
                return match.group(0)
            owner = (source.parent / link.path).resolve()
            owner.relative_to(source_root.resolve())
            if owner.is_file() and owner.read_text(encoding="utf-8").startswith("---\n"):
                link = link._replace(path=str(Path(link.path).with_suffix(".html")))
            return "](" + link.geturl() + ")"

        body = text.split("\n---\n", 1)[1].lstrip()
        destination.write_text(re.sub(r"\]\(([^)]+)\)", published_link, body), encoding="utf-8")
        added.append(name)
    return added


def rendered_pages(source_root: Path = ROOT) -> dict[str, str]:
    """Every page `site/` will make Jekyll render, and where it lands.

    The allowlist decides what reaches the artifact, and until #1206 nothing
    checked it against the pages that actually exist. `site/decimap/index.html`
    shipped, the nav linked to it, `assets/data/decision_map.json` was public
    because a glob happened to cover it — and the page itself was silently left
    out of `artifact_include`, so /decimap/ was a 404 on a site whose every
    other gate was green. A link check over the *source* tree cannot see that:
    the file is there. Only the artifact knows.

    Front matter is what makes a file a page (`optional_front_matter` is off in
    `_config.yml`), so that is the test. Returns {artifact path: source path}.
    """
    site = source_root / "site"
    out: dict[str, str] = {}
    for source in sorted(site.rglob("*")):
        if not source.is_file() or source.suffix not in {".html", ".md"}:
            continue
        relative = source.relative_to(site)
        if relative.parts[0].startswith("_"):
            continue  # _layouts, _includes: rendered into pages, never emitted
        text = source.read_text(encoding="utf-8")
        if not text.startswith("---"):
            continue  # a static file, copied as-is; Jekyll emits no page for it
        front = text.split("---", 2)[1] if text.count("---") >= 2 else ""
        permalink = next((line.split(":", 1)[1].strip().strip("'\"")
                          for line in front.splitlines()
                          if line.startswith("permalink:")), None)
        if permalink:
            target = permalink.strip("/")
            emitted = f"{target}/index.html" if target else "index.html"
        else:
            emitted = relative.with_suffix(".html").as_posix()
        out[emitted] = relative.as_posix()
    return out


def prepare(
    site_dir: Path,
    output_dir: Path,
    *,
    source_root: Path = ROOT,
) -> tuple[int, int]:
    site_dir = site_dir.resolve()
    output_dir = output_dir.resolve()
    if not site_dir.is_dir():
        raise ValueError(f"Pages site directory does not exist: {site_dir}")
    if not (site_dir / "index.html").is_file():
        raise ValueError(f"refusing to stage a directory without index.html: {site_dir}")
    if output_dir == site_dir or output_dir.is_relative_to(site_dir):
        raise ValueError("Pages output must be a fresh sibling of the Jekyll site")
    if output_dir.exists():
        raise ValueError(f"Pages output already exists: {output_dir}")

    contract = load_contract()
    browser_data = tuple(contract["browser_data"])
    includes = tuple(contract["artifact_include"])
    repository_only = tuple(contract["repository_only"])
    overlap = [
        path
        for path in browser_data
        if not any(fnmatch.fnmatch(path, pattern) for pattern in includes)
        or any(fnmatch.fnmatch(path, pattern) for pattern in repository_only)
    ]
    if overlap:
        raise ValueError(f"browser data is not public in Pages: {overlap}")

    # Stage by allowlist instead of pruning the Jekyll tree: a new internal file
    # cannot become public merely because Jekyll learned how to render it.
    # repository_only is enforced here too, not just documented: an include
    # pattern that starts overlapping a repository-only path must fail toward
    # excluding the file (and say so), never publish it by accident.
    copied: list[str] = []
    skipped: list[str] = []
    for pattern in includes:
        for source in site_dir.glob(pattern):
            if not source.is_file():
                continue
            source.resolve().relative_to(site_dir)
            relative = source.relative_to(site_dir)
            if any(fnmatch.fnmatch(relative.as_posix(), blocked)
                   for blocked in repository_only):
                skipped.append(relative.as_posix())
                continue
            destination = output_dir / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
            copied.append(relative.as_posix())

    copied.extend(preserve_moved_markdown(output_dir, source_root, contract))
    removed_sitemap_urls = reconcile_sitemap(output_dir, contract["site_url"])

    missing_pages = [
        path for path in contract["required_pages"] if not (output_dir / path).is_file()
    ]
    if missing_pages:
        raise ValueError(f"required pages missing from artifact: {missing_pages}")

    # Fail toward "a page nobody can reach is a build failure", not toward a
    # silent 404. A new page under `site/` is publishable by default; keeping it
    # out of the artifact is allowed, but only by saying so in `repository_only`.
    unreachable = sorted(
        f"{emitted} (from site/{source})"
        for emitted, source in rendered_pages(source_root).items()
        if not (output_dir / emitted).is_file()
        and not any(fnmatch.fnmatch(emitted, blocked) for blocked in repository_only)
    )
    if unreachable:
        raise ValueError(
            "pages exist in site/ but are not in the published artifact — add "
            f"them to artifact_include or to repository_only: {unreachable}")

    # Optional sidecars may not exist before their first producer run. Once one
    # exists in the checkout, Jekyll and the public staging step must preserve it.
    missing_data = [
        path
        for path in browser_data
        if (source_root / path).is_file() and not (output_dir / path).is_file()
    ]
    if missing_data:
        raise ValueError(f"browser data missing from Pages artifact: {missing_data}")

    before = sum(path.stat().st_size for path in site_dir.rglob("*") if path.is_file())
    after = sum(path.stat().st_size for path in output_dir.rglob("*") if path.is_file())
    print(
        f"Pages artifact: {before:,} -> {after:,} bytes "
        f"({before - after:,} excluded; {len(set(copied))} public files; "
        f"{len(skipped)} repository-only files skipped; "
        f"{removed_sitemap_urls} sitemap URLs excluded)"
    )
    return before, after


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--site-dir", type=Path, default=ROOT / "_site")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "_pages")
    args = parser.parse_args()
    prepare(args.site_dir, args.output_dir)


if __name__ == "__main__":
    main()
