#!/usr/bin/env python3
"""Check recorded ablation evidence; never run models or authorize deletion.

python3 evals/check_ablation.py --registration registration.json --evidence evidence.json
Receipts must come from the experiment recorder. Consistency is not attestation:
this checker cannot prove that a recorder truthfully captured context or isolation.
"""
from __future__ import annotations

import argparse
from datetime import datetime
import hashlib
import json
import math
from pathlib import Path
import re
import statistics

CONDITIONS = ('A', 'B', 'C')


class InvalidEvidence(ValueError):
    pass


def require(ok, path, message):
    if not ok:
        raise InvalidEvidence(f'{path}: {message}')


def object_at(value, path):
    require(isinstance(value, dict), path, 'expected object')
    return value


def text(value, path):
    require(isinstance(value, str) and bool(value.strip()), path, 'expected nonempty string')
    return value


def strings(value, path):
    require(isinstance(value, list), path, 'expected list')
    for i, item in enumerate(value):
        text(item, f'{path}[{i}]')
    require(len(value) == len(set(value)), path, 'duplicate entries')
    return value


def number(value, path, low, high):
    require(type(value) in (int, float) and low <= value <= high
            and math.isfinite(value), path, f'expected finite number in [{low}, {high}]')
    return value


def integer(value, path, minimum=0):
    require(type(value) is int and value >= minimum, path, f'expected integer >= {minimum}')
    return value


def timestamp(value, path):
    try:
        parsed = datetime.fromisoformat(text(value, path).replace('Z', '+00:00'))
    except ValueError as exc:
        raise InvalidEvidence(f'{path}: invalid timestamp') from exc
    require(parsed.utcoffset() is not None, path, 'timezone required')
    return parsed


def digest(value, path):
    require(isinstance(value, str) and re.fullmatch('[0-9a-f]{64}', value) is not None,
            path, 'expected SHA-256 hex digest')
    return value


def _validate(registration, evidence, registration_sha256):
    reg = object_at(registration, 'registration')
    data = object_at(evidence, 'evidence')
    for name, obj in [('registration', reg), ('evidence', data)]:
        require(type(obj.get('schema_version')) is int and obj['schema_version'] == 1,
                name, 'unsupported schema_version')
    registered = timestamp(reg.get('registered_at'), 'registered_at')
    replicates = integer(reg.get('replicates'), 'replicates', 3)
    tasks = strings(reg.get('tasks'), 'tasks')
    require(bool(tasks), 'tasks', 'at least one task required')
    auto_max = number(reg.get('automated_max'), 'automated_max', 0, 100)
    judge_max = number(reg.get('judge_max'), 'judge_max', 0, 100)
    require(auto_max > 0 and judge_max > 0, 'rubric', 'both graders must contribute')
    margin = number(reg.get('retain_margin'), 'retain_margin', 0, auto_max + judge_max)
    require(margin > 0, 'retain_margin', 'must be positive')
    policies = object_at(reg.get('conditions'), 'registration.conditions')
    conditions = object_at(data.get('conditions'), 'evidence.conditions')
    require(set(policies) == set(conditions) == set(CONDITIONS), 'conditions', 'expected A/B/C')
    errors = []
    fingerprints = []
    allowed_sources, allowed_skills = {}, {}
    for condition in CONDITIONS:
        policy = object_at(policies[condition], f'policy.{condition}')
        observed = object_at(conditions[condition], f'conditions.{condition}')
        required = strings(policy.get('required_scopes'), f'{condition}.required_scopes')
        require(bool(required), f'{condition}.required_scopes', 'must not be empty')
        scopes = strings(observed.get('scopes'), f'{condition}.scopes')
        if set(required) != set(scopes):
            errors.append(f'{condition}: missing or unexpected corpus scopes')
        allowed_sources[condition] = strings(policy.get('instruction_sources'),
                                             f'{condition}.instruction_sources')
        allowed_skills[condition] = strings(policy.get('skills'), f'{condition}.skills')
        fingerprints.append(digest(observed.get('nontext_sha256'), f'{condition}.nontext_sha256'))
    if len(set(fingerprints)) != 1:
        errors.append('conditions: nontext fingerprints differ')
    require(not allowed_skills['C'], 'C.skills', 'zero skills required')
    minimal_sources = allowed_sources['C']
    require(len(minimal_sources) == 1, 'C.instruction_sources',
            'exactly one minimal root source required')
    runs = data.get('runs')
    require(isinstance(runs, list), 'runs', 'expected list')
    expected = {(c, task, rep) for c in CONDITIONS for task in tasks
                for rep in range(1, replicates + 1)}
    seen, sessions, artifacts, authors = set(), set(), {}, set()
    for i, raw in enumerate(runs):
        path = f'runs[{i}]'
        run = object_at(raw, path)
        condition = text(run.get('condition'), path + '.condition')
        task = text(run.get('task'), path + '.task')
        replicate = integer(run.get('replicate'), path + '.replicate', 1)
        identity = (condition, task, replicate)
        if identity not in expected or identity in seen:
            errors.append(f'{path}: unexpected or duplicate replicate')
        seen.add(identity)
        session = text(run.get('session_id'), path + '.session_id')
        if session in sessions:
            errors.append(f'{path}: reused session')
        sessions.add(session)
        artifact = text(run.get('artifact_id'), path + '.artifact_id')
        if artifact in artifacts:
            errors.append(f'{path}: duplicate artifact')
        artifacts[artifact] = run
        authors.add(text(run.get('model'), path + '.model'))
        if run.get('registration_sha256') != registration_sha256:
            errors.append(f'{path}: registration digest mismatch')
        if timestamp(run.get('started_at'), path + '.started_at') <= registered:
            errors.append(f'{path}: registration not before run')
        if run.get('status') != 'completed':
            errors.append(f'{path}: incomplete run')
        usage = object_at(run.get('usage'), path + '.usage')
        for unit in ('input_tokens', 'output_tokens'):
            integer(usage.get(unit), path + '.usage.' + unit, 1)
        audit = object_at(run.get('audit'), path + '.audit')
        if audit.get('complete') is not True:
            errors.append(f'{path}: incomplete context audit')
        if strings(audit.get('leaks'), path + '.audit.leaks'):
            errors.append(f'{path}: context leak')
        skills = strings(audit.get('skills'), path + '.audit.skills')
        sources = strings(audit.get('instruction_sources'), path + '.audit.instruction_sources')
        if condition in CONDITIONS and (
                not set(skills) <= set(allowed_skills[condition])
                or not set(sources) <= set(allowed_sources[condition])):
            errors.append(f'{path}: unregistered instruction source or skill')
        if condition == 'C' and (skills or set(sources) != set(minimal_sources)):
            errors.append(f'{path}: C is not minimal root with zero skills')
        if run.get('probe_completed') is not True:
            errors.append(f'{path}: missing automated probe result')
        number(run.get('automated_score'), path + '.automated_score', 0, auto_max)
    if seen != expected:
        errors.append('runs: missing or unexpected replicate coverage')
    if len(authors) != 1:
        errors.append('runs: author model differs across conditions')
    judge = object_at(data.get('judge'), 'judge')
    if text(judge.get('model'), 'judge.model') in authors:
        errors.append('judge: author model cannot be independent judge')
    if judge.get('blinded') is not True:
        errors.append('judge: blinding not recorded')
    grades = judge.get('grades')
    require(isinstance(grades, list), 'judge.grades', 'expected list')
    scores = {}
    for i, raw in enumerate(grades):
        grade = object_at(raw, f'judge.grades[{i}]')
        artifact = text(grade.get('artifact_id'), f'judge.grades[{i}].artifact_id')
        if artifact in scores:
            errors.append('judge: duplicate artifact grade')
        scores[artifact] = number(grade.get('score'), f'judge.grades[{i}].score', 0, judge_max)
    if set(scores) != set(artifacts):
        errors.append('judge: grades do not match run artifacts')
    if errors:
        return {'eligible_for_comparison': False, 'errors': errors, 'comparisons': []}
    medians = {task: {c: statistics.median(
        run['automated_score'] + scores[artifact] for artifact, run in artifacts.items()
        if run['condition'] == c and run['task'] == task) for c in CONDITIONS} for task in tasks}
    comparisons = [
        {'larger': large, 'smaller': small, 'task': task,
         'difference': values[large] - values[small],
         'meets_retention_margin': values[large] - values[small] >= margin}
        for task, values in medians.items() for large, small in zip(CONDITIONS, CONDITIONS[1:])
    ]
    return {'eligible_for_comparison': True, 'errors': [], 'medians': medians,
            'comparisons': comparisons}


def validate(registration_bytes: bytes, evidence):
    try:
        registration = load_json(registration_bytes)
        return _validate(registration, evidence, hashlib.sha256(registration_bytes).hexdigest())
    except (ValueError, UnicodeError) as exc:
        return {'eligible_for_comparison': False, 'errors': [str(exc)], 'comparisons': []}


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise InvalidEvidence(f'duplicate JSON key: {key}')
        result[key] = value
    return result


def load_json(raw):
    def invalid_constant(value):
        raise InvalidEvidence(f'nonfinite JSON constant: {value}')
    return json.loads(raw, object_pairs_hook=_pairs, parse_constant=invalid_constant)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--registration', type=Path, required=True)
    parser.add_argument('--evidence', type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        raw = args.registration.read_bytes()
        result = validate(raw, load_json(args.evidence.read_bytes()))
    except (OSError, ValueError, UnicodeError) as exc:
        result = {'eligible_for_comparison': False, 'errors': [str(exc)], 'comparisons': []}
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    return 0 if result['eligible_for_comparison'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
