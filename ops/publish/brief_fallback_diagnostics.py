"""Publish only allowlisted diagnostics from an off-host brief attempt.

The runner stream and receipts can contain unpublished prose, financial data,
and free-form output from Git and APIs. Keep line order and validation findings
without copying any free-form field to the public artifact.
"""

import json
from pathlib import Path
import re
import sys


STATUS_FIELDS = {
    'status': {'pass', 'warn', 'fail', 'market_closed', 'already_delivered'},
    'projection_status': {'valid', 'invalid', 'missing', 'written', 'failed', 'skipped'},
    'data_plane_status': {'published', 'failed', 'skipped', 'unavailable', 'lock_busy',
                          'rebuild_failed', 'publish_failed', 'current'},
}

CATEGORIES = {
    'ledger_booking': ('ledger booking blocked', 'booking failed'),
    'content_rejected': ('skipped (status=fail)',),
    'dry_run': ('skipped (dry-run)',),
    'validation_missing': ('缺失',),
    'validation_parse': ('解析失败', '标准化失败'),
    'validation_generation': ('generation_id', 'decision packet 不可用'),
    'validation_template': ('敷衍词', '表格 #', 'plan.json harness', 'watch_levels'),
    'validation_book': ('book totals mismatch', 'book inputs invalid', '仓位支配度不符'),
    'validation_plan': ('判断与计划股数冲突', '执行计数口径不符', '[RATIONALE_PRICE_SCALE]'),
    'validation_provenance': ('private topic', 'context 里没有的数字', '数值声明'),
    'validation_judgment': ('judgment',),
    'validation_readability': ('readability', '字节', '正文过长'),
    'credential_scan': ('credential scan', 'credential-shaped value'),
    'dashboard_reconciliation': ('dashboard reconciliation failed', 'money reconciliation'),
    'dashboard_lock': ('dashboard build SKIPPED',),
    'dashboard_build': ('dashboard build FAILED',),
    'deploy_dispatch': ('site deploy was not requested', 'requested deployment'),
    'git_rejected': ('[rejected]', '[remote rejected]', 'non-fast-forward'),
    'git_failed': ('git failed:', 'failed to push', 'Permission denied (publickey)'),
    'publish_generation': ('data-plane publish FAILED', 'data-plane publish failed:'),
    'timeout': ('timed out', 'TimeoutExpired', 'exceeded'),
}

PHASE_EXIT = re.compile(
    r'offhost phase (fetch_data_plane|dashboard_build|decision_map|publish_generation) exit (-?\d{1,3})'
)


def categories(line):
    return [name for name, markers in CATEGORIES.items()
            if any(marker in line for marker in markers)] or ['unclassified']


def log_entry(line):
    match = PHASE_EXIT.fullmatch(line)
    if match:
        return {'phase': match[1], 'exit': int(match[2])}
    return categories(line)


def read_object(path):
    try:
        value = json.loads(path.read_text())
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return {'receipt_state': 'unreadable'}
    return value if isinstance(value, dict) else {'receipt_state': 'unreadable'}


def receipt_fields(receipt, bool_fields):
    if receipt is None:
        return {'receipt_state': 'missing'}
    if receipt.get('receipt_state') == 'unreadable':
        return {'receipt_state': 'unreadable'}
    return {key: receipt[key] for key in bool_fields if type(receipt.get(key)) is bool}


def diagnostics(runner, logs):
    result = read_object(runner / 'postflight.json')
    verdict = receipt_fields(result, ('publication_ready', 'commit_ok'))
    if result:
        for key, allowed in STATUS_FIELDS.items():
            value = result.get(key)
            if isinstance(value, str) and value in allowed:
                verdict[key] = value
        for key in ('issues', 'projection_issues'):
            if isinstance(result.get(key), list):
                verdict[key] = [categories(str(issue)) for issue in result[key]]
        if isinstance(result.get('commit_msg'), str):
            verdict['commit_msg_categories'] = categories(result['commit_msg'])

    build = read_object(logs / 'dashboard_build_status.json')
    build_receipt = receipt_fields(build, ('ok', 'build_ok', 'publish_ok', 'lock_busy'))
    if build and build.get('publish_ok', False) is None:
        build_receipt['publish_ok'] = None
    gate = read_object(logs / 'brief_postflight_status.json')
    exit_path = runner / 'postflight.exit'
    exit_text = exit_path.read_text().strip() if exit_path.is_file() else ''
    lines = (runner / 'postflight.log').read_text(errors='replace').splitlines()
    return {
        'postflight_exit': int(exit_text) if re.fullmatch(r'\d{1,3}', exit_text) else None,
        'result': verdict,
        'gate': receipt_fields(gate, ('publish_ok',)),
        'dashboard_build': build_receipt,
        'log': [log_entry(line) for line in lines],
    }


if __name__ == '__main__':
    runner_path, logs_path = map(Path, sys.argv[1:])
    output = diagnostics(runner_path, logs_path)
    (runner_path / 'brief-postflight-diagnostics.json').write_text(
        json.dumps(output, ensure_ascii=False, indent=2) + '\n',
    )
