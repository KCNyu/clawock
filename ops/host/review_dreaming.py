#!/usr/bin/env python3
"""Fail-closed review of dreaming candidates; never infer approval from score.

Raw candidates and review receipts stay in ignored memory/.dreams. Only a
hash-bound, explicitly reviewed durable conclusion can enter permanent memory.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import date
import hashlib
import fcntl
import json
import os
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent / "shared-memory" / "scripts"))
from candidate_policy import reasons  # noqa: E402
import candidate_pool  # noqa: E402
from publish import MANIFEST_REL  # noqa: E402

SECTION = re.compile(r'^## Promoted From Short-Term Memory \((\d{4}-\d{2}-\d{2})\)\s*$', re.M)
MARKER = re.compile(r'<!-- openclaw-memory-promotion:(memory:([^\n<>]+?):(\d+):(\d+)) -->')
HEADING = '## Reviewed Dreaming Memory'
REJECTED_RECEIPT = re.compile(
    r'^' + MARKER.pattern + r'\n- Rejected candidate; see private review ledger\.$\n?', re.M)


def clean_rejected_receipts(text):
    """Migrate only exact generated receipts; preserve human and approved content."""
    parts = re.split(r'(?=^## )', text, flags=re.M)
    for i, part in enumerate(parts):
        if part.splitlines()[:1] != [HEADING]:
            continue
        cleaned = REJECTED_RECEIPT.sub('', part)
        if cleaned != part:
            parts[i] = cleaned if cleaned[len(HEADING):].strip() else ''
    return ''.join(parts).rstrip() + '\n' if parts != re.split(r'(?=^## )', text, flags=re.M) else text



def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()

def extract(text, strict=True):
    """Remove only dated promotion sections. Reject unknown structure, don't eat prose.

    `strict=False` keeps an unsafe-source entry as a rejected record instead of
    raising, so the commit wrapper can quarantine it and still process DREAMS.md.
    Unknown structure still raises; the wrapper contains that failure per file.
    """
    entries, spans = [], []
    for section in SECTION.finditer(text):
        end = re.search(r'^## ', text[section.end():], re.M)
        stop = section.end() + end.start() if end else len(text)
        body = text[section.end():stop]
        matches = list(MARKER.finditer(body))
        if not matches or body[:matches[0].start()].strip():
            raise ValueError('unknown promotion section structure')
        for i, match in enumerate(matches):
            raw = body[match.end():matches[i + 1].start() if i + 1 < len(matches) else len(body)].strip()
            if not raw.startswith('- ') or '\n' in raw:
                raise ValueError('unknown promotion entry structure')
            content = re.sub(r' \[score=[^\n]*\]$', '', raw[2:])
            source = match[2]
            unsafe = not re.fullmatch(r'memory/[\w./-]+\.md', source) or '..' in Path(source).parts
            if unsafe and strict:
                raise ValueError('unsafe promotion source')
            entries.append(dict(nominated_on=section[1], key=match[1], source=source, marker=match[0], text=content,
                                sha256=digest(content),
                                **({'invalid': 'unsafe promotion source'} if unsafe else {})))
        spans.append((section.start(), stop))
    for start, stop in reversed(spans):
        text = text[:start] + text[stop:]
    return text, entries


def validate_batch(text):
    _, entries = extract(text)
    violations = {e['key']: reasons(e['text']) for e in entries if reasons(e['text'])}
    counts = Counter(e['source'] for e in entries)
    duplicates = sorted(s for s, n in counts.items() if n > 1)
    if violations or duplicates:
        raise ValueError(json.dumps({'contamination': violations, 'duplicate_sources': duplicates}))


def review(memory, candidates='', approvals=None, *, pooled=False, rejections=None):
    base, legacy = extract(clean_rejected_receipts(memory), strict=False)
    _, queued = extract(candidates, strict=False)
    entries = {}
    for entry in legacy + queued:
        old = entries.get(entry['key'])
        if old and old['sha256'] != entry['sha256']:
            raise ValueError('same marker has conflicting content')
        if not old or entry['nominated_on'] < old['nominated_on']:
            entries[entry['key']] = entry
    approvals = approvals or {}
    rejections = rejections or {}
    counts = Counter(e['source'] for e in entries.values())
    accepted_sources = set(re.findall(r'^- Source: (memory/[\w./-]+\.md):', base, re.M))
    accepted_sources.update(marker[2] for marker in MARKER.finditer(base))
    screen = candidate_pool.hard_reasons if pooled else reasons
    additions, report = [], []
    # Evaluate receipts first so known siblings never count as waiting for review.
    for entry in sorted(entries.values(), key=lambda row: row['key'] not in approvals):
        key = entry['key']
        if entry['marker'] in base:
            continue
        why = screen(entry['text'])
        if entry.get('invalid'):
            why.append('unsafe_source')
        receipt = approvals.get(key)
        status = 'rejected' if why else 'pending'
        if counts[entry['source']] > 1:
            why.append('same_source_not_independent')
        rejection = rejections.get(key, {})
        if (rejection.get('sha256') == entry['sha256'] and rejection.get('reviewer')
                and rejection.get('rationale') and rejection.get('reviewed_on')):
            status = 'rejected'
            why.append('explicit_hash_bound_rejection')
        if entry['source'] in accepted_sources:
            status = 'rejected'
            why.append('source_already_accepted')
        conclusion = ''
        if receipt and status != 'rejected':
            conclusion = receipt.get('conclusion', '')
            if (receipt.get('sha256') != entry['sha256'] or not receipt.get('reviewer')
                    or not receipt.get('rationale') or receipt.get('durable') is not True
                    or not isinstance(conclusion, str) or not conclusion.strip()
                    or '\n' in conclusion or screen(conclusion)
                    or re.search(r'<!--|^#|`clawock[ -]', conclusion)):
                raise ValueError(f'invalid review receipt: {key}')
            reviewed_on = date.fromisoformat(receipt['reviewed_on'])
            age = (date.today() - reviewed_on).days
            if pooled and age > 30:
                report.append({**entry, 'decision': 'pending', 'reasons': [*why, 'expired_review']})
                continue
            if not 0 <= age <= 30:
                raise ValueError(f'expired review receipt: {key}')
            accepted_sources.add(entry['source'])
            status = 'approved'
            why.append('explicit_hash_bound_durable_review')
        report.append({**entry, 'decision': status, 'reasons': why})
        if status != 'approved':
            continue
        # Only useful conclusions belong in injected memory. Rejections and
        # their original markers/content are retained in the private archive.
        additions.append(entry['marker'] + '\n' +
            f'- {conclusion}\n- Source: {entry["source"]}:{key.rsplit(":", 2)[1]}-'
            f'{key.rsplit(":", 2)[2]} (reviewed {receipt["reviewed_on"]}; SHA256 {entry["sha256"]})\n')
    if additions:
        block = '\n'.join(additions)
        if re.search(r'^' + HEADING + r'$', base, re.M):
            base = re.sub(r'^' + HEADING + r'$',
                          lambda _: HEADING + '\n\n' + block.rstrip('\n'), base, count=1, flags=re.M)
        else:
            base = base + '\n\n' + HEADING + '\n\n' + block
    return base, report


def atomic_write(path, text, private=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.review-tmp')
    with tmp.open('w') as stream:
        if private:
            os.fchmod(stream.fileno(), 0o600)
        stream.write(text)
        stream.flush()
        os.fsync(stream.fileno())
    tmp.replace(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace', type=Path, required=True)
    parser.add_argument('--check', action='store_true', help='audit MEMORY without writing')
    args = parser.parse_args()
    ws = args.workspace.resolve()
    if not args.check and (ws / MANIFEST_REL).exists():
        raise SystemExit('generated MEMORY.md is read-only here; use promote_dreaming.py')
    lock_dir = ws / 'memory/.dreams'
    if not args.check:
        lock_dir.mkdir(parents=True, exist_ok=True)
        lock = (lock_dir / 'promotion-review.lock').open('a')
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    memory_path = ws / 'MEMORY.md'
    memory = memory_path.read_text()
    if args.check:
        if REJECTED_RECEIPT.search(memory):
            raise ValueError('legacy rejected receipts remain; run review to migrate')
        validate_batch(memory)
        if SECTION.search(memory):
            raise ValueError('unreviewed promotion section remains')
        print('dreaming review: MEMORY has no unreviewed promotion sections')
        return
    private = ws / 'memory/.dreams'
    candidate_path = private / 'promotion-candidates.md'
    candidates = candidate_path.read_text() if candidate_path.exists() else ''
    legacy_path = private / 'legacy-promotion-candidates.md'
    legacy = legacy_path.read_text() if legacy_path.exists() else ''
    if SECTION.search(memory):
        # Save old direct-to-MEMORY candidates before removing any pending entries.
        _, old_entries = extract(memory)
        known = {e['key'] for e in extract(legacy)[1]}
        new_entries = [e for e in old_entries if e['key'] not in known]
        if new_entries:
            legacy += '\n## Promoted From Short-Term Memory (2000-01-01)\n\n' + ''.join(
                e['marker'] + '\n- ' + e['text'] + '\n' for e in new_entries)
            atomic_write(legacy_path, legacy, True)
    candidates += '\n' + legacy
    approvals_path = private / 'promotion-approvals.json'
    approvals = json.loads(approvals_path.read_text()) if approvals_path.exists() else {}
    output, report = review(memory, candidates, approvals)
    # Archive first: interrupted reruns never lose candidates or their original bytes.
    if report or output != memory:
        archive = private / f'review-{digest(memory + candidates)}.json'
        if not archive.exists():
            atomic_write(archive, json.dumps({'memory_before': memory, 'candidates_before': candidates,
                         'results': report}, ensure_ascii=False, indent=2) + '\n', True)
    # Detect a concurrent writer rather than replacing its changes. Run after dreaming.
    if memory_path.read_text() != memory:
        raise ValueError('MEMORY changed during review; retry after writer finishes')
    if output != memory:
        atomic_write(memory_path, output)
    print(json.dumps({'decisions': Counter(r['decision'] for r in report),
                      'memory_sha256': digest(output)}, ensure_ascii=False))


if __name__ == '__main__':
    main()
