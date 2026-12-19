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
from clawock.harness.validation import (
    REPORT_CHAR_LIMITS,
    is_soft_char_limit,
    line_authoring,
    line_catalog,
    mentions_ticker,
    section_body,
    section_marker_end,
)
from clawock.safe_io import safe_write_json, safe_write_text, temp_dir_lock
from clawock.workspace import workspace_root

VERSION = 1
RECEIPT_KEYS = ('wechat_sent', 'telegram_sent', 'wechat_failure_kind', 'delivered',
                'send_claim', 'commit_ok', 'data_plane_status', 'narrative_status',
                'dashboard_published', 'heartbeat', 'projection_status', 'publication_ready')
CONTEXT_KEYS = ('parts', 'complete', 'slot', 'delivery_mode', 'coverage_refs',
                'news_cites', 'mover_tickers', 'prose_path', 'sidecar_path', 'reference_modes')


_INLINE_PLACEHOLDER_RULE = (
    '[[/ctx/...]] 为行内替换占位符，程序直接展开为实际值；'
    '切勿在令牌前后重复手写代码、数字、正负号或单位；数值字段用斜杠而非竖线'
)
_ANOMALY_DIMENSIONS = ['消息面/一手公告', '情绪/同业面', '基本面/论点']


def issue(code, severity, message, path, **details):
    return dict(code=code, severity=severity, message=str(message), path=path, **details)


def findings(messages, status, workflow):
    result = []
    for message in messages:
        if isinstance(message, dict) and message.get('code') == 'missing_declaration':
            result.append(issue('missing_declaration', 'error', message['message'], '/prose',
                                locations=message['locations']))
            continue
        message = str(message)
        severity = ('advisory' if message.endswith('(advisory)') else
                    'warning' if is_soft_char_limit(message) else
                    'error' if status in ('fail', 'revise') or status.endswith('_error') else 'warning')
        path = '/judgment' if workflow == 'brief' else '/prose'
        code = status if status.endswith('_error') else 'postflight_validation'
        if status.endswith('_error'):
            path = '/'
        details = {}
        ref = re.search(r'(/(?:ctx|packet|compute|decision)/[^\s：|\]）)]+)(?:\|([^\s：\]）)]+))?', message)
        if ref:
            details = {'reference': ref[1]}
            if ref[2]:
                details['display'] = ref[2]
            code = 'fact_reference'
        if 'context_id 不匹配' in message or 'context_generation_id' in message:
            code, path = 'generation_mismatch', '/context_id'
        plan = re.search(r'plan decisions\[(\d+)\] ([a-z_]+)', message)
        watch_level = re.search(r'plan\.json watch_levels:\s*([A-Za-z0-9_]+)=', message)
        plan_dec_scale = re.search(r'plan\.json decision\[(\d+)\][^:：]*\b(rationale|condition\.description)\b', message)
        plan_schema = re.search(r'plan\.json (?:authored|v2):\s*decision\[(\d+)\]\s+([a-z_]+)', message)
        judgment = re.search(r'judgment ([a-z_]+)(?:\[(\d+)\])?(?:\.([a-z_]+))?', message)
        judgment_narr = re.search(r'judgment narrative ([a-z_]+)', message)
        if plan:
            from clawock.decision.brief_prose import PLAN_TEXT_PATHS

            field = next((suffix for suffix in PLAN_TEXT_PATHS if suffix[-1] == plan[2]),
                         ('debate', 'frames') if plan[2] == 'frames' else (plan[2],))
            path = '/'.join(('/plan/decisions', plan[1], *field))
        elif watch_level:
            path = f'/plan/watch_levels/{watch_level[1]}'
        elif plan_dec_scale:
            field_path = plan_dec_scale[2].replace('.', '/')
            path = f'/plan/decisions/{plan_dec_scale[1]}/{field_path}'
        elif plan_schema:
            path = f'/plan/decisions/{plan_schema[1]}/{plan_schema[2]}'
        elif judgment_narr:
            path = f'/judgment/narrative/{judgment_narr[1]}'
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


def _peer_scan_examples(ctx, limit=2):
    examples = []
    for ticker, row in (ctx.get('peer_scan') or {}).items():
        if not isinstance(row, dict) or not (row.get('top_3') or ()):
            continue
        escaped = str(ticker).replace('~', '~0').replace('/', '~1')
        first = row['top_3'][0]
        if isinstance(first, dict) and first.get('pct_1d') is not None:
            examples.append(f'[[/ctx/peer_scan/{escaped}/top_3/0/pct_1d]]')
            if len(examples) >= limit:
                break
    return examples


def _brief_drag_refs(ctx):
    from clawock.portfolio.breakeven_claims import DRAG_FIELD, DRAG_SUM_FIELD, drag_by_ticker, priced_drag_total

    rows = (ctx.get('breakeven_math') or {}).get('rows') or []
    priced = drag_by_ticker(rows)
    refs = {
        row['ticker']: f'[[/ctx/breakeven_math/rows/{index}/{DRAG_FIELD}]]'
        for index, row in enumerate(rows)
        if isinstance(row, dict) and row.get('ticker') in priced
    }
    if priced_drag_total(rows) is not None:
        refs['_sum'] = f'[[/ctx/breakeven_math/{DRAG_SUM_FIELD}]]'
    return refs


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
        **line_authoring(ctx),
        'assembled_soft_chars': soft,
        'fixed_card_chars': fixed,
        'rendered_prose_budget_chars': max(0, soft - fixed - 2),
        'no_reduce_advice': sorted(ticker for ticker, policy in
                                   (ctx.get('holding_policies') or {}).items()
                                   if isinstance(policy, dict) and policy.get('forbid_reduce_advice')),
        'inline_placeholder_rule': _INLINE_PLACEHOLDER_RULE,
    }
    if workflow == 'report':
        authoring['required_anomaly_attribution'] = [
            {
                'ticker': row['ticker'],
                'token': f'[[/ctx/anomalies/{index}/ticker]]',
                'dimensions': list(_ANOMALY_DIMENSIONS),
            }
            for index, row in enumerate(ctx.get('anomalies') or ())
            if isinstance(row, dict) and row.get('ticker')
        ]
        if peer_examples := _peer_scan_examples(ctx):
            authoring['required_peer_scan_examples'] = peer_examples
        section_acks = {}
        if 'quote_coverage' in ctx:
            section_acks['▎技术面'] = '[[/ctx/quote_coverage|ack]]'
        if 'plan_context' in ctx:
            section_acks['▎操作建议'] = '[[/ctx/plan_context|ack]]'
        if ctx.get('needs_risk_section') and 'risk_debts' in ctx:
            section_acks['▎风险提示'] = '[[/ctx/risk_debts|ack]]'
        if section_acks:
            authoring['required_section_acks'] = section_acks
    else:
        authoring['judgment_soft_chars'] = JUDGMENT_SOFT_LIMIT
        authoring['next_trigger_refs'] = prose_claims.trigger_references(ctx)
        authoring['next_trigger_format'] = (
            '下一触发：[[/ctx/trigger_prices/代码/行号|above|below]]；…'
            '（每项仅写纯令牌，令牌外不加代码、中文动词或括号）'
        )
        if workflow == 'intraday':
            from clawock.harness.intraday_postflight import required_signal_tickers
            required = required_signal_tickers(ctx)
            if required:
                authoring['required_signal_tickers'] = list(dict.fromkeys(required))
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
            brief_authoring = {
                'fact_rule': prose_claims.FIELD_RULE,
                'inline_placeholder_rule': _INLINE_PLACEHOLDER_RULE,
                'watch_level_rule': 'watch_levels 仅放价格位（不放股数/金额，避免触发 10x 量级闸），正文与计划字段禁写带下划线内部标识',
            }
            brief_authoring['execution_refs'] = {
                name: item['token'] for name, item in prose_claims.report_facts(ctx).items()
                if name.startswith(('decision_metrics.', 'reflections.'))
            }
            if drag_refs := _brief_drag_refs(ctx):
                brief_authoring['drag_refs'] = drag_refs
            response['context']['authoring'] = brief_authoring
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


def _append_to_section(prose, section, addition):
    if not isinstance(section, str) or not section.strip():
        raise ValueError('section patch requires a non-empty section marker')
    if not isinstance(addition, str) or not addition.strip():
        raise ValueError('section patch requires non-empty append text')
    start = section_marker_end(prose, section)
    if start < 0:
        raise ValueError(f'section not found: {section}')
    tail = prose[start:]
    match = re.search(r'\n[ \t\u3000]*(?:#{1,6}\s+|\*\*)?▎', tail)
    insert_at = start + match.start() if match else len(prose)
    head = prose[:insert_at].rstrip('\n')
    rest = prose[insert_at:].lstrip('\n')
    added = addition.strip()
    if rest:
        return f'{head}\n\n{added}\n\n{rest}'
    return f'{head}\n\n{added}\n'


def _replace_next_trigger(prose, line):
    if not isinstance(line, str) or not re.match(r'^\s*下一触发[：:]\s*\S', line):
        raise ValueError('next_trigger patch must start with 下一触发：')
    from clawock.harness.intraday_postflight import split_next_trigger

    _, rest = split_next_trigger(prose)
    cleaned = line.strip()
    if cleaned.startswith('下一触发:'):
        cleaned = '下一触发：' + cleaned[len('下一触发:'):].lstrip()
    body = rest.rstrip('\n')
    return f'{body}\n\n{cleaned}\n' if body else f'{cleaned}\n'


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
            if not isinstance(changes, list) or not changes:
                raise ValueError('prose patch must be a nonempty list')
            prose = target.read_text(encoding='utf-8')
            for change in changes:
                if not isinstance(change, dict):
                    raise ValueError('each prose patch entry must be a JSON object')
                if 'section' in change and 'append' in change:
                    prose = _append_to_section(prose, change['section'], change['append'])
                elif 'next_trigger' in change:
                    prose = _replace_next_trigger(prose, change['next_trigger'])
                elif 'old' in change and 'new' in change:
                    old, new = change['old'], change['new']
                    if not isinstance(old, str) or not old or not isinstance(new, str):
                        raise ValueError('each prose replacement must match one unique excerpt')
                    start, end = _prose_excerpt_span(prose, old)
                    prose = prose[:start] + new + prose[end:]
                else:
                    raise ValueError('prose patch entry requires old/new, section/append, or next_trigger')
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
            leaf = _pointer_field(node, parts[-1])
            if isinstance(value, dict) and value == {'$delete': True}:
                if not isinstance(node, dict) or leaf not in node:
                    raise ValueError(f'cannot delete missing key: {pointer}')
                del node[leaf]
            elif (isinstance(value, dict) and set(value) == {'old', 'new'}
                  and isinstance(value.get('old'), str) and isinstance(value.get('new'), str)
                  and isinstance(node[leaf], str)):
                start, end = _prose_excerpt_span(node[leaf], value['old'])
                node[leaf] = node[leaf][:start] + value['new'] + node[leaf][end:]
            else:
                node[leaf] = value
        updated[target] = draft
    # All path and excerpt checks complete before the first write.
    for target, document in updated.items():
        if isinstance(document, str):
            safe_write_text(target, document)
        else:
            safe_write_json(target, document, strict=True)


def _sentence_at(text, index):
    if index < 0 or index >= len(text):
        return None
    start = index
    while start > 0 and text[start - 1] not in '。；\n':
        start -= 1
    end = index
    while end < len(text) and text[end] not in '。；\n':
        end += 1
    while end < len(text) and text[end] in '。；':
        end += 1
    return text[start:end].strip() or None


def _token_excerpt(prose, reference):
    """The authored sentence holding a failed reference token, verbatim."""
    marker = f'[[{reference}'
    index = prose.find(marker)
    if index < 0:
        return None
    return _sentence_at(prose, index)


def _named_tickers(message):
    return re.findall(r'[A-Za-z0-9]{2,8}', message.split('：')[-1])


def _find_section_sentence(prose, section, predicate=None):
    body = section_body(prose, section)
    if not body:
        return None
    sentences = [s.strip() for s in re.split(r'(?<=[。；\n])', body) if s.strip()]
    if predicate is not None:
        for sentence in sentences:
            if predicate(sentence):
                return sentence
    return sentences[-1] if sentences else None


def _duplicated_ticker_patches(prose, ticker):
    """Find every sentence where `<ticker>[[/ctx/.../ticker]]` concatenates into `<ticker><ticker>`."""
    pat = re.compile(rf'(?<![A-Za-z0-9]){re.escape(ticker)}(\[\[/ctx/[^\]\r\n]*/ticker\]\])')
    patches = []
    seen = set()
    for match in pat.finditer(prose):
        excerpt = _sentence_at(prose, match.start()) or match.group(0)
        if excerpt in seen:
            continue
        seen.add(excerpt)
        fixed = pat.sub(r'\1', excerpt)
        if fixed != excerpt:
            patches.append({'old': excerpt, 'new': fixed})
    return patches


def _extract_leaked_identifiers(message):
    match = re.search(r'字段名/内部标识（([^）]+)）', message)
    if not match:
        return []
    return [tok.strip() for tok in match.group(1).split(',') if tok.strip()]


def _enrich_prose_issues(issues, prose, ctx):
    """Attach machine-quoted excerpts, structured fields and patch templates to revise issues.

    The model can only repair mechanically when each blocking issue names the
    exact place: the authored sentence for a bad reference, the exact cite
    token for a missing per-ticker citation, the duplicated ticker prefix or
    missing anomaly dimensions, and a ready-to-fill patch template. Without
    those the agent reverse-engineers the validator and burns the whole job
    budget (#3842 follow-up: 2026-12-01 港股午盘 29 turns; 2026-12-07 港股午盘
    00100 duplicated-ticker loop).
    """
    enriched = []
    for row in issues:
        row = dict(row)
        message = row.get('message', '')
        reference = row.get('reference')

        if row.get('code') == 'missing_declaration':
            tickers = {loc['ticker'] for loc in row['locations']}
            row['line_choices'] = [key for key, item in line_catalog(ctx).items() if item['value'] in tickers]
            row['fix'] = prose_claims.LINE_RULE
            enriched.append(row)
            continue
        if row.get('path') == '/prose/next_trigger':
            from clawock.harness.intraday_postflight import split_next_trigger

            trigger_line, _ = split_next_trigger(prose)
            if trigger_line:
                row['excerpt'] = trigger_line
                bare = prose_claims.TOKEN.findall(trigger_line)
                valid_bare = [t for t in bare if t.startswith('/ctx/trigger_prices/')]
                if valid_bare:
                    suggested_line = '下一触发：' + '；'.join(f'[[{t}]]' for t in valid_bare)
                    row['suggestion'] = f'整行改为纯令牌：{suggested_line}'
                    row['patch_template'] = {'prose': [{'next_trigger': suggested_line}]}
                else:
                    row['patch_template'] = {'prose': [{'next_trigger': '下一触发：[[/ctx/trigger_prices/<代码>/<行号>|above]]'}]}
            row['fix'] = (
                '把下一触发整行改成纯令牌格式（每项仅写 [[/ctx/trigger_prices/代码/行号|above|below]]，'
                '多项用「；」分隔，令牌外不加代码、中文动词或括号）'
            )
            enriched.append(row)
            continue

        if reference:
            excerpt = _token_excerpt(prose, reference)
            if excerpt:
                row['excerpt'] = excerpt
            if prose_claims.LINE_REQUIRED in message:
                row['fix'] = '保留本代整行令牌，删除前后的代码、标签、加粗、项目符号及其他文字，独占一行'
            elif '引用本身会展开为' in message:
                dup = re.search(r'重复代码「([^」]+)」.*?(?:\[\[([^\]]+)\]\])', message)
                row['fix'] = '删除紧邻令牌前的重复代码，直接保留纯令牌 [[...]]（令牌本身会展开为该代码）'
                if dup:
                    patches = _duplicated_ticker_patches(prose, dup.group(1))
                    if patches:
                        row['excerpt'] = patches[0]['old']
                        row['patch_template'] = {'prose': patches}
            elif '请直接使用引用内的数值单位' in message or '请直接使用引用内的数值符号' in message:
                row['fix'] = (
                    '引用本身已包含符号或单位，保留该令牌并删除紧邻前后的重复正负号（+/-）或单位（%/倍/股/个百分点）'
                )
            elif '未知显示方式' in message:
                suggested = re.search(r'(\[\[/[^\]]+\]\])', message)
                if suggested:
                    row['suggestion'] = f'替换为合法引用：{suggested.group(1)}'
                    row['fix'] = f'将错误引用直接替换为 {suggested.group(1)}（数值字段用斜杠而非竖线）'
                    if excerpt and row.get('display'):
                        bad_tok = f'[[{reference}|{row["display"]}]]'
                        if bad_tok in excerpt:
                            row['patch_template'] = {'prose': [{'old': excerpt, 'new': excerpt.replace(bad_tok, suggested.group(1))}]}
                else:
                    row['fix'] = ('改写这段原文：把无法核对的值改成「未取到」并去掉引用，'
                                  '或换成本代存在的字段引用')
            elif '状态字段请用' in message:
                suggested = re.search(r'(\[\[/[^\]]+\]\])', message)
                tok = suggested.group(1) if suggested else f'[[{reference}|status]]'
                row['suggestion'] = f'改用状态引用：{tok}'
                row['fix'] = f'改写这段原文：将状态字段改为 {tok}（或把无法核对的值改成「未取到」并去掉引用）'
                if excerpt and f'[[{reference}]]' in excerpt:
                    row['patch_template'] = {'prose': [{'old': excerpt, 'new': excerpt.replace(f'[[{reference}]]', tok)}]}
            elif excerpt:
                row['fix'] = ('改写这段原文：把无法核对的值改成「未取到」并去掉引用，'
                              '或换成本代存在的字段引用')

        if '逐票资讯漏引' in message:
            from clawock.harness.report import live_news_references

            if isinstance((ctx.get('live_information') or {}).get('summary'), dict):
                missing_tickers = _named_tickers(message)
                ref_map = live_news_references(ctx)
                token_map = {}
                for ticker in missing_tickers:
                    paths = ref_map.get(ticker) or []
                    if paths:
                        token_map[ticker] = f'[[{paths[0]}|cite]]'
                if token_map:
                    tokens = list(token_map.values())
                    row['missing_tokens'] = token_map
                    row['suggestion'] = f'情绪面该票的资讯句后粘贴引用：{"、".join(tokens)}'
                    anchor = _find_section_sentence(
                        prose, '▎情绪面',
                        lambda s: any(mentions_ticker(s, t) for t in token_map),
                    )
                    if anchor:
                        row['excerpt'] = anchor
                    row['fix'] = '在 ▎情绪面 为缺引标的补上对应资讯引用令牌（可用 section/append 补写一句或在原句后粘贴）'
                    row['patch_template'] = {
                        'prose': [{
                            'section': '▎情绪面',
                            'append': '；'.join(f'{t} 盘中资讯：{tok}' for t, tok in token_map.items()) + '。',
                        }]
                    }
        elif '异动归因漏写' in message:
            missing_tickers = _named_tickers(message)
            anomalies = ctx.get('anomalies') or ()
            ticker_tokens = {
                entry['ticker']: f'[[/ctx/anomalies/{index}/ticker]]'
                for index, entry in enumerate(anomalies)
                if isinstance(entry, dict) and entry.get('ticker')
            }
            ordered_tokens = [ticker_tokens[t] for t in missing_tickers if t in ticker_tokens] or list(ticker_tokens.values())
            if ordered_tokens:
                row['missing_tokens'] = {t: ticker_tokens[t] for t in missing_tickers if t in ticker_tokens}
                row['suggestion'] = f'异动句用本代引用：{"、".join(ordered_tokens)}'
            row['missing_tickers'] = missing_tickers
            row['required_dimensions'] = list(_ANOMALY_DIMENSIONS)

            dup_patches = []
            dup_ticker = None
            for ticker in missing_tickers:
                patches = _duplicated_ticker_patches(prose, ticker)
                if patches:
                    dup_ticker = dup_ticker or ticker
                    dup_patches.extend(patches)
            if dup_patches:
                row['excerpt'] = dup_patches[0]['old']
                row['missing_dimension'] = '异动标的纯令牌占位（代码前置重复导致展开拼接）'
                row['fix'] = (
                    f'原文把「{dup_ticker}」与「[[/ctx/anomalies/.../ticker]]」紧邻拼接导致展开畸形（{dup_ticker}{dup_ticker}），'
                    f'校验器无法识别该代码。请删除紧邻前置的「{dup_ticker}」直接用纯令牌占位，'
                    '并确认同段已覆盖消息面、情绪/同业面与基本面归因。'
                )
                row['patch_template'] = {'prose': dup_patches}
            else:
                anchor = _find_section_sentence(
                    prose, '▎情绪面',
                    lambda s: any(mentions_ticker(s, t) for t in missing_tickers),
                )
                if anchor:
                    row['excerpt'] = anchor
                row['missing_dimension'] = '情绪面异动归因（需以纯令牌点名异动标的并覆盖消息面/情绪同业面/基本面）'
                row['fix'] = (
                    '在 ▎情绪面 用纯令牌 [[/ctx/anomalies/i/ticker]]（勿在令牌前重复手写代码）补齐异动归因，'
                    '逐一交代消息面/一手公告、情绪与同业面、基本面/论点（无则明说未见新基本面变化）。'
                )
                sample_tok = ordered_tokens[0] if ordered_tokens else '[[/ctx/anomalies/0/ticker]]'
                row['patch_template'] = {
                    'prose': [{
                        'section': '▎情绪面',
                        'append': (
                            f'{sample_tok} 异动归因：消息面<公告或盘中快讯及引用>；'
                            '情绪与同业面<板块及排名对比>；基本面<论点变化或未见新基本面消息>。'
                        ),
                    }]
                }
        elif '正文覆盖不足' in message:
            sec_match = re.search(r'(▎[^\s：]+)', message)
            section = sec_match.group(1) if sec_match else '▎情绪面'
            row['section'] = section
            if 'peer_scan' in message:
                examples = _peer_scan_examples(ctx)
                tok = examples[0] if examples else '[[/ctx/peer_scan/<代码>/top_3/0/pct_1d]]'
                row['suggestion'] = f'在 ▎情绪面 加入同代板块前三引用：{tok}'
                row['fix'] = f'在 ▎情绪面 补写一句板块全景同业对比，包含 {tok}（数值字段用斜杠）'
                row['patch_template'] = {'prose': [{'section': '▎情绪面', 'append': f'板块同业对比：领涨同业 {tok}。'}]}
            elif 'plan_context' in message:
                row['suggestion'] = '在 ▎操作建议 加入本代计划确认：[[/ctx/plan_context|ack]]'
                row['fix'] = '在 ▎操作建议 补上计划对账句并附 [[/ctx/plan_context|ack]]'
                row['patch_template'] = {'prose': [{'section': '▎操作建议', 'append': '对照本代未成交计划[[/ctx/plan_context|ack]]，维持既定条件。'}]}
            elif 'risk_debts' in message:
                row['suggestion'] = '在 ▎风险提示 加入本代风险确认：[[/ctx/risk_debts|ack]]'
                row['fix'] = '在 ▎风险提示 补上未结风险状态并附 [[/ctx/risk_debts|ack]]'
                row['patch_template'] = {'prose': [{'section': '▎风险提示', 'append': '未结风控纪律按本代风险账本继续跟进[[/ctx/risk_debts|ack]]。'}]}
            elif 'quote_coverage' in message:
                row['suggestion'] = '在 ▎技术面 加入行情覆盖确认：[[/ctx/quote_coverage|ack]]'
                row['fix'] = '在 ▎技术面 补上本档行情刷新确认并附 [[/ctx/quote_coverage|ack]]'
                row['patch_template'] = {'prose': [{'section': '▎技术面', 'append': '本档持仓行情覆盖已核对[[/ctx/quote_coverage|ack]]。'}]}
        elif '字段名/内部标识' in message:
            leaked = _extract_leaked_identifiers(message)
            if leaked:
                row['leaked_identifiers'] = leaked
                # Search prose outside [[...]] tokens so we locate the actual visible leak.
                for ident in leaked:
                    for m in re.finditer(rf'(?<![A-Za-z0-9_/]){re.escape(ident)}(?![A-Za-z0-9_/])', prose):
                        before_tok = prose.rfind('[[', 0, m.start())
                        close_tok = prose.rfind(']]', 0, m.start())
                        if before_tok > close_tok:
                            continue
                        excerpt = _sentence_at(prose, m.start())
                        if excerpt:
                            row['excerpt'] = excerpt
                            break
                    if row.get('excerpt'):
                        break
                row['fix'] = (
                    f'删除可见正文中的程序字段名/枚举（{", ".join(leaked)}），改写成中文交易语言'
                    '（路径只允许出现在 [[/ctx/...]] 内部）'
                )
        elif '与计划/账本不一致' in message or '策略冲突' in message:
            orig = re.search(r'（原句：([^）]+)）', message)
            excerpt = None
            if orig:
                idx = prose.find(orig.group(1)[:24])
                if idx >= 0:
                    excerpt = _sentence_at(prose, idx)
            if not excerpt:
                tickers = re.findall(r'\b(?:[0-9]{5}|[A-Z]{2,5})\b', message)
                for sent in re.split(r'(?<=[。；\n])', prose):
                    s = sent.strip()
                    if any(mentions_ticker(s, t) for t in tickers):
                        excerpt = s
                        break
            if excerpt:
                row['excerpt'] = excerpt
            row['fix'] = prose_claims.LINE_RULE
            row['line_choices'] = [key for key, item in line_catalog(ctx).items()
                                   if mentions_ticker(message, item['value'])]
        elif '报告长度' in message and '上限' in message and '软上限' not in message:
            m = re.search(r'报告长度\s*(\d+)\s*字\s*>\s*(\d+)\s*上限', message)
            if m:
                excess = int(m.group(1)) - int(m.group(2))
                row['excess_chars'] = excess
                row['fix'] = f'全文超出硬上限 {excess} 字，请至少精简 {excess + 200} 字（优先删重复背景与次要旧闻，保留必需引用与判断）'
        enriched.append(row)
    return enriched


def _resolve_json_pointer(doc, pointer):
    if not isinstance(doc, (dict, list)) or not pointer.startswith('/'):
        return None
    node = doc
    for part in pointer[1:].split('/'):
        key = part.replace('~1', '/').replace('~0', '~')
        if isinstance(node, dict) and key in node:
            node = node[key]
        elif isinstance(node, list) and key.isdecimal() and int(key) < len(node):
            node = node[int(key)]
        else:
            return None
    return node


def _find_identifier_pointer(doc, prefix, ident):
    """Locate the first JSON pointer under `doc` whose visible string leaks `ident`."""
    pat = re.compile(rf'(?<![A-Za-z0-9_/]){re.escape(ident)}(?![A-Za-z0-9_/])')
    stack = [(prefix, doc)]
    while stack:
        ptr, node = stack.pop(0)
        if isinstance(node, str):
            for m in pat.finditer(node):
                before_tok = node.rfind('[[', 0, m.start())
                close_tok = node.rfind(']]', 0, m.start())
                if before_tok <= close_tok:
                    return ptr, _sentence_at(node, m.start()) or node[:240]
        elif isinstance(node, dict):
            for k, v in node.items():
                escaped = str(k).replace('~', '~0').replace('/', '~1')
                stack.append((f'{ptr}/{escaped}', v))
        elif isinstance(node, list):
            for i, v in enumerate(node):
                stack.append((f'{ptr}/{i}', v))
    return None, None


def _enrich_brief_issues(issues, drafts, ctx):
    """Attach exact JSON pointers, excerpts and patch templates to brief revise issues."""
    loaded = {}
    for kind in ('plan', 'judgment', 'insights'):
        path = drafts.get(kind)
        if path and path.is_file():
            try:
                loaded[kind] = json.loads(path.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                pass
    drag_refs = _brief_drag_refs(ctx) if isinstance(ctx, dict) else {}
    enriched = []
    for row in issues:
        row = dict(row)
        message = row.get('message', '')
        path = row.get('path', '')

        if '字段名/内部标识' in message:
            leaked = _extract_leaked_identifiers(message)
            if leaked:
                row['leaked_identifiers'] = leaked
                scan_kinds = ('judgment',) if '判断正文' in message else ('judgment', 'plan')
                for kind in scan_kinds:
                    if kind not in loaded:
                        continue
                    for ident in leaked:
                        if kind == 'plan':
                            from clawock.decision.brief_prose import PLAN_TEXT_PATHS

                            for idx, dec in enumerate(loaded['plan'].get('decisions') or ()):
                                if not isinstance(dec, dict):
                                    continue
                                for suffix in PLAN_TEXT_PATHS:
                                    rel = '/' + '/'.join(('decisions', str(idx), *suffix))
                                    val = _resolve_json_pointer(loaded['plan'], rel)
                                    if isinstance(val, str):
                                        ptr, excerpt = _find_identifier_pointer(val, f'/plan{rel}', ident)
                                        if ptr:
                                            row['path'] = ptr
                                            path = ptr
                                            row['excerpt'] = excerpt
                                            break
                                if row.get('excerpt'):
                                    break
                        else:
                            ptr, excerpt = _find_identifier_pointer(loaded[kind], f'/{kind}', ident)
                            if ptr:
                                row['path'] = ptr
                                path = ptr
                                row['excerpt'] = excerpt
                        if row.get('excerpt'):
                            break
                    if row.get('excerpt'):
                        break
                row['fix'] = f'将字段中的内部标识（{", ".join(leaked)}）改写为中文交易语言（路径只保留在 [[/ctx/...]] 内）'

        doc_kind = 'plan' if path.startswith('/plan/') else ('judgment' if path.startswith('/judgment/') else None)
        rel_ptr = path[len(f'/{doc_kind}'):] if doc_kind else None
        current = _resolve_json_pointer(loaded.get(doc_kind), rel_ptr) if (doc_kind and rel_ptr) else None

        if '[WATCH_LEVEL_SCALE]' in message and doc_kind == 'plan' and rel_ptr:
            if current is not None:
                row['current_value'] = current
            row['fix'] = (
                'watch_levels 仅允许价格位；若该键为股数/金额等非价格指标，请直接删除该键（{"$delete": true}）；'
                '若为价格写错标的，请改为本票现价 10x 量级内的有效价位'
            )
            row['patch_template'] = {'plan': {rel_ptr: {'$delete': True}}}
        elif '横盘衰减与测算不符' in message:
            if isinstance(current, str):
                idx = next((i for w in ('衰减', '耗损', '损耗', 'decay', 'drag') if (i := current.casefold().find(w)) >= 0), 0)
                row['excerpt'] = _sentence_at(current, idx) or current[:240]
            ticker_m = re.search(r'横盘衰减与测算不符：\s*([A-Za-z0-9]{2,8})', message)
            ticker = ticker_m.group(1) if ticker_m else None
            if '算不出来' in message:
                row['fix'] = f'该标的（{ticker or "未测算标的"}）本代无月衰减测算，请删除月衰减数字，改为定性表述或注明未测算'
            elif ticker and ticker in drag_refs:
                tok = drag_refs[ticker]
                row['suggestion'] = f'单独成句引用同票测算：{ticker} 的横盘衰减为每月 {tok}。'
                row['fix'] = f'使用同票测算令牌 {tok} 并单独成句（以「{ticker} 的横盘衰减为每月」开头）'
            elif '合计' in message and '_sum' in drag_refs:
                tok = drag_refs['_sum']
                row['suggestion'] = f'使用合计测算令牌：{tok}'
                row['fix'] = f'改为引用同代月衰减合计令牌 {tok}'
            if doc_kind and rel_ptr and row.get('excerpt'):
                row['patch_template'] = {doc_kind: {rel_ptr: {'old': row['excerpt'], 'new': '<改写后的句子>'}}}
        elif row.get('reference') and isinstance(current, str):
            excerpt = _token_excerpt(current, row['reference'])
            if excerpt:
                row['excerpt'] = excerpt
            row['fix'] = (
                '改写该字段中的错误引用：把无法核对的值改成「未取到」并去掉引用，'
                '或换成本代存在的字段引用'
            )
            if doc_kind and rel_ptr and excerpt:
                row['patch_template'] = {doc_kind: {rel_ptr: {'old': excerpt, 'new': '<改写后的句子>'}}}
        elif current is not None and isinstance(current, str) and not row.get('excerpt'):
            row['excerpt'] = current[:300]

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


def _phase_timings(receipt):
    """Avoid counting intraday's inclusive delivery clock as channel time."""
    timings = receipt.get('timings_s') or {}
    stages = receipt.get('timings_seconds') or {}
    result = {
        k: timings[k]
        for k in ('publication_s', 'delivery_s', 'decisions_s', 'risk_stances_s',
                  'strategy_lab_s', 'dashboard_s')
        if k in timings
    }
    publication = [stages[k] for k in ('dashboard_build', 'runtime_commit', 'runtime_push')
                   if k in stages]
    if publication:
        result['publication_s'] = round(sum(publication), 3)
    if 'channel_send' in stages:
        result['delivery_s'] = stages['channel_send']
    return result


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
        if getattr(args, 'data_only', False) or prose_claims.archive_only(ctx):
            flags += ['--data-only', '--context-id', args.context_id]
        drafts = _brief_drafts(root, response['date'], ctx)
    else:
        flags += ['--context-id', args.context_id]
        if getattr(args, 'data_only', False):
            flags.append('--data-only')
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
        if prose_claims.archive_only(ctx if args.workflow == 'brief' else packet_ctx):
            raise ValueError('archived packets are read-only')
        _apply_patch(args.patch_file, drafts)
    if args.workflow == 'report' and getattr(args, 'authoring_mode', 'strict') == 'narrative':
        flags += ['--authoring-mode', 'narrative']
    if getattr(args, 'research_file', None):
        flags += ['--research-file', str(args.research_file)]
    code, receipt = _run(args, 'postflight', flags, root)
    if timings := _phase_timings(receipt):
        response['timings_s'] = timings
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
            response['issues'] = _enrich_brief_issues(response['issues'], drafts, ctx)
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
        if getattr(args, 'research_file', None):
            from clawock import research_records

            ctx = research_records.merge(
                ctx, research_records.load(args.research_file))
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

                options = {'narrative': True} if getattr(args, 'authoring_mode', 'strict') == 'narrative' else {}
                _, issues = prepare_report(ctx, prose, root, **options)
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
        if getattr(args, 'data_only', False) and (
                args.stage != 'submit' or args.patch_file):
            raise ValueError('--data-only requires submit without patches')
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
