#!/usr/bin/env python3
"""Assemble the Jekyll source tree from owned repository directories.

Static website source lives in ``site/``. Runtime-generated public data stays
in the KCNyu workspace at its producer-owned paths until the data-plane
contract is migrated. This staging step joins those inputs without making the
repository root double as the website source directory.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

BRIEF_FILE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})-pre-open\.md$")
WEEKLY_FILE_RE = re.compile(r"^(\d{4})-W(\d{2})\.md$")

# The daily brief fires `3 8 * * 1-5` in Asia/Shanghai — a host cron, not a
# GitHub schedule, so it does not drift by hours the way the weekly review does.
# The grace is still generous: a brief that has not landed by the afternoon is
# the case this index exists to show, and the 09:05 miss-detector watchdog owns
# the minutes. Asia/Shanghai has no DST, so a fixed +08:00 is exact.
_BRIEF_TZ = timezone(timedelta(hours=8))
_BRIEF_FIRE_HOUR = 8
_BRIEF_FIRE_MINUTE = 3
_BRIEF_GRACE_HOURS = 8


def _last_due_brief_day(now: datetime) -> date:
    """The most recent weekday whose 08:03 fire is past its grace."""
    cutoff = now.astimezone(_BRIEF_TZ) - timedelta(hours=_BRIEF_GRACE_HOURS)
    candidate = cutoff.replace(hour=_BRIEF_FIRE_HOUR, minute=_BRIEF_FIRE_MINUTE,
                               second=0, microsecond=0)
    if candidate > cutoff:
        candidate -= timedelta(days=1)
    while candidate.weekday() > 4:  # Sat/Sun carry no fire at all
        candidate -= timedelta(days=1)
    return candidate.date()


def daily_index(source_root: Path = ROOT, *, now: datetime = None) -> list[dict]:
    """Every weekday the brief series should contain, newest first.

    Same defect the weekly index was carrying, on the same page, one section
    higher: the list was `site.pages` — the files that exist — so a weekday the
    brief never landed on simply is not there. `memory/` has no brief for
    2026-06-04, 2026-06-12, 2026-08-11 or 2026-08-12, and on all four days the
    host was up and committing intraday refreshes; the reader's only clue was
    that a date is absent from a list of dates, and for the newest day there is
    no clue at all.

    Weekdays, because that is what `3 8 * * 1-5` fires on — market holidays
    included, which is why 2026-07-01 (HK closed) has a brief. Days outside that
    rule are listed when a file exists for them (the hand-run weekend briefs of
    2026-05), never demanded when one does not.
    """
    now = now or datetime.now(timezone.utc)
    directory = source_root / "memory"
    present = {}
    for path in sorted(directory.glob("*-pre-open.md")) if directory.is_dir() else []:
        match = BRIEF_FILE_RE.match(path.name)
        if match:
            present[date(*(int(part) for part in match.groups()))] = path.name
    if not present:
        return []

    days = set(present)
    cursor, end = min(present), max(max(present), _last_due_brief_day(now))
    while cursor <= end:
        if cursor.weekday() <= 4:
            days.add(cursor)
        cursor += timedelta(days=1)
    return [
        {
            "date": day.isoformat(),
            "present": day in present,
            "path": f"memory/{day.isoformat()}-pre-open.md",
        }
        for day in sorted(days, reverse=True)
    ]


def weekly_index(source_root: Path = ROOT, *, now: datetime = None) -> list[dict]:
    from clawock.automation.weekly_health import weekly_index as shared_index
    return shared_index(source_root, now=now)


def _write_weekly_index(output_dir: Path, source_root: Path) -> None:
    """Hand the index to Jekyll as data, not as rendered markup.

    Liquid can compare two week numbers, but it cannot answer "is this week due
    yet" without ISO-week arithmetic over the build clock, and a trailing gap is
    exactly the case that needs it.
    """
    rows = weekly_index(source_root)
    if not rows:
        return
    lines = []
    for row in rows:
        lines.append(f"- week: \"{row['week']}\"")
        lines.append(f"  present: {'true' if row['present'] else 'false'}")
        lines.append(f"  path: \"{row['path']}\"")
    data_dir = output_dir / "_data"
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "weekly_reviews.yml").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )


def _write_daily_index(output_dir: Path, source_root: Path) -> None:
    """Same reason as the weekly index: "is this day due yet" is clock
    arithmetic, and Liquid gets the newest row — the one with nothing after it —
    wrong precisely because there is nothing after it to compare against."""
    rows = daily_index(source_root)
    if not rows:
        return
    lines = []
    for row in rows:
        lines.append(f"- date: \"{row['date']}\"")
        lines.append(f"  present: {'true' if row['present'] else 'false'}")
        lines.append(f"  path: \"{row['path']}\"")
    data_dir = output_dir / "_data"
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "daily_briefs.yml").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )


def _copy(source: Path, destination: Path) -> None:
    if source.is_dir():
        shutil.copytree(source, destination, dirs_exist_ok=True)
    elif source.is_file():
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)


def _strip_markdown(text: str) -> str:
    """Convert a Markdown answer block into clean plain text for FAQPage JSON-LD."""
    text = re.sub(r"```[^\n]*\n([\s\S]*?)```", lambda m: " ".join(m.group(1).split()), text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"[*_`]+", "", text)
    text = re.sub(r"^\s*[-*+]\s+", "", text, flags=re.MULTILINE)
    text = re.sub(r"^\s*\d+\.\s+", "", text, flags=re.MULTILINE)
    return " ".join(text.split())


def _build_faq_schema(faq_markdown: str, site_url: str) -> dict | None:
    """Extract Schema.org FAQPage JSON-LD directly from site/faq.md (single source of truth)."""
    body = faq_markdown
    if body.startswith("---\n") and "\n---\n" in body:
        body = body.split("\n---\n", 1)[1]
    parts = re.split(r"^##\s+(.+)$", body, flags=re.MULTILINE)
    entities = []
    for idx in range(1, len(parts), 2):
        question = _strip_markdown(parts[idx])
        answer = _strip_markdown(parts[idx + 1] if idx + 1 < len(parts) else "")
        if question and answer:
            entities.append({
                "@type": "Question",
                "name": question,
                "acceptedAnswer": {
                    "@type": "Answer",
                    "text": answer,
                },
            })
    if not entities:
        return None
    base = site_url.rstrip("/")
    return {
        "@context": "https://schema.org",
        "@type": "FAQPage",
        "name": "clawock FAQ",
        "url": f"{base}/faq.html",
        "inLanguage": "en",
        "mainEntity": entities,
    }


def _git_lastmod_date(source_root: Path, relative: str) -> str | None:
    """Return YYYY-MM-DD of the latest git commit touching `relative`, or None."""
    try:
        res = subprocess.run(
            ["git", "-C", str(source_root), "log", "-1", "--format=%cs", "--", relative],
            capture_output=True, text=True, timeout=5, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    value = res.stdout.strip()
    return value if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) else None


def _inject_front_matter_defaults(path: Path, defaults: dict[str, str]) -> bool:
    """Insert missing YAML front-matter keys into a staged file (never mutates source)."""
    if not defaults or not path.is_file():
        return False
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---\n") or "\n---\n" not in text[4:]:
        return False
    head, rest = text[4:].split("\n---\n", 1)
    existing = {
        line.split(":", 1)[0].strip()
        for line in head.splitlines()
        if ":" in line and not line.lstrip().startswith("#")
    }
    additions = []
    for key, val in defaults.items():
        if key in existing or not val:
            continue
        escaped = val.replace("\\", "\\\\").replace('"', '\\"')
        additions.append(f'{key}: "{escaped}"' if any(c in val for c in ": #") else f"{key}: {val}")
    if not additions:
        return False
    new_head = (head.rstrip("\n") + "\n" + "\n".join(additions)).lstrip("\n")
    path.write_text(f"---\n{new_head}\n---\n{rest}", encoding="utf-8")
    return True


def _overview_date(source_root: Path) -> str | None:
    overview = source_root / "assets" / "data" / "overview.json"
    if not overview.is_file():
        return None
    try:
        gen = json.loads(overview.read_text(encoding="utf-8")).get("generated_at", "")
    except (OSError, ValueError, AttributeError):
        return None
    match = re.match(r"^(\d{4}-\d{2}-\d{2})", str(gen))
    return match.group(1) if match else None


def _stamp_core_lastmod(output_dir: Path, source_root: Path) -> None:
    """Stamp content-driven `last_modified_at` onto staged core pages for sitemap.xml."""
    daily_rows = [r["date"] for r in daily_index(source_root) if r.get("present")]
    weekly_rows = [r["week"] for r in weekly_index(source_root) if r.get("present")]
    latest_brief = daily_rows[0] if daily_rows else None
    if weekly_rows:
        m = re.match(r"^(\d{4})-W(\d{2})$", weekly_rows[0])
        if m:
            wk_day = date.fromisocalendar(int(m.group(1)), int(m.group(2)), 7).isoformat()
            if not latest_brief or wk_day > latest_brief:
                latest_brief = wk_day
    targets = {
        "index.html": _overview_date(source_root) or _git_lastmod_date(source_root, "site/index.html"),
        "briefs.md": latest_brief or _git_lastmod_date(source_root, "site/briefs.md"),
        "faq.md": _git_lastmod_date(source_root, "site/faq.md"),
        "claude-code-stock-analysis.md": _git_lastmod_date(source_root, "site/claude-code-stock-analysis.md") or _overview_date(source_root),
        "ai-decision-audit.md": _git_lastmod_date(source_root, "site/ai-decision-audit.md") or _overview_date(source_root),
        "docs/reference/commands.md": _git_lastmod_date(source_root, "docs/reference/commands.md"),
        "docs/operations/research-cadence.md": _git_lastmod_date(source_root, "docs/operations/research-cadence.md"),
    }
    for rel, lastmod in targets.items():
        if lastmod:
            _inject_front_matter_defaults(output_dir / rel, {"last_modified_at": lastmod})


def _write_machine_docs(output_dir: Path, source_root: Path) -> None:
    """Publish a small, explicit set of product docs, never runtime context.

    The FAQ's front matter makes Jekyll emit HTML, so its Markdown alternate
    needs a separate filename. Generate both that alternate, the FAQPage JSON-LD
    data file, and the one-fetch reference during staging to keep them in step
    with the human documentation.
    """
    site_url = json.loads((source_root / "config/pages-public.json").read_text())["site_url"]
    faq_raw = (source_root / "site/faq.md").read_text(encoding="utf-8")
    faq = faq_raw
    if faq.startswith("---\n"):
        faq = faq.split("\n---\n", 1)[1].lstrip()
    (output_dir / "faq.html.md").write_text(faq, encoding="utf-8")
    schema = _build_faq_schema(faq_raw, site_url)
    if schema:
        data_dir = output_dir / "_data"
        data_dir.mkdir(parents=True, exist_ok=True)
        (data_dir / "faq_schema.json").write_text(
            json.dumps(schema, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    overview = (source_root / "site/llms.txt").read_text(encoding="utf-8")
    protocol = (source_root / "docs/architecture/runtime-protocol.md").read_text(encoding="utf-8")
    full = (
        overview.rstrip()
        + f"\n\n---\n\nSource: {site_url}/faq.html\n\n" + faq.rstrip()
        + f"\n\n---\n\nSource: {site_url}/docs/architecture/runtime-protocol.md\n\n"
        + protocol.rstrip() + "\n"
    )
    (output_dir / "llms-full.txt").write_text(full, encoding="utf-8")


def stage(output_dir: Path, *, source_root: Path = ROOT) -> Path:
    output_dir = output_dir.resolve()
    source_root = source_root.resolve()
    site_source = source_root / "site"
    if not (site_source / "index.html").is_file():
        raise ValueError(f"site source has no index.html: {site_source}")
    if output_dir.exists():
        raise ValueError(f"site staging output already exists: {output_dir}")

    shutil.copytree(site_source, output_dir)

    # Product/legal documentation is repository-owned but publicly rendered.
    for relative in ("docs", "THIRD_PARTY_LICENSES", "LICENSE", "NOTICE"):
        _copy(source_root / relative, output_dir / relative)

    # These files are live-instance outputs. Copying is intentionally one-way:
    # Jekyll must never write back into the portfolio workspace.
    _copy(source_root / "assets" / "data", output_dir / "assets" / "data")
    from clawock.publish.brief_archive import long_prose_lines, strip_google_news_redirects

    for report in sorted((source_root / "memory").glob("*-pre-open.md")):
        destination = output_dir / "memory" / report.name
        _copy(report, destination)
        if destination.is_file():
            original = destination.read_text(encoding="utf-8")
            body = strip_google_news_redirects(original)
            # Keep sample sizes visible. Kramdown reads [47–82](n=24) as a link.
            body = re.sub(r"(?<=%)\[(\d+[-–]\d+)\]\(n=(\d+)\)", r"\\[\1](n=\2)", body)
            if body != original:
                destination.write_text(body, encoding="utf-8")
            match = BRIEF_FILE_RE.match(report.name)
            if match:
                brief_day = "-".join(match.groups())
                _inject_front_matter_defaults(destination, {
                    "date": brief_day,
                    "last_modified_at": brief_day,
                    "description": f"clawock 盘前深度简报 {brief_day}：港股 + 美股真实持仓的多空辩论、量化因子、风控硬闸与决策校准。",
                })
            lines = long_prose_lines(body)
            if lines:
                print(f"::warning file=memory/{report.name},line={lines[0]}::"
                      f"Brief body has {len(lines)} line(s) with tokens longer than 80 characters",
                      file=sys.stderr)
    _copy(source_root / "memory" / "weekly", output_dir / "memory" / "weekly")
    weekly_out = output_dir / "memory" / "weekly"
    if weekly_out.is_dir():
        for english in sorted(weekly_out.glob("*-en.md")):
            chinese = english.with_name(english.name.replace("-en.md", ".md"))
            if not WEEKLY_FILE_RE.fullmatch(chinese.name) or not chinese.is_file():
                english.unlink()
                continue
            digest = hashlib.sha256(chinese.read_text(encoding="utf-8").strip().encode()).hexdigest()
            header = english.read_text(encoding="utf-8").partition("\n---\n")[0]
            if f"source_sha256: {digest}" not in header.splitlines():
                # A corrected Chinese review may land before its replacement recap.
                english.unlink()
                continue
            for member in (chinese, english):
                _inject_front_matter_defaults(member, {"paired_week": chinese.stem})
        for weekly in sorted(weekly_out.glob("*.md")):
            wmatch = WEEKLY_FILE_RE.match(weekly.name)
            if wmatch:
                wk_label = f"{wmatch.group(1)}-W{wmatch.group(2)}"
                wk_day = date.fromisocalendar(int(wmatch.group(1)), int(wmatch.group(2)), 7).isoformat()
                _inject_front_matter_defaults(weekly, {
                    "date": wk_day,
                    "last_modified_at": wk_day,
                    "description": f"clawock {wk_label} 周度组合复盘：港股 + 美股真实账户净值、决策兑现校准、风控复查与策略验证记录。",
                })
        latest = max(weekly_out.glob("*-en.md"), default=None)
        if latest:
            data = output_dir / "_data"
            data.mkdir(exist_ok=True)
            week = latest.stem.removesuffix("-en")
            (data / "latest_recap.json").write_text(json.dumps({
                "week": week, "url": f"/memory/weekly/{week}-en.html",
            }), encoding="utf-8")
    _write_weekly_index(output_dir, source_root)
    _write_daily_index(output_dir, source_root)
    _write_machine_docs(output_dir, source_root)
    _stamp_core_lastmod(output_dir, source_root)

    print(f"staged Jekyll source: {site_source} + public runtime inputs -> {output_dir}")
    return output_dir


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", type=Path, default=ROOT / "_site-source")
    args = parser.parse_args()
    stage(args.output_dir)


if __name__ == "__main__":
    main()
