#!/usr/bin/env python3
"""Measure bootstrap source text, not backend tokens or the whole system prompt.

Usage: python3 ops/ci/check_bootstrap.py WORKSPACE [--before OTHER_WORKSPACE]
Counts UTF-16 code units, matching JavaScript string.length in OpenClaw.
Manifest budgets are project review targets, not provider context limits.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def measure(workspace: Path) -> dict:
    manifest = json.loads((ROOT / 'src/clawock/context/manifest.json').read_text())
    budget = manifest['review_budgets']
    names = list(dict.fromkeys(name for p in manifest['profiles'].values() for name in p['bootstrap']))
    files = {}
    errors = []
    for name in names:
        path = workspace / name
        if not path.is_file():
            files[name] = {'present': False, 'chars': 0, 'lines': 0, 'bytes': 0}
            if name not in manifest['local_projections'] and name not in manifest.get('lifecycle', {}):
                errors.append(f'missing {name}')
            continue
        text = path.read_text(encoding='utf-8')
        files[name] = {'present': True, 'chars': len(text.encode('utf-16-le')) // 2,
                       'lines': len(text.splitlines()), 'bytes': len(text.encode('utf-8'))}
        if not text.strip():
            errors.append(f'empty {name}')
        if files[name]['chars'] > budget['file_chars']:
            errors.append(f"{name} exceeds {budget['file_chars']} chars")
    memory = files['MEMORY.md']
    if memory['chars'] > budget['memory_chars'] or memory['lines'] > budget['memory_lines']:
        errors.append('MEMORY.md exceeds project memory budget')
    profiles = {}
    for name, profile in manifest['profiles'].items():
        present = [file for file in profile['bootstrap'] if files[file]['present']]
        profiles[name] = {'files': present, **{
            unit: sum(files[file][unit] for file in present) for unit in ('chars', 'lines', 'bytes')
        }}
        profiles[name]['applicable'] = not any(
            rule['profile'] == name and rule.get('completed_when_absent') and not files[file]['present']
            for file, rule in manifest.get('lifecycle', {}).items()
        )
        if profiles[name]['chars'] > budget['profile_chars']:
            errors.append(f"{name} exceeds {budget['profile_chars']} chars")
    return {'files': files, 'profiles': profiles,
            'unique_total': {unit: sum(row[unit] for row in files.values())
                             for unit in ('chars', 'lines', 'bytes')},
            'errors': errors, 'ok': not errors}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('workspace', type=Path)
    parser.add_argument('--before', type=Path)
    args = parser.parse_args()
    after = measure(args.workspace)
    report = {'after': after}
    if args.before:
        report['before'] = measure(args.before)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if after['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
