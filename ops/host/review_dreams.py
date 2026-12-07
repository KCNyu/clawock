#!/usr/bin/env python3
"""Review and render the local DREAMS diary from its private narrative store.

New narratives need clean content and exact hash-bound approval receipts.
Raw staging and quarantine remain private. The renderer never promotes diary
prose into MEMORY. Legacy workspaces retain their original append-review path.
No network or model call occurs in this gate; the nightly reviewer is separate.
"""
from __future__ import annotations

import argparse
from datetime import date, datetime
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / 'shared-memory' / 'scripts'))
from review_dreaming import atomic_write, reasons  # noqa: E402
import candidate_pool  # noqa: E402
import provenance  # noqa: E402  (private topic bodies may not reach a public file)

DEFAULT_STORE = Path(os.environ.get('SHARED_MEMORY_DIR', '~/.shared-memory')).expanduser()
DIARY_START = '<!-- openclaw:dreaming:diary:start -->'
DIARY_END = '<!-- openclaw:dreaming:diary:end -->'
STAGES = ("light", "rem", "deep")
STAGE_RANK = {stage: idx for idx, stage in enumerate(STAGES)}
ENTRY = re.compile(
    r'^(?:### )?\*'
    r'(?P<date>[A-Z][a-z]+ \d{1,2}, \d{4} at \d{1,2}:\d{2} [AP]M GMT[+-]\d+)'
    r'(?:\s+·\s+(?P<label>(?:light|rem|deep)(?:\s+[1-9]\d*/[1-9]\d*)?|[1-9]\d*/[1-9]\d*))?'
    r'\*\s*$',
    re.M,
)
STAGE_COMMENT = re.compile(r'^<!--\s*openclaw:dreaming:stage:(light|rem|deep)\s*-->$', re.I)
LEDGER_VERSION = 1


def normalize_stage(value) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"invalid narrative stage: {value!r}")
    stage = value.strip().lower()
    if stage not in STAGE_RANK:
        raise ValueError(f"invalid narrative stage: {value!r}")
    return stage


def normalize_ordinal(value) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"invalid narrative ordinal: {value!r}")
    return value


def stage_rank(stage: str | None) -> int:
    return STAGE_RANK.get(stage, len(STAGES))


def _parse_label(label: str | None) -> tuple[str | None, int | None]:
    if not label:
        return None, None
    parts = label.split()
    stage = parts[0].lower() if parts[0].lower() in STAGE_RANK else None
    frac = parts[1] if stage and len(parts) > 1 else (parts[0] if not stage else None)
    ordinal = int(frac.split('/', 1)[0]) if frac and '/' in frac else None
    return stage, ordinal


def _entry_when(date_text: str) -> datetime:
    return datetime.strptime(date_text.split(" GMT", 1)[0], "%B %d, %Y at %I:%M %p")


def _split_entry_block(raw: str) -> tuple[str, str, str | None, int | None, str]:
    """Return (date, canonical_text, stage, ordinal, body) for one diary block."""
    stripped = raw.removeprefix('### ')
    first, sep, tail = stripped.partition('\n')
    match = ENTRY.fullmatch(first)
    if not match:
        raise ValueError("diary entry does not start with a dated heading")
    date_text = match.group('date')
    stage, ordinal = _parse_label(match.group('label'))
    if sep:
        second, sep2, after_second = tail.partition('\n')
        comment_match = STAGE_COMMENT.fullmatch(second.strip())
        if comment_match:
            if stage is None:
                stage = comment_match.group(1).lower()
            tail = after_second if sep2 else ''
            sep = '\n' if tail else ''
    canonical = f"*{date_text}*{sep}{tail}"
    body = tail.strip()
    return date_text, canonical, stage, ordinal, body


def canonical_text(text: str) -> str:
    """Normalize away optional heading prefix/display suffix and stage comment."""
    stripped = text.removeprefix('### ')
    first, _, _ = stripped.partition('\n')
    if not ENTRY.fullmatch(first):
        return stripped
    _, canonical, _, _, _ = _split_entry_block(stripped)
    return canonical


def annotate_ordinals(entries: list[dict]) -> list[dict]:
    """Attach 1-based per-(day, stage) appearance ordinal when multiple entries collide."""
    totals: dict[tuple[str, str | None], int] = {}
    buckets: list[tuple[str, str | None]] = []
    for entry in entries:
        day = _entry_when(entry['date']).date().isoformat()
        stage = normalize_stage(entry.get('stage'))
        bucket = (day, stage)
        buckets.append(bucket)
        totals[bucket] = totals.get(bucket, 0) + 1
    seen: dict[tuple[str, str | None], int] = {}
    annotated = []
    for entry, bucket in zip(entries, buckets):
        seen[bucket] = seen.get(bucket, 0) + 1
        item = dict(entry)
        if item.get('ordinal') is None and totals[bucket] > 1:
            item['ordinal'] = seen[bucket]
        annotated.append(item)
    return annotated


def digest(text: str) -> str:
    return hashlib.sha256(re.sub(r'\s+', ' ', text).strip().lower().encode()).hexdigest()


def _strip_block(raw: str) -> str:
    raw = raw.strip()
    raw = re.sub(r'\n+---\s*$', '', raw).strip()
    return raw


def parse(text: str):
    """(entries, region_start, region_end, prefix, suffix) or raise for no diary."""
    start = text.find(DIARY_START)
    end = text.find(DIARY_END)
    if start < 0 or end < 0 or end < start:
        return None
    region_start = start + len(DIARY_START)
    region_end = end
    region = text[region_start:region_end]
    matches = list(ENTRY.finditer(region))
    if not matches:
        return {'entries': [], 'region': region, 'region_start': region_start,
                'region_end': region_end, 'matches': []}
    entries = []
    for i, match in enumerate(matches):
        stop = matches[i + 1].start() if i + 1 < len(matches) else len(region)
        raw_block = _strip_block(region[match.start():stop])
        date_text, canonical, stage, ordinal, content = _split_entry_block(raw_block)
        item = {'date': date_text, 'text': canonical, 'body': content,
                'sha256': digest(canonical)}
        if stage is not None:
            item['stage'] = stage
        if ordinal is not None:
            item['ordinal'] = ordinal
        entries.append(item)
    return {'entries': entries, 'region': region, 'region_start': region_start,
            'region_end': region_end, 'matches': matches}


def rebuild(parsed, kept):
    region = parsed['region']
    matches = parsed['matches']
    pre = region[:matches[0].start()].rstrip() if matches else region.rstrip()
    body = '\n\n---\n\n'.join(entry['text'] for entry in kept)
    new_region = pre
    if body:
        new_region = (new_region + '\n\n' if new_region else '') + body + '\n\n'
    elif new_region:
        new_region += '\n\n'
    return parsed['region_start'], parsed['region_end'], new_region


def load_json(path: Path, default):
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return default


def receipt_matches(entry, known):
    """Retain prior approvals and bind new approvals to exact canonical entry bytes."""
    if not known or known.get('status') not in ('grandfathered', 'approved'):
        return False
    expected = known.get('content_sha256')
    if expected is None:
        return True
    return expected == hashlib.sha256(canonical_text(entry['text']).encode()).hexdigest()


def append_quarantine(path: Path, rows) -> int:
    if not rows:
        return 0
    path.parent.mkdir(parents=True, exist_ok=True)
    seen = set()
    if path.is_file():
        for line in path.read_text().splitlines():
            try:
                seen.add(json.loads(line)['sha256'])
            except (ValueError, KeyError):
                continue
    new = [row for row in rows if row['sha256'] not in seen]
    if not new:
        return 0
    with path.open('a') as stream:
        os.fchmod(stream.fileno(), 0o600)
        for row in new:
            stream.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + '\n')
    return len(new)


def private_copy_reasons(body: str, store: Path | None) -> list[str]:
    if store is None:
        return []
    try:
        copies = provenance.find_copies(body, store)
    except provenance.ProvenanceError as exc:
        raise ValueError(f'private-topic source check failed: {exc}') from exc
    return [f"private_topic_copy:{item['topic']}" for item in copies]


def narrative_reasons(body: str, store: Path | None) -> list[str]:
    """New diary prose is durable, even though its source remains private.

    Keep the dated heading outside this check. Do not weaken the MEMORY gate
    or grandfather new prose through the candidate pool's private outlet.
    """
    findings = [*reasons(body), *private_copy_reasons(body, store)]
    if re.search(r"\d|[%$€£]|\b[A-Z]{2,6}\b", body):
        findings.append("narrative_numeric_or_symbol")
    if re.search(r"\b(?:today|yesterday|tonight|tomorrow|shares|bought|sold)\b", body, re.I):
        findings.append("narrative_transient")
    return list(dict.fromkeys(findings))


def review(workspace: Path, check_only: bool = False, store: Path | None = None) -> int:
    dreams_path = workspace / 'DREAMS.md'
    if not dreams_path.is_file():
        print('dreams review: no DREAMS.md')
        return 0
    text = dreams_path.read_text()
    parsed = parse(text)
    if parsed is None:
        raise ValueError('DREAMS.md has no diary markers')
    private = workspace / 'memory/.dreams'
    ledger_path = private / 'dreams-review.json'
    quarantine_path = private / 'dreams-quarantine.jsonl'
    ledger = load_json(ledger_path, None)
    if ledger is None:
        if check_only:
            raise ValueError('dreams review baseline missing; run review once')
        private.mkdir(parents=True, exist_ok=True)
        entries = {entry['sha256']: {'date': entry['date'], 'status': 'grandfathered'}
                   for entry in parsed['entries']}
        ledger = {'version': LEDGER_VERSION, 'entries': entries}
        atomic_write(ledger_path, json.dumps(ledger, ensure_ascii=False, indent=1) + '\n', True)
        print(f'dreams review: bootstrapped {len(entries)} existing entries; no rewrite')
        return 0
    if not isinstance(ledger, dict) or not isinstance(ledger.get('entries'), dict):
        raise ValueError('invalid dreams review ledger')
    ledger_entries = ledger['entries']
    kept, quarantined = [], []
    for entry in parsed['entries']:
        key = entry['sha256']
        known = ledger_entries.get(key)
        if receipt_matches(entry, known):
            kept.append(entry)
            continue
        why = [*reasons(entry['body']), *private_copy_reasons(entry['body'], store)]
        if not why:
            why = ['approval_hash_mismatch' if known and known.get('status') == 'approved'
                   else 'unreviewed']
        if not known or known.get('status') != 'approved':
            ledger_entries[key] = {'date': entry['date'], 'status': 'quarantined',
                                   'reasons': why}
        quarantined.append({'sha256': key, 'date': entry['date'], 'text': entry['text'],
                            'body': entry['body'], 'reasons': why,
                            'quarantined_at': date.today().isoformat()})
    if check_only:
        if quarantined:
            raise ValueError(f'{len(quarantined)} unreviewed DREAMS entry(ies) remain')
        print('dreams review: DREAMS has no unreviewed append')
        return 0
    private.mkdir(parents=True, exist_ok=True)
    if quarantined:
        append_quarantine(quarantine_path, quarantined)
    if quarantined:
        start, end, region = rebuild(parsed, kept)
        text = text[:start] + region + text[end:]
        atomic_write(dreams_path, text)
    atomic_write(ledger_path, json.dumps(ledger, ensure_ascii=False, indent=1) + '\n', True)
    print(json.dumps({'decisions': {'quarantined': len(quarantined)},
                      'dreams_sha256': digest(text)}, ensure_ascii=False))
    return 0


def approve(workspace: Path, target: str, reviewer: str, rationale: str,
            store: Path | None = None) -> int:
    private = workspace / 'memory/.dreams'
    quarantine_path = private / 'dreams-quarantine.jsonl'
    rows = []
    if quarantine_path.is_file():
        for line in quarantine_path.read_text().splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if row.get('sha256') == target:
                rows.append(row)
    if not rows:
        raise ValueError(f'no quarantined DREAMS entry {target}')
    row = rows[-1]
    text_to_approve = canonical_text(row['text'])
    if digest(text_to_approve) != target:
        raise ValueError('quarantined entry no longer matches its hash')
    body = '\n'.join(text_to_approve.splitlines()[1:]).strip()
    why = [*reasons(body), *private_copy_reasons(body, store)]
    if why:
        raise ValueError(f'entry still matches contamination rules: {", ".join(why)}')
    ledger_path = private / 'dreams-review.json'
    ledger = load_json(ledger_path, None)
    if not isinstance(ledger, dict) or not isinstance(ledger.get('entries'), dict):
        raise ValueError('dreams review baseline missing; run review once')
    dreams_path = workspace / 'DREAMS.md'
    text = dreams_path.read_text()
    parsed = parse(text)
    if parsed is None:
        raise ValueError('DREAMS.md has no diary markers')
    ledger['entries'][target] = {
        'date': row['date'], 'status': 'approved', 'reviewer': reviewer,
        'rationale': rationale, 'reviewed_on': date.today().isoformat(),
        'content_sha256': hashlib.sha256(text_to_approve.encode()).hexdigest(),
    }
    atomic_write(ledger_path, json.dumps(ledger, ensure_ascii=False, indent=1) + '\n', True)
    if not any(entry['text'] == text_to_approve for entry in parsed['entries']):
        text = text.replace(DIARY_END, f'\n---\n\n{text_to_approve}\n\n{DIARY_END}', 1)
        atomic_write(dreams_path, text)
    print(f'dreams review: approved {target}')
    return 0


def _format_heading(date_text: str, label: str | None) -> str:
    if label:
        return f"### *{date_text} · {label}*"
    return f"### *{date_text}*"


def _prepare_approved_items(approved: list[dict]) -> list[dict]:
    """Deduplicate identical approved bodies, sort deterministically, and compute display labels."""
    by_body: dict[str, dict] = {}
    for entry in approved:
        candidate = parse(f"{DIARY_START}\n{entry['text']}\n{DIARY_END}")["entries"]
        if len(candidate) != 1:
            raise ValueError("reviewed narrative must contain one dated entry")
        candidate = candidate[0]
        entry_stage = normalize_stage(entry.get("stage")) or candidate.get("stage")
        entry_ordinal = normalize_ordinal(entry.get("ordinal"))
        if entry_ordinal is None:
            entry_ordinal = candidate.get("ordinal")
        key = digest(candidate["body"])
        when = _entry_when(candidate["date"])
        item = by_body.setdefault(key, {"sources": [], "when": datetime.min})
        if when >= item["when"]:
            stage = entry_stage if entry_stage is not None else item.get("stage")
            ordinal = entry_ordinal if entry_ordinal is not None else item.get("ordinal")
            item.update(
                when=when,
                day=when.date().isoformat(),
                date=candidate["date"],
                paragraphs=[candidate["body"]],
                text=candidate["text"],
                sha256=candidate["sha256"],
                stage=stage,
                ordinal=ordinal,
            )
        item["sources"].append({"kind": "narrative", "ref": candidate["sha256"],
                                "sha256": entry["content_sha256"]})
    ordered = sorted(
        by_body.values(),
        key=lambda row: (
            row["when"],
            stage_rank(row.get("stage")),
            row["ordinal"] if row.get("ordinal") is not None else float("inf"),
            row["sha256"],
        ),
    )
    buckets: dict[tuple[str, str | None], list[dict]] = {}
    for item in ordered:
        buckets.setdefault((item["day"], item.get("stage")), []).append(item)
    for (_, stage), group in buckets.items():
        total = len(group)
        for idx, item in enumerate(group, 1):
            if stage is not None:
                item["label"] = f"{stage} {idx}/{total}" if total > 1 else stage
            elif total > 1:
                item["label"] = f"{idx}/{total}"
            else:
                item["label"] = None
            item["heading"] = _format_heading(item["date"], item["label"])
    return ordered


def _render_store_diary(text: str, approved: list[dict] | None = None) -> str:
    if text.startswith("# Dream Diary\n"):
        text = text.replace("# Dream Diary\n", "# DREAMS.md\n\n## Dream Diary\n", 1)
    parsed = parse(text)
    if not parsed:
        return text
    region = ENTRY.sub(lambda match: "### " + match[0].removeprefix("### "), parsed["region"])
    rendered = text[:parsed["region_start"]] + region + text[parsed["region_end"]:]
    if not approved:
        return rendered
    for item in _prepare_approved_items(approved):
        _, sep, tail = item["text"].partition('\n')
        block = f"{item['heading']}{sep}{tail}"
        rendered = rendered.replace(DIARY_END, f'\n---\n\n{block}\n\n{DIARY_END}', 1)
    return rendered


def _desk_diary(review: dict, baseline: str, approved: list[dict]) -> str:
    entries = parse(baseline)["entries"]
    rows = review["entries"]
    if (review["version"] != 1 or review["baseline_sha256"] != hashlib.sha256(baseline.encode()).hexdigest()
            or len(rows) != len(entries)):
        raise ValueError("legacy narrative review does not match its baseline")
    result = {}
    for expected, (row, entry) in enumerate(zip(rows, entries), 1):
        sha = hashlib.sha256(entry["text"].encode()).hexdigest()
        if row["ordinal"] != expected or row["sha256"] != sha or row["date"] != entry["date"]:
            raise ValueError(f"legacy diary receipt mismatch at entry {expected}")
        source = {"kind": "narrative", "ref": f"legacy:{expected}", "sha256": sha}
        if row["decision"] == "merge":
            item = result[row["into"]]
            item["paragraphs"].append(row["narrative"])
            item["sources"].append(source)
        elif row["decision"] in {"keep", "historical"}:
            result[expected] = {"date": row["date"], "heading": _format_heading(row["date"], None),
                                "paragraphs": [row["narrative"]], "sources": [source]}
        else:
            raise ValueError(f"invalid legacy review decision at entry {expected}")
    blocks = ["## Dream Diary", DIARY_START]
    for item in [*result.values(), *_prepare_approved_items(approved)]:
        body = "\n\n".join(item["paragraphs"])
        body = re.sub(r"^(?:#{1,2}|#{4,6}) +", "### ", body, flags=re.M)
        sources = "\n".join("<!-- memory-source " + json.dumps(source, ensure_ascii=False) + " -->"
                            for source in item["sources"])
        blocks.append(f"{item['heading']}\n\n{body}\n\n{sources}")
    blocks.append(DIARY_END)
    if summary := review.get("sweep_narrative"):
        source = {"kind": "narrative-sweep", "ref": "legacy:deep-sleep", "sha256": review["baseline_sha256"]}
        blocks.append("## Sweep review\n\n" + summary + "\n\n<!-- memory-source "
                      + json.dumps(source, ensure_ascii=False) + " -->")
    return "\n\n".join(blocks) + "\n"


def store_projection(workspace: Path, store: Path, *, check: bool) -> int:
    root = store / ".narrative"
    baseline_path = root / "legacy"
    dreams_path = workspace / "DREAMS.md"
    if not baseline_path.exists():
        if check:
            raise ValueError("store narrative baseline missing")
        old = dreams_path.read_text(encoding="utf-8")
        parsed = parse(old)
        ledger = load_json(workspace / "memory/.dreams/dreams-review.json", {})
        if parsed is None or not ledger.get("entries") or any(
            not receipt_matches(entry, ledger["entries"].get(entry["sha256"]))
            for entry in parsed["entries"]
        ):
            raise ValueError("store narrative baseline must match the reviewed legacy diary")
        root.mkdir(mode=0o700, exist_ok=True)
        atomic_write(baseline_path, old, True)
    text = baseline_path.read_text(encoding="utf-8")
    if DIARY_END not in text or parse(text) is None:
        raise ValueError("invalid store narrative baseline")
    review = load_json(root / "legacy-review.json", None)
    baseline = text
    approved = []
    for path in sorted(root.glob("*.json")):
        if path.name == "legacy-review.json":
            continue
        entry = load_json(path, None)
        if (not isinstance(entry, dict) or entry.get("status") != "approved"
                or not entry.get("content_sha256") or not entry.get("reviewer")
                or not entry.get("rationale") or not receipt_matches(entry, entry)):
            raise ValueError(f"invalid reviewed narrative {path.name}")
        try:
            normalize_stage(entry.get("stage"))
            normalize_ordinal(entry.get("ordinal"))
        except ValueError as exc:
            raise ValueError(f"invalid reviewed narrative {path.name}: {exc}") from exc
        canonical = canonical_text(entry["text"])
        if path.stem != digest(canonical):
            raise ValueError(f"narrative does not match store key {path.name}")
        if narrative_reasons('\n'.join(canonical.splitlines()[1:]).strip(), store):
            raise ValueError(f"reviewed narrative failed content gate: {path.name}")
        approved.append(entry)
    text = (_desk_diary(review, baseline, approved)
            if review is not None else _render_store_diary(baseline, approved))
    if check:
        if dreams_path.read_text(encoding="utf-8") != text:
            raise ValueError("DREAMS.md does not match its store projection")
        print("dreams review: store projection matches")
        return 0

    stage = workspace / "memory/.dreams/narrative-candidates.md"
    if stage.is_file():
        staged = stage.read_bytes()
        staged_sha = hashlib.sha256(staged).hexdigest()
        stage_receipt = root / "staged.sha256"
        previous_sha = stage_receipt.read_text().strip() if stage_receipt.is_file() else ""
        parsed = parse(staged.decode("utf-8")) if staged_sha != previous_sha else None
        if parsed is not None:
            for entry in annotate_ordinals(parsed["entries"]):
                body = entry["body"]
                if candidate_pool.hard_reasons(body) or not body or private_copy_reasons(body, store):
                    continue
                exact = hashlib.sha256(entry["text"].encode()).hexdigest()
                with candidate_pool.open_candidate(store, body) as row:
                    candidate_pool.record_source(row, source="narrative", grade="C", source_sha256=exact,
                                                 review_sha256="", reviewer="", requested="archive")
                    if not row["result"]:
                        append_quarantine(workspace / "memory/.dreams/dreams-quarantine.jsonl",
                                          [{**entry, "reasons": ["unreviewed"]}])
                        row["result"] = {"outlet": "archive"}
            atomic_write(stage_receipt, staged_sha + "\n", True)
    if not dreams_path.is_file() or dreams_path.read_text(encoding="utf-8") != text:
        atomic_write(dreams_path, text, True)
    print("dreams review: regenerated from the narrative store")
    return 0


def approve_store(
    workspace: Path,
    store: Path,
    target: str,
    reviewer: str,
    rationale: str,
    *,
    stage: str | None = None,
    ordinal: int | None = None,
) -> int:
    path = workspace / "memory/.dreams/dreams-quarantine.jsonl"
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    entry = next((row for row in reversed(rows) if row.get("sha256") == target), None)
    if entry is None:
        raise ValueError("no matching quarantined narrative")
    canonical = canonical_text(entry["text"])
    if digest(canonical) != target:
        raise ValueError("no matching quarantined narrative")
    _, _, parsed_stage, parsed_ordinal, body = _split_entry_block(entry["text"])
    resolved_stage = normalize_stage(stage if stage is not None else (entry.get("stage") or parsed_stage))
    raw_ordinal = (ordinal if ordinal is not None else
                   (entry.get("ordinal") if entry.get("ordinal") is not None else parsed_ordinal))
    resolved_ordinal = normalize_ordinal(raw_ordinal)
    if not body or narrative_reasons(body, store):
        raise ValueError("narrative did not pass the privacy/durability gate")
    exact = hashlib.sha256(canonical.encode()).hexdigest()
    receipt = {"status": "approved", "reviewer": reviewer, "rationale": rationale,
               "content_sha256": exact, "text": canonical}
    if resolved_stage is not None:
        receipt["stage"] = resolved_stage
    if resolved_ordinal is not None:
        receipt["ordinal"] = resolved_ordinal
    with candidate_pool.open_candidate(store, body) as row:
        candidate_pool.record_source(row, source="narrative", grade="C", source_sha256=exact,
                                     review_sha256=hashlib.sha256(json.dumps(receipt, sort_keys=True).encode()).hexdigest(),
                                     reviewer=reviewer, requested="private")
        prior = row.get("result") or {}
        if prior.get("outlet") in {"private", "public"}:
            return 0
        atomic_write(store / ".narrative" / f"{target}.json", json.dumps(receipt, ensure_ascii=False), True)
        row["result"] = {"outlet": "private", "topic": target}
    return store_projection(workspace, store, check=False)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace', type=Path, required=True)
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--approve', metavar='SHA256')
    parser.add_argument('--reviewer')
    parser.add_argument('--rationale')
    parser.add_argument('--stage', choices=STAGES,
                        help='optional dreaming stage metadata (light, rem, deep) for --approve')
    parser.add_argument('--ordinal', type=int,
                        help='optional 1-based same-day ordinal metadata for --approve')
    parser.add_argument('--store', type=Path,
                        help='shared-memory store for the private-body source check '
                             '(default: $SHARED_MEMORY_DIR or ~/.shared-memory when it exists)')
    parser.add_argument('--list', action='store_true')
    args = parser.parse_args()
    workspace = args.workspace.resolve()
    store = (args.store.expanduser().resolve() if args.store else
             (DEFAULT_STORE if DEFAULT_STORE.is_dir() else None))
    if args.store and not store.is_dir():
        parser.error(f'shared memory directory not found: {store}')
    pooled = store is not None and (workspace / candidate_pool.MARKER).is_file()
    if args.list:
        path = workspace / 'memory/.dreams/dreams-quarantine.jsonl'
        if not path.is_file():
            return 0
        for line in path.read_text().splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            print(f"{row['sha256']} {row.get('date', '')} {','.join(row.get('reasons', []))}")
        return 0
    if args.approve:
        if not args.reviewer or not args.rationale:
            parser.error('--approve needs --reviewer and --rationale')
        lock_dir = workspace / 'memory/.dreams'
        lock_dir.mkdir(parents=True, exist_ok=True)
        lock = (lock_dir / 'dreams-review.lock').open('a')
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        try:
            if pooled:
                return approve_store(workspace, store, args.approve, args.reviewer, args.rationale,
                                     stage=args.stage, ordinal=args.ordinal)
            return approve(workspace, args.approve, args.reviewer, args.rationale, store)
        finally:
            fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
    if args.check:
        if pooled:
            return store_projection(workspace, store, check=True)
        return review(workspace, check_only=True, store=store)
    lock_dir = workspace / 'memory/.dreams'
    lock_dir.mkdir(parents=True, exist_ok=True)
    lock = (lock_dir / 'dreams-review.lock').open('a')
    fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    if pooled:
        return store_projection(workspace, store, check=False)
    return review(workspace, store=store)


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (ValueError, OSError) as exc:
        print(f'dreams review: {exc}', file=sys.stderr)
        raise SystemExit(1)
