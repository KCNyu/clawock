"""One prepare/submit contract for scheduled brief, report and watch slots."""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
from copy import copy
from pathlib import Path

from clawock import prose_claims, sessions
from clawock.automation.delivery_receipts import receipt_path
from clawock.context.intraday_packet import packet_dir
from clawock.harness.artifacts import clawock_argv
from clawock.harness.validation import REPORT_CHAR_LIMITS, is_soft_char_limit
from clawock.safe_io import safe_write_json, safe_write_text, temp_dir_lock
from clawock.workspace import workspace_root

VERSION = 1
RECEIPT_KEYS = ('wechat_sent', 'telegram_sent', 'delivered', 'send_claim',
                'commit_ok', 'data_plane_status', 'narrative_status',
                'dashboard_published', 'heartbeat', 'projection_status', 'publication_ready')
CONTEXT_KEYS = ('parts', 'complete', 'slot', 'delivery_mode', 'coverage_refs',
                'news_cites', 'mover_tickers', 'prose_path', 'sidecar_path', 'reference_modes')


def issue(code, severity, message, path, **details):
    return dict(code=code, severity=severity, message=str(message), path=path, **details)


def findings(messages, status, workflow):
    result = []
    for message in messages:
        message = str(message)
        severity = ('advisory' if message.endswith('(advisory)') else
                    'warning' if is_soft_char_limit(message) else
                    'error' if status in ('fail', 'revise') or status.endswith('_error') else 'warning')
        path = '/judgment' if workflow == 'brief' else '/prose'
        code = status if status.endswith('_error') else 'postflight_validation'
        if status.endswith('_error'):
            path = '/'
        details = {}
        ref = re.search(r'(/(?:ctx|packet|compute|decision)/[^\s：|]+)(?:\|([^\s：]+))?', message)
        if ref:
            details = {'reference': ref[1]}
            if ref[2]:
                details['display'] = ref[2]
            code = 'fact_reference'
        if 'context_id 不匹配' in message or 'context_generation_id' in message:
            code, path = 'generation_mismatch', '/context_id'
        plan = re.search(r'plan decisions\[(\d+)\] ([a-z_]+)', message)
        judgment = re.search(r'judgment ([a-z_]+)(?:\[(\d+)\])?(?:\.([a-z_]+))?', message)
        if plan:
            from clawock.decision.brief_prose import PLAN_TEXT_PATHS

            field = next((suffix for suffix in PLAN_TEXT_PATHS if suffix[-1] == plan[2]),
                         ('debate', 'frames') if plan[2] == 'frames' else (plan[2],))
            path = '/'.join(('/plan/decisions', plan[1], *field))
        elif judgment:
            path = '/'.join(filter(None, ('/judgment', *judgment.groups())))
        elif '下一触发' in message:
            path = '/prose/next_trigger'
        result.append(issue(code, severity, message, path, **details))
    # Identical (message, path) pairs are the same finding twice; only distinct
    # rows reach the model. Per-item messages now carry their item text, so a
    # repeated rule over different items survives the fold.
    seen = set()
    folded = []
    for row in result:
        key = (row['message'], row['path'])
        if key in seen:
            continue
        seen.add(key)
        folded.append(row)
    return folded


def _receipt(output):
    """Compatibility adapter for existing phase CLIs, including progress lines."""
    decoder = json.JSONDecoder()
    for match in reversed(list(re.finditer(r'^\{', output, re.MULTILINE))):
        try:
            payload, _ = decoder.raw_decode(output, match.start())
        except ValueError:
            continue
        if isinstance(payload, dict) and isinstance(payload.get('status'), str):
            return payload
    return {}


def _run(args, phase, flags, root):
    command = clawock_argv(args.workflow, phase, *flags, '--workspace', str(root))
    if args.profile:
        command += ['--profile', args.profile]
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    receipt = _receipt(result.stdout)
    if result.returncode and not receipt:
        # Child exceptions and failures before the phase can emit a receipt have
        # no validation verdict. Preserve the diagnostic tail as one issue.
        error = next(iter(reversed(result.stderr.strip().splitlines())), 'phase exited without a receipt')
        status = f'{phase}_error'
        receipt = {'status': status, 'issues': [error[:400]]}
    return result.returncode, receipt


def _brief_context(root, date):
    context = root / 'memory' / '.tmp' / f'brief-context-{date}.json'
    return context, json.loads(context.read_text(encoding='utf-8'))


def market_authoring(workflow, ctx):
    modes, fields = prose_claims.reference_contract(ctx)
    if workflow == 'report':
        from clawock.harness.report import assemble_message
    else:
        from clawock.harness.intraday_postflight import (
            JUDGMENT_SOFT_LIMIT, assemble_message,
        )

    fixed = len(assemble_message(ctx, ''))
    soft = REPORT_CHAR_LIMITS['soft']
    authoring = {
        'assembled_soft_chars': soft,
        'fixed_card_chars': fixed,
        'rendered_prose_budget_chars': max(0, soft - fixed - 2),
        'no_reduce_advice': sorted(ticker for ticker, policy in
                                   (ctx.get('holding_policies') or {}).items()
                                   if isinstance(policy, dict) and policy.get('forbid_reduce_advice')),
    }
    if workflow == 'intraday':
        authoring['judgment_soft_chars'] = JUDGMENT_SOFT_LIMIT
        authoring['next_trigger_refs'] = prose_claims.trigger_references(ctx)
    return {'reference_modes': modes, 'reference_fields': fields, 'authoring': authoring}


def _prepare(args, root, flags, response):
    extra = [] if args.workflow == 'brief' else ['--packet-files']
    if args.cron_job:
        extra += ['--cron-job', args.cron_job]
    code, receipt = _run(args, 'preflight', flags + extra, root)
    if args.workflow == 'brief' and receipt.get('status') != 'market_closed':
        ready = (code, receipt.get('status')) in {(0, 'ok'), (1, 'warning')}
        if ready:
            context_path, ctx = _brief_context(root, response['date'])
            generation = ctx.get('generation_id')
            manifest = context_path.with_suffix('') / 'manifest.json'
            if not generation or generation != receipt.get('context_id'):
                raise ValueError('brief preflight receipt does not match the context generation')
            if json.loads(manifest.read_text(encoding='utf-8')).get('generation_id') != generation:
                raise ValueError('brief preflight manifest does not match the context generation')
            receipt = dict(status='ok', context_id=generation, complete=True, manifest=str(manifest),
                           issues=ctx.get('issues', []))
            code = 0
    generation = receipt.get('context_id') or receipt.get('generation_id')
    status = receipt.get('status', 'preflight_error')
    response.update(status=status, context_id=generation, generation=generation)
    response['context'] = {key: receipt[key] for key in (*CONTEXT_KEYS, 'manifest') if key in receipt}
    if status == 'ok' and code == 0 and generation and receipt.get('complete'):
        if args.workflow == 'intraday' and receipt.get('delivery_mode') in {'no_change', 'unchanged_receipt'}:
            submission = copy(args)
            submission.context_id = generation
            response['stage'] = 'submit'
            return _submit(submission, root, flags, response)
        if args.workflow == 'brief':
            response['issues'] = [issue('preflight_notice', 'warning', message, '/context')
                                  for message in receipt.get('issues', ())]
            response['context']['author_paths'] = {key: str(path) for key, path in
                                                   _brief_drafts(root, response['date'], ctx).items()}
        elif receipt.get('prose_path'):
            path = Path(receipt['prose_path']).parent / 'context.json'
            ctx = json.loads(path.read_text(encoding='utf-8'))
            if ctx.get('context_id') != generation:
                raise ValueError('market packet does not match the context generation')
            response['context'].update(market_authoring(args.workflow, ctx))
        return 0
    if status == 'market_closed' and code == 0:
        return 0
    messages = receipt.get('issues') or [receipt.get('error') or receipt.get('reason') or status]
    response['issues'] = [issue('preflight_failed', 'error', message, '/context')
                          for message in messages]
    return code or 2



def _brief_drafts(root, date, context):
    from clawock.decision.brief_prose import plan_draft_path

    tmp = root / 'memory' / '.tmp'
    plan = (plan_draft_path(root, date) if prose_claims.enabled(context)
            else root / 'memory' / f'{date}-plan.json')
    return {'plan': plan,
            'judgment': tmp / f'brief-judgment-{date}.json',
            'insights': tmp / f'brief-insights-draft-{date}.json'}


def _pointer_field(node, key):
    if isinstance(node, list) and key.isdecimal() and str(int(key)) == key:
        return int(key)
    if isinstance(node, dict) and key:
        return key
    raise ValueError(f'invalid patch segment: {key}')


def _prose_excerpt_span(prose, old):
    """Locate the unique excerpt `old` in the authored prose, as an original span.

    The model copies excerpts between tool results and the patch file, so its
    copy can drift from the file (whitespace, or an excerpt taken from the
    already-rendered card instead of the authored draft). Exact match first;
    then a whitespace-tolerant retry so a drifted copy still lands on the same
    sentence instead of rejecting the whole patch.
    """
    count = prose.count(old)
    if count == 1:
        start = prose.find(old)
        return start, start + len(old)
    if count > 1:
        raise ValueError('each prose replacement must match one unique excerpt')
    folded_old = re.sub(r'\s+', '', old)
    if len(folded_old) < 6:
        raise ValueError('each prose replacement must match one unique excerpt')
    folded = re.sub(r'\s+', '', prose)
    found = []
    index = 0
    while True:
        hit = folded.find(folded_old, index)
        if hit < 0:
            break
        found.append(hit)
        index = hit + 1
    if len(found) != 1:
        raise ValueError('each prose replacement must match one unique excerpt')
    positions = [position for position, char in enumerate(prose) if not char.isspace()]
    return positions[found[0]], positions[found[0] + len(folded_old) - 1] + 1


def _apply_patch(path, drafts):
    edits = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(edits, dict) or not edits:
        raise ValueError('patch must be a nonempty JSON object')
    missing = edits.keys() - drafts.keys()
    if missing:
        raise ValueError(f'unsupported patch target: {sorted(missing)[0]}')
    updated = {}
    for kind, changes in edits.items():
        target = drafts[kind]
        if kind == 'prose':
            prose = target.read_text(encoding='utf-8')
            for change in changes:
                old, new = change['old'], change['new']
                if not isinstance(old, str) or not old:
                    raise ValueError('each prose replacement must match one unique excerpt')
                start, end = _prose_excerpt_span(prose, old)
                prose = prose[:start] + new + prose[end:]
            updated[target] = prose
            continue
        draft = json.loads(target.read_text(encoding='utf-8'))
        for pointer, value in changes.items():
            if not pointer.startswith('/') or pointer == '/context_generation_id':
                raise ValueError(f'invalid patch path: {pointer}')
            parts = [part.replace('~1', '/').replace('~0', '~') for part in pointer[1:].split('/')]
            node = draft
            for key in parts[:-1]:
                node = node[_pointer_field(node, key)]
            node[_pointer_field(node, parts[-1])] = value
        updated[target] = draft
    # All path and excerpt checks complete before the first write.
    for target, document in updated.items():
        if isinstance(document, str):
            safe_write_text(target, document)
        else:
            safe_write_json(target, document, strict=True)

def _token_excerpt(prose, reference):
    """The authored sentence holding a failed reference token, verbatim."""
    marker = f'[[{reference}'
    index = prose.find(marker)
    if index < 0:
        return None
    start = index
    while start > 0 and prose[start - 1] not in '。；\n':
        start -= 1
    end = index
    while end < len(prose) and prose[end] not in '。；\n':
        end += 1
    while end < len(prose) and prose[end] in '。；':
        end += 1
    return prose[start:end]


def _named_tickers(message):
    return re.findall(r'[A-Za-z0-9]{2,8}', message.split('：')[-1])


def _enrich_prose_issues(issues, prose, ctx):
    """Attach machine-quoted excerpts and ready-made tokens to revise issues.

    The model can only repair mechanically when each blocking issue names the
    exact place: the authored sentence for a bad reference, the exact cite
    token for a missing per-ticker citation. Without those the agent
    reverse-engineers the validator and burns the whole job budget (#3842
    follow-up: 2026-12-01 港股午盘 29 turns, timeout; 港股收盘 patch drift).
    """
    enriched = []
    for row in issues:
        row = dict(row)
        reference = row.get('reference')
        if reference:
            excerpt = _token_excerpt(prose, reference)
            if excerpt:
                row['excerpt'] = excerpt
                row['fix'] = ('改写这段原文：把无法核对的值改成「未取到」并去掉引用，'
                              '或换成本代存在的字段引用')
        message = row.get('message', '')
        if '逐票资讯漏引' in message:
            from clawock.harness.report import live_news_references

            if isinstance((ctx.get('live_information') or {}).get('summary'), dict):
                tokens = []
                for ticker in _named_tickers(message):
                    paths = live_news_references(ctx).get(ticker) or []
                    if paths:
                        tokens.append(f'[[{paths[0]}|cite]]')
                if tokens:
                    row['suggestion'] = f'情绪面该票的资讯句后粘贴引用：{"、".join(tokens)}'
        elif '异动归因漏写' in message:
            tokens = [f'[[/ctx/anomalies/{index}/ticker]]'
                      for index, entry in enumerate(ctx.get('anomalies') or ())
                      if entry.get('ticker')]
            if tokens:
                row['suggestion'] = f'异动句用本代引用：{"、".join(tokens)}'
        enriched.append(row)
    return enriched


def _claim_brief_revision(context_path, generation):
    if not re.fullmatch(r'[0-9a-f]{16}', generation):
        return False
    try:
        (context_path.with_suffix('') / generation / 'revise').touch(exist_ok=False)
    except OSError:
        return False
    return True


def _submit(args, root, flags, response):
    if not args.context_id:
        raise ValueError('submit requires --context-id')
    response.update(context_id=args.context_id, generation=args.context_id)
    tmp = root / 'memory' / '.tmp'
    packet_ctx = None
    if args.workflow == 'brief':
        context_path, ctx = _brief_context(root, response['date'])
        if ctx.get('generation_id') != args.context_id:
            response.update(status='input_error', issues=[
                issue('generation_mismatch', 'error', '当前简报属于另一代', '/context_id')])
            return 2
        drafts = _brief_drafts(root, response['date'], ctx)
    else:
        flags += ['--context-id', args.context_id]
        if args.workflow == 'report':
            target = packet_dir(tmp, args.market, args.context_id, namespace='report-packets')
            text = target / 'report-prose.md'
        else:
            target = packet_dir(tmp, args.market, args.context_id)
            text = target / f'intraday-prose-{args.market}.md'
        ctx_file = target / 'context.json'
        if ctx_file.is_file():
            try:
                packet_ctx = json.loads(ctx_file.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                packet_ctx = None
        drafts = {'prose': text}
        if args.workflow == 'report' or text.is_file():
            flags += ['--text-file', str(text)]
        if target.is_dir():
            flags += ['--artifact-file', str(target / 'rendered.txt')]
    if args.patch_file:
        _apply_patch(args.patch_file, drafts)
    code, receipt = _run(args, 'postflight', flags, root)
    status = receipt.get('status', 'postflight_error')
    response.update(status=status, issues=findings(receipt.get('issues', ()), status, args.workflow),
                    artifacts=receipt.get('files_checked', {}),
                    delivery={key: receipt[key] for key in RECEIPT_KEYS if key in receipt},
                    artifact_version=receipt.get('brief_version'))
    response['artifacts'] = {name: value for name, value in response['artifacts'].items()
                             if value and Path(value).is_file()}
    if rendered := response['artifacts'].get('rendered'):
        response['artifact_version'] = hashlib.sha256(Path(rendered).read_bytes()).hexdigest()
    if any(response['delivery'].get(channel) is True for channel in ('wechat_sent', 'telegram_sent')):
        marker = receipt_path(tmp, args.workflow, market=args.market, phase=args.phase, date=response['date'])
        if marker.is_file():
            response['delivery']['receipt_path'] = str(marker)
    if not receipt:
        response['issues'].append(issue('missing_postflight_receipt', 'error',
                                        'postflight 未返回结果', '/'))
        return code or 2
    response['issues'].extend(findings(receipt.get('projection_issues', ()), status, args.workflow))
    if status == 'fail' and args.workflow == 'brief' and not args.patch_file:
        editable = any(finding['path'].startswith(('/judgment', '/plan'))
                       for finding in response['issues'])
        if editable and _claim_brief_revision(context_path, args.context_id):
            response.update(status='revise', validation_status='fail')
            return 0
    if status == 'revise':
        # Some legacy phase commands cap displayed findings. The structured
        # receipt carries the complete revision list when the phase supplies it.
        response['issues'] = findings(receipt.get('revision_issues', receipt.get('issues', ())),
                                      status, args.workflow)
        if packet_ctx is not None and text.is_file():
            response['issues'] = _enrich_prose_issues(
                response['issues'], text.read_text(encoding='utf-8'), packet_ctx)
    return code



def _replay(args, root, flags, response):
    if args.workflow == 'brief':
        if args.context_file or args.prose_file:
            raise ValueError('brief replay reads the workspace run bundle and drafts')
        code, receipt = _run(args, 'postflight', ['--preview-only'], root)
        if not receipt:
            raise ValueError('brief replay produced no receipt')
        generation = receipt.get('context_id')
        status = receipt['status']
        issues = receipt.get('issues', ())
    else:
        if not args.context_file:
            raise ValueError('replay requires --context-file')
        ctx = json.loads(args.context_file.read_text(encoding='utf-8'))
        if ctx.get('market') != args.market or (
                args.workflow == 'report' and ctx.get('phase') != args.phase):
            raise ValueError('saved context belongs to another market or phase')
        if ctx.get('status') == 'market_closed':
            response.update(status='market_closed', date=args.date or ctx.get('date'),
                            issues=[issue('market_closed', 'advisory',
                                          ctx.get('reason') or '休市', '/context')])
            return 0
        generation = ctx.get('context_id')
        if not generation:
            raise ValueError('saved context has no context_id')
        if args.date and ctx.get('date') != args.date:
            raise ValueError('saved context belongs to another date')
        if args.context_id and generation != args.context_id:
            raise ValueError('saved context_id does not match')
        response['date'] = ctx.get('date')
        mode = ctx.get('delivery_mode')
        if args.workflow == 'intraday' and mode in {'no_change', 'unchanged_receipt'}:
            status, issues = ('no_change' if mode == 'no_change' else 'pass'), []
        else:
            if not args.prose_file:
                raise ValueError('replay requires --prose-file for this context')
            prose = args.prose_file.read_text(encoding='utf-8')
            if args.workflow == 'report':
                from clawock.harness.report import categorize, prepare_report

                _, issues = prepare_report(ctx, prose, root)
                status = categorize(issues)
            elif mode == 'review_candidate' and prose.strip() == 'SILENT':
                status, issues = 'no_change', []
            else:
                from clawock.harness.intraday_postflight import categorize, prepare_prose

                _, _, issues, _ = prepare_prose(ctx, prose, root)
                status = categorize(issues)
        code = 2 if status == 'fail' else 0
    response.update(status=status, generation=generation, context_id=generation,
                    issues=findings(issues, status, args.workflow))
    return code

def main(args):
    today = sessions.hkt_today().isoformat()
    response = dict(version=VERSION, workflow=args.workflow, stage=args.stage, date=args.date or today,
                    status='input_error', context_id=None, generation=None, issues=[], context={},
                    artifacts={}, delivery={}, artifact_version=None)
    try:
        if args.stage != 'submit' and args.patch_file:
            raise ValueError('--patch-file requires submit')
        if args.stage != 'replay' and (args.context_file or args.prose_file):
            raise ValueError('saved files require replay')
        if args.date and args.date != today and (args.stage != 'replay' or args.workflow == 'brief'):
            raise ValueError('scheduled pipeline date must match today in HKT')
        if args.workflow == 'brief':
            if args.market or args.phase or args.cron_job:
                raise ValueError('brief does not take market, phase or cron-job')
            flags = []
        else:
            if not args.market:
                raise ValueError('market is required')
            flags = ['--market', args.market]
            if args.workflow == 'report':
                if ((args.market, args.phase) not in
                        {('hk', 'open'), ('hk', 'mid'), ('hk', 'pm'), ('hk', 'close'),
                         ('us', 'open'), ('us', 'close')} or args.cron_job):
                    raise ValueError('invalid market/phase for report')
                flags += ['--phase', args.phase]
            elif args.phase:
                raise ValueError('phase is only used by report')
        root = (args.workspace or workspace_root()).expanduser().resolve()
        action = {'prepare': _prepare, 'submit': _submit, 'replay': _replay}[args.stage]
        if args.stage == 'replay':
            code = action(args, root, flags, response)
        else:
            # Keep same-market pipeline calls from replacing an active context during submit.
            with temp_dir_lock(root / (args.workflow + '-' + (args.market or '')), 'pipeline'):
                code = action(args, root, flags, response)
    except Exception as exc:
        response['issues'] = [issue('pipeline_error', 'error',
                                    f'{type(exc).__name__}: {exc}'[:400], '/')]
        response['status'] = 'pipeline_error'
        code = 2
    advisory_count = sum(row['severity'] == 'advisory' for row in response['issues'])
    if advisory_count > 12:
        remaining = 12
        compact = []
        for row in response['issues']:
            if row['severity'] == 'advisory':
                if not remaining:
                    continue
                remaining -= 1
            compact.append(row)
        response.update(issues=compact, omitted_advisories=advisory_count - 12)
    print(json.dumps(response, ensure_ascii=False, separators=(',', ':')))
    return code
