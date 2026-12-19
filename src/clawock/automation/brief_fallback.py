#!/usr/bin/env python3
"""
KCNyu off-host brief fallback, called by the repository workflow.

Single-turn vendor call (MiniMax M3, no second provider) to generate today's brief
if openclaw cron failed to produce one by the 08:25 HKT check. Reads the preflight
context and decision packet of today's generation and writes what the host brief
writes: plan.json and the judgment overlay. The report and the card are rendered
from those by the harness (`clawock brief postflight`), as on the host.

Env: MINIMAX_API_KEY required
"""
import hashlib
import json
import os
import re
import sys
import time
from copy import deepcopy

from clawock import prose_claims, sessions
from clawock.brief_usage import record
from clawock.decision import brief_prose
from clawock.prose_validation import storytelling_prompt
from clawock.automation.llm import chat
from clawock.automation.llm import DEADLINE_ENV
from clawock.decision import ledger as decision_v2
from clawock.decision import packet as decision_packet
from clawock.safe_io import safe_write_json, safe_write_text
from clawock.workspace import workspace_root

# Output budget for the single-turn brief. Thinking is enabled, and _call_provider
# takes its reasoning budget out of this same allowance, so the usable prose budget is
# BRIEF_MAX_TOKENS minus up to 16000. Sized when the reply was a ~33KB markdown brief
# (~20K tokens) plus a plan block; the plan + judgment JSON it is now is no larger, so
# this still leaves roughly 4x headroom and stays well under MiniMax M3's 131072 cap.
# See the call site for why 32000 failed.
BRIEF_MAX_TOKENS = 96000
BRIEF_LLM_TIMEOUT_SECONDS = 900
BRIEF_LLM_THINKING_EFFORT = "medium"

#: What the single turn is told on top of the skill. The skill is an interactive
#: manual: it has the model query tools, write files and run postflight. Handing
#: it over with "output markdown + a plan block" — the contract until #2817 —
#: asked for artifacts the skill forbids and omitted the judgment postflight
#: requires, so a perfect reply still failed the next step. Every place the two
#: differ is resolved here, once, in the direction of the skill's own artifacts.
SINGLE_TURN_ADAPTER = """你在离机兜底环境里单轮生成今天的盘前深度简报：没有任何工具，不能查询、不能写文件、不能跑命令。
分析方法、plan 的 schema（Step 4 的 B）和 judgment 的字段规则（Step 4 的 C）以下面的 SKILL.md 为准；SKILL.md 里凡是要求调用工具、查询 packet、读写文件或跑 preflight/postflight 的地方，在这里一律按下面四条执行：
1. 输入已经全部内联：本次 generation 的 decision packet（SKILL 所说的 summary 与逐票查询的全部内容）和完整 preflight context。数字只取自这两份，取不到就写进 data_holes，不要编。
2. 只输出一个 JSON 对象：{"plan": {...}, "judgment": {...}}。不要输出 markdown 报告、微信卡、insights 或任何客套话——报告与微信卡由 harness 从 plan 和 judgment 渲染。
3. judgment 以下面的「judgment 模板」为骨架原样填空：不增删键，不改 ticker 列表、schema_version 与 context_generation_id；文字字段是纯文本，不含 |、#、**、```、▎，行首不带列表符或引用符。
4. plan 的动作边界与两类买腿按 SKILL.md 的风控「换仓的买腿怎么写」及 Step 4 B 的 add 规则执行；所需的 `constraints`、`technical` 已在内联 packet 中。每条动作必须在该票的 `open_actions` 里；偏离登记策略（`allowed_actions`、setup、事件升级）是允许的，会被记成异议。持仓外的标的只有内联 packet 的 `swap_targets` 与 `proposal_universe` 里的可以进 decisions，stock_discovery、watch_list 里不在这两处的不进。"""


def _json_objects(text):
    """Every top-level JSON object in `text`, in order.

    `raw_decode` at each '{' is string-aware (braces inside JSON strings are the
    decoder's problem) and immune to an unmatched '{' in surrounding prose — a
    hand-rolled depth counter is not (2026-07 review).
    """
    decoder = json.JSONDecoder()
    found, idx = [], 0
    while True:
        start = text.find('{', idx)
        if start == -1:
            return found
        try:
            value, end = decoder.raw_decode(text, start)
        except json.JSONDecodeError:
            idx = start + 1
            continue
        if isinstance(value, dict):
            found.append(value)
        idx = end


def split_plan_and_judgment(out):
    """(plan, judgment) from the model's reply.

    Asked for as one object `{"plan", "judgment"}`. The first real reply under
    that contract (rehearsal 2026-10-09) was 31K tokens and was not that shape,
    so the two halves are also accepted as separate objects, wrapped or bare:
    the last object carrying each wins, as the last plan block always has. A
    fence, a preamble or an unbalanced brace in surrounding prose does not lose
    a good reply. Raises ValueError, naming the shapes it did find, before a
    file is written; a wrong grab is still rejected downstream by the plan
    schema and the judgment overlay check.
    """
    plan = judgment = None
    objects = _json_objects(out)
    for value in objects:
        if isinstance(value.get('plan'), dict):
            plan = value['plan']
        elif isinstance(value.get('decisions'), list):
            plan = value
        if isinstance(value.get('judgment'), dict):
            judgment = value['judgment']
        elif isinstance(value.get('ticker_judgments'), list):
            judgment = value
    if plan is None or judgment is None:
        shapes = [sorted(value)[:6] for value in objects[-4:]]
        raise ValueError(
            'model reply must carry a "plan" object and a "judgment" object; '
            f'found {len(objects)} JSON object(s), the last with keys {shapes}')
    return plan, judgment


# Send the WHOLE preflight context. This was context[:30000] until 2026-07-16 — a cap
# sized for an older, smaller context that had since grown to 194KB, so the brief got
# 15% of its data and was cut off mid-`us_stocks`. It then wrote a brief that named the
# missing fields itself and still issued "must act today" calls on 4 positions while
# guessing "HK leg 数据缺失（预判空仓或未刷）" — i.e. blind to the entire HK book.
# Nobody caught it because this path had never once run to completion (see
# dispatch_brief_fallback in _watchdog_common for the two defects that masked it).
# MiniMax M3 takes 1M context and accepted the full body at 23.9K input tokens, so the
# cap only needs to be a sanity bound, not a budget.
CONTEXT_CAP = 400_000
REQUIRED_SECTIONS = ('portfolio', 'hk_stocks', 'us_stocks')
PROTECTED_FIELDS = ('date', 'generation_id')
# Least decision-critical first.  These sections may contain long prose copied
# from feeds; deterministic portfolio state is never placed in this list.
TRIMMABLE_SECTIONS = (
    'news', 'em_news', 'sentiment', 'influencer', 'retrospective',
    'reflections', 'peer_scan', 'us_fundamentals', 'macro', 'catalysts',
)


def _compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def _required_section(context, name):
    if name == 'portfolio':
        return context.get('portfolio')
    direct = context.get(name)
    if direct is not None:
        return direct
    portfolio = context.get('portfolio')
    if not isinstance(portfolio, dict):
        return None
    return ((portfolio.get('portfolios') or {}).get(name))


def prepare_context(raw_context, cap=CONTEXT_CAP):
    """Parse and structurally trim context; never cut a serialized JSON string.

    Returns a dict with the compact JSON, parsed payload, manifest and completeness
    decision.  Logical HK/US sections live inside ``portfolio.portfolios`` in the
    current preflight schema, but are reported separately in the manifest because
    they are independently required for safe cross-market advice.
    """
    try:
        original = json.loads(raw_context) if isinstance(raw_context, str) else deepcopy(raw_context)
    except Exception as e:
        manifest = {
            name: {'status': 'missing', 'required': True}
            for name in REQUIRED_SECTIONS
        }
        return {
            'payload': {},
            'serialized': '{}',
            'manifest': manifest,
            'complete': False,
            'errors': [f'context JSON 无法解析: {e}'],
        }
    if not isinstance(original, dict):
        return {
            'payload': {},
            'serialized': '{}',
            'manifest': {
                name: {'status': 'missing', 'required': True}
                for name in REQUIRED_SECTIONS
            },
            'complete': False,
            'errors': ['context 顶层不是 object'],
        }

    payload = deepcopy(original)
    manifest = {}
    errors = []
    for name in REQUIRED_SECTIONS:
        value = _required_section(original, name)
        present = isinstance(value, dict)
        manifest[name] = {
            'status': 'included' if present else 'missing',
            'required': True,
            'bytes': len(_compact(value)) if present else 0,
        }
        if not present:
            errors.append(f'必需 section 缺失: {name}')

    for name in payload:
        if name not in manifest:
            manifest[name] = {
                'status': 'included',
                'required': False,
                'bytes': len(_compact(payload[name])),
            }

    def serialize_with_manifest():
        candidate = dict(payload)
        candidate['_section_manifest'] = manifest
        return candidate, _compact(candidate)

    candidate, serialized = serialize_with_manifest()
    if len(serialized) > cap:
        # Compute serialized size without repeated full deepcopy + serialization
        # on every trimmed section; only serialize once the tracked byte delta
        # brings the payload under `cap` (or the candidate list is exhausted).
        # Manifest growth per trimmed section is small, so re-check serialized
        # length whenever the estimate drops to/below cap.
        section_bytes = {name: manifest[name]['bytes'] for name in payload}
        estimated = len(serialized)
        for name in TRIMMABLE_SECTIONS:
            if name not in payload:
                continue
            before = section_bytes[name]
            placeholder = {
                '_trimmed': True,
                'reason': 'context_cap',
                'original_bytes': before,
            }
            after = len(_compact(placeholder))
            payload[name] = placeholder
            manifest[name].update({
                'status': 'trimmed',
                'bytes_before': before,
                'bytes': after,
            })
            estimated -= (before - after)
            if estimated <= cap:
                candidate, serialized = serialize_with_manifest()
                estimated = len(serialized)
                if estimated <= cap:
                    break
        else:
            candidate, serialized = serialize_with_manifest()

    # If optional structured sections still make the payload too large, omit the
    # largest non-required sections as whole JSON values.  Required state remains
    # byte-for-byte equal to the parsed input.
    if len(serialized) > cap:
        optional = [
            (manifest[name]['bytes'], name)
            for name in payload
            if name not in REQUIRED_SECTIONS and name not in PROTECTED_FIELDS
        ]
        estimated = len(serialized)
        for before, name in sorted(optional, reverse=True):
            payload.pop(name, None)
            manifest[name].update({'status': 'omitted', 'bytes_before': before, 'bytes': 0})
            estimated -= before
            if estimated <= cap:
                candidate, serialized = serialize_with_manifest()
                estimated = len(serialized)
                if estimated <= cap:
                    break
        else:
            candidate, serialized = serialize_with_manifest()

    if len(serialized) > cap:
        errors.append(
            f'必需 section 保全后仍超过 CONTEXT_CAP ({len(serialized)}>{cap})')

    # Mutation guard: a future refactor must not "solve" the cap by changing a
    # required section.  This also detects accidental loss of nested HK/US legs.
    for name in REQUIRED_SECTIONS:
        before = _required_section(original, name)
        after = _required_section(candidate, name)
        if before != after:
            manifest[name]['status'] = 'trimmed'
            errors.append(f'必需 section 被改写: {name}')
    for name in PROTECTED_FIELDS:
        if name in original and original.get(name) != candidate.get(name):
            manifest[name]['status'] = 'trimmed'
            errors.append(f'受保护字段被改写: {name}')

    return {
        'payload': candidate,
        'serialized': serialized,
        'manifest': manifest,
        'complete': not errors,
        'errors': errors,
    }


def fail_closed_artifacts(today, prepared):
    """Deterministic no-action output for incomplete required data."""
    missing = '；'.join(prepared.get('errors') or ['必需数据不完整'])
    md = (
        f"---\nlayout: default\ntitle: 盘前深度简报 · {today} (数据不完整)\n"
        f"description: \"必需持仓数据不完整；本次不生成交易动作。\"\n---\n\n"
        f"# ⚠️ 数据不完整，本次不生成交易动作\n\n"
        f"{missing}。为避免在港股或美股账本盲区下下单，所有买入、卖出、加减仓动作均已禁止。\n\n"
        f"section manifest：\n```json\n"
        f"{json.dumps(prepared.get('manifest') or {}, ensure_ascii=False, indent=2)}\n```\n"
    )
    plan = {
        'schema_version': 2,
        'date': today,
        'data_complete': False,
        'decisions': [],
        'section_manifest': prepared.get('manifest') or {},
    }
    generation_id = (prepared.get('payload') or {}).get('generation_id')
    if generation_id:
        plan['context_generation_id'] = generation_id
    return md, plan


def _sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def receipt_path(root, today):
    return root / 'memory' / '.tmp' / f'brief-fallback-receipt-{today}.json'


def artifact_paths(root, today, *, structured=False):
    """What one successful fallback run writes, keyed as the receipt names them."""
    return {
        'plan': (brief_prose.plan_draft_path(root, today) if structured
                 else root / 'memory' / f'{today}-plan.json'),
        'judgment': root / 'memory' / '.tmp' / f'brief-judgment-{today}.json',
    }


def verify_receipt(root, today):
    """(ok, message): did a fallback run in this workspace write today's brief?

    A file existing answers a different question. The weekly rehearsal runs on
    days the primary brief is healthy, so the checkout already carries today's
    pre-open.md; on 2026-10-07 every provider attempt failed and the drill
    still reported "produced 44612 bytes" off that committed file (#2818). The
    receipt is written last, by the run that wrote the plan and the judgment,
    and pins their hashes and the generation they were written against.
    """
    path = receipt_path(root, today)
    try:
        receipt = json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return False, 'no receipt: this run did not generate a brief'
    except (OSError, ValueError) as exc:
        return False, f'receipt unreadable: {exc}'
    manifest = root / 'memory' / '.tmp' / f'brief-context-{today}' / 'manifest.json'
    try:
        generation_id = json.loads(manifest.read_text(encoding='utf-8')).get('generation_id')
    except (OSError, ValueError) as exc:
        return False, f'context manifest unreadable: {exc}'
    if receipt.get('context_generation_id') != generation_id:
        return False, (f"receipt is for generation {receipt.get('context_generation_id')}, "
                       f'the context is now {generation_id}')
    sizes = {}
    for name, target in artifact_paths(root, today, structured=prose_claims.enabled(receipt)).items():
        expected = (receipt.get('artifacts') or {}).get(name)
        if not target.is_file() or expected != _sha256(target):
            return False, f'{name} is not the file this run wrote'
        sizes[name] = target.stat().st_size
    return True, ('generation ' + str(generation_id) + ' · '
                  + ' · '.join(f'{name} {size} bytes' for name, size in sizes.items()))


#: The least wall clock worth starting a repair turn with; the first real
#: reply took 188s (2026-10-09 rehearsal).
REPAIR_MIN_SECONDS = 240
#: Real replies have failed twice over — malformed JSON first, then a refused
#: decision in the repaired text — so one turn is not always enough. The
#: budget, not this number, is what usually ends it.
MAX_REPAIR_TURNS = 2


class ReplyRejected(Exception):
    """The reply cannot be written as it stands; the message says why."""


def checked_reply(out, today, packet, *, context=None):
    """(plan, judgment, advisories) ready to write, or `ReplyRejected`.

    Everything postflight would fail the brief for and that this side can see
    is a rejection: the reply's shape, the plan schema, the harness's action
    bounds, a judgment with nothing to render. Judgment overlay findings come
    back as advisories, except conflicting remaining-share targets, which
    postflight treats as critical and this adapter rejects before writing.
    """
    generation_id = (packet.get('_meta') or {}).get('generation_id')
    try:
        plan, judgment = split_plan_and_judgment(out)
    except ValueError as exc:
        raise ReplyRejected(str(exc))
    if 'actions' in plan:
        raise ReplyRejected('plan uses the forbidden v1 `actions` field; use `decisions`')
    plan['date'] = plan.get('date') or today
    plan['context_generation_id'] = generation_id
    draft_plan = plan
    draft_judgment = judgment
    structured = prose_claims.enabled(context)
    judgment['schema_version'] = decision_packet.JUDGMENT_SCHEMA_VERSION
    judgment['context_generation_id'] = generation_id
    try:
        if structured:
            renderer = prose_claims.ClaimRenderer(context, packet=packet)
            plan = brief_prose.render_plan(
                decision_packet.bind_full_position_cuts(plan, packet), renderer)
            judgment = brief_prose.render_judgment(judgment, renderer)
            if renderer.blocking_issues:
                raise ReplyRejected('；'.join(renderer.blocking_issues[:10]))
        plan = decision_v2.normalize_authored_plan(plan)
    except ReplyRejected:
        raise
    except Exception as exc:  # noqa: BLE001
        raise ReplyRejected(f'plan cannot be normalized: {exc}')
    # The filename is what binds the plan to its date (#1915): `or today` only
    # fills a missing date, and a model-written wrong one would otherwise land
    # as memory/<today>-plan.json and derive every id from the wrong day.
    errors = list(decision_v2.validate_plan(plan, f'memory/{today}-plan.json'))
    plan = decision_packet.bind_full_position_cuts(plan, packet)
    errors += decision_packet.validate_plan_constraints(plan, packet)
    plan = decision_packet.bind_policy_review(plan, packet)
    if not isinstance(judgment.get('ticker_judgments'), list) or not judgment['ticker_judgments']:
        errors.append('judgment carries no ticker_judgments')
    if errors:
        # Name the rows the errors point at, with the harness facts they have
        # to agree with: `decision[8]` alone tells neither the model in the
        # repair turn nor whoever reads the job log which ticker was refused,
        # and "add requires technical_setup_id" does not say which id. The
        # third real run named SPCX and the repair still left the fields out.
        decisions = plan.get('decisions') if isinstance(plan.get('decisions'), list) else []
        named = sorted({int(index) for index in re.findall(r'decision\[(\d+)\]', ' '.join(errors))})
        rows = []
        for index in named:
            row = decisions[index] if index < len(decisions) else None
            if not isinstance(row, dict):
                continue
            ticker = str(row.get('ticker'))
            facts = decision_packet.decision_row(packet, ticker)
            if facts is None:
                rows.append(f"decision[{index}] is {ticker} {row.get('action')}: "
                            'not a holding or a swap target in the packet, '
                            'so it cannot be a decision')
                continue
            setups = (facts.get('technical') or {}).get('setups') or []
            constraints = facts.get('constraints') or {}
            rows.append(
                f"decision[{index}] is {ticker} {row.get('action')}: packet open_actions="
                f"{_compact(constraints.get('open_actions') or constraints.get('allowed_actions'))}, "
                f"closed_actions={_compact(constraints.get('closed_actions'))}, "
                f"technical.setups={_compact(setups)}, "
                f"swap_mandate={_compact(constraints.get('swap_mandate'))}")
        raise ReplyRejected('; '.join(errors + rows))
    findings = decision_packet.validate_judgment_overlay(packet, judgment, plan=plan)
    conflicts = [issue for issue in findings if '判断与计划股数冲突' in issue]
    if conflicts:
        raise ReplyRejected('; '.join(conflicts))
    return (draft_plan, draft_judgment, findings) if structured else (plan, judgment, findings)


CACHE_PREFIX_DELIMITER = '\n\nDecision packet '


def repair_instruction(reason):
    """Delta instruction for a multi-turn repair, keeping the initial prompt prefix cached."""
    return (
        f"你上一次的回复没有通过写盘前的校验：\n{reason}\n\n"
        "只改被指出的地方，其余内容原样保留，重新输出完整的 "
        '{"plan": {...}, "judgment": {...}} 这一个 JSON 对象。'
        "被点名的 decision：上面列出了该票 packet 的 open_actions、closed_actions、technical.setups 与 swap_mandate。"
        "错误末尾方括号里是代码：FACT_ 是引用或数字不实，FEAS_/AUTH_ 是做不了或没有授权，按原因改；"
        "按 SKILL.md 的风控「换仓的买腿怎么写」及 Step 4 B 的两类 add 规则修正买腿；"
        "不要编 setup、事件或回执，也不要为了过校验而放弃你的判断。"
    )


def repair_messages(system, user, out, reason):
    """Multi-turn message list preserving the exact Turn 1 system+user prefix for KV/prompt caching."""
    return [
        {'role': 'system', 'content': system},
        {'role': 'user', 'content': user},
        {'role': 'assistant', 'content': out},
        {'role': 'user', 'content': repair_instruction(reason)},
    ]


def repair_prompt(user, out, reason):
    """Legacy single-turn concatenated repair prompt (retained for direct callers/tests)."""
    return (
        f"{user}\n\n"
        f"你上一次的回复：\n{out}\n\n"
        f"它没有通过写盘前的校验：\n{reason}\n\n"
        "只改被指出的地方，其余内容原样保留，重新输出完整的 "
        '{"plan": {...}, "judgment": {...}} 这一个 JSON 对象。'
        "被点名的 decision：上面列出了该票 packet 的 open_actions、closed_actions、technical.setups 与 swap_mandate。"
        "错误末尾方括号里是代码：FACT_ 是引用或数字不实，FEAS_/AUTH_ 是做不了或没有授权，按原因改；"
        "按 SKILL.md 的风控「换仓的买腿怎么写」及 Step 4 B 的两类 add 规则修正买腿；"
        "不要编 setup、事件或回执，也不要为了过校验而放弃你的判断。"
    )


_BRIEF_REFERENCE = re.compile(
    r"^\[[^\]\n]+\]\(references/(?P<name>packet|swarm|plan-schema|style)\.md\)$",
    re.MULTILINE,
)


def _read_brief_skill(root):
    """Resolve the staged references for the single-turn fallback prompt."""
    directory = root / "skills/daily-deep-brief"
    entry = (directory / "SKILL.md").read_text(encoding="utf-8")

    def include(match):
        name = match["name"]
        return (directory / "references" / f"{name}.md").read_text(encoding="utf-8").strip()

    return _BRIEF_REFERENCE.sub(include, entry)



def main(argv=None):
    """Generate today's fallback brief; `--verify-receipt` only checks one was written.

    Exit 0 from `--verify-receipt` means a fallback run in this workspace wrote
    today's plan and judgment; it generates nothing.
    """
    import argparse
    parser = argparse.ArgumentParser(prog="clawock-brief-fallback", description=__doc__)
    parser.add_argument("--verify-receipt", action="store_true", help="check today’s fallback receipt without generating a brief")
    args = parser.parse_args(argv)
    today = (os.environ.get('TODAY') or sessions.hkt_today().isoformat()).strip()
    root = workspace_root()
    if args.verify_receipt:
        ok, message = verify_receipt(root, today)
        print(message)
        return 0 if ok else 1
    context_relative = f'memory/.tmp/brief-context-{today}.json'
    ctx_path = root / context_relative
    if not ctx_path.exists():
        print(f'FATAL: no preflight context at {context_relative}', file=sys.stderr)
        sys.exit(1)
    # A closed-market sentinel is not an incomplete context — it is a context
    # that says nothing was due. Falling through would hand `fail_closed_artifacts`
    # an empty payload and write a zero-action pre-open.md + plan.json for a day
    # neither market opens, which then reads downstream as "the brief ran and had
    # nothing to say". Exit before writing anything. (brief_watchdog gates the
    # same day and should never dispatch us here; this is the second layer, and
    # a manual `gh workflow run` is exactly how the first one gets bypassed.)
    raw_ctx = ctx_path.read_text()
    try:
        status = json.loads(raw_ctx).get('status')
        if status in {'price_refresh_failed', 'portfolio_integrity_failed', 'preflight_timeout'}:
            print(f'FATAL: {context_relative} reports {status}', file=sys.stderr)
            sys.exit(1)
        if status == 'market_closed':
            print(f'  skip: {context_relative} is a market_closed sentinel — no brief was due')
            return
    except (ValueError, AttributeError):
        pass  # malformed context is prepare_context's problem, not this gate's

    prepared = prepare_context(raw_ctx)
    if prepared['complete'] and prose_claims.archive_only(json.loads(raw_ctx)):
        raise SystemExit('archived brief is read-only, regenerate preflight')
    if not prepared['complete']:
        md, plan = fail_closed_artifacts(today, prepared)
        safe_write_text(root / 'memory' / f'{today}-pre-open.md', md)
        safe_write_json(root / 'memory' / f'{today}-plan.json', plan)
        print('  fail-closed: required context incomplete; wrote zero-action artifacts')
        return
    context = prepared['serialized']
    audit = json.loads(raw_ctx)
    structured = prose_claims.enabled(audit)

    # The same generation's packet postflight will validate against. Without it
    # there is no judgment template to fill and nothing to bind the plan to, and
    # postflight would refuse the result anyway (`decision packet 不可用`).
    manifest_path = ctx_path.with_suffix('') / 'manifest.json'
    try:
        packet = decision_packet.read_packet(manifest_path)
    except Exception as exc:  # noqa: BLE001
        raise SystemExit(f'decision packet unavailable for {today}: {exc}')
    generation_id = (packet.get('_meta') or {}).get('generation_id')

    skill = _read_brief_skill(root)
    system = SINGLE_TURN_ADAPTER
    template = json.dumps(decision_packet.judgment_template(packet), ensure_ascii=False)
    packet_text = _compact(packet)
    user = (
        f"SKILL.md:\n{skill}\n\n"
        f"{storytelling_prompt()}\n\n"
        f"Decision packet (harness 编译的事实、风险与 action bounds):\n"
        f"```json\n{packet_text}\n```\n\n"
        f"judgment 模板:\n```json\n{template}\n```\n\n"
        f"Preflight context (deterministic data, 数字以此为准；含 section manifest):\n"
        f"```json\n{context}\n```\n\n"
        '只输出 {"plan": {...}, "judgment": {...}} 这一个 JSON 对象。'
    )

    # BRIEF_MAX_TOKENS, not 32000: that old number was mimo-v2.5-pro's cap, left behind
    # when MiniMax M3 became primary on 2026-06-16 (M3 maxOutput is 131072, and chat()
    # now clamps per provider, so a budget above the fallback's cap no longer breaks it).
    # 32000 was not merely conservative, it was fatal: chat() leaves thinking
    # enabled, so _call_provider spends min(max_tokens-1024, 16000) of the SAME output
    # budget on reasoning — half of it — leaving ~16K for prose. The brief runs ~33KB.
    # On 2026-08-11 that produced `102644 in / 32000 out (stop=max_tokens)`: the markdown
    # was truncated mid-body, the trailing ```json``` plan block was never emitted, and
    # validation correctly refused to write anything. Net effect: the only automatic
    # recovery path could not physically emit a complete brief.
    # timeout=900: the full-context brief prefills ~116KB and thinks before emitting
    # ~20K tokens; the 180s default timed out 3x on 2026-07-16 and killed the run.
    def report_chain(stats):
        # C-F3a: one grep-able line saying which leg won and what each cost —
        # before this, the job log had per-attempt token lines but nothing that
        # answered "did the fallback write today's brief, and how slow was it?".
        legs = stats.get('legs') or []
        if legs:
            print('LLM chain: ' + ' | '.join(
                f"{l['provider']} {'OK' if l['ok'] else 'FAIL'} "
                f"attempts={l['attempts']} {l['wall_s']}s"
                + (f" ({l.get('error', '')[:60]})" if not l['ok'] else '')
                for l in legs))

    started = time.monotonic()
    stats = {}
    for section, text in (("decision_packet", packet_text), ("judgment_template", template),
                          ("preflight_context", context)):
        record(generation_id, section, len(text.encode("utf-8")))
    out = chat(system=system, user=user, max_tokens=BRIEF_MAX_TOKENS,
               temperature=0.6, timeout=BRIEF_LLM_TIMEOUT_SECONDS, stats_out=stats,
               thinking_effort=BRIEF_LLM_THINKING_EFFORT,
               cache_control=True, cache_prefix_delimiter=CACHE_PREFIX_DELIMITER)
    report_chain(stats)

    # VALIDATE BEFORE WRITING ANYTHING (2026-07-16). This used to write pre-open.md
    # first and validate after, so a vendor that returns 200 with junk (MiniMax does:
    # 2026-07-16 gave "121 in / 80 out (stop=end_turn)" then failed validation) left a
    # junk pre-open.md on disk. Two ways that bites: the repo's publish cron sweeps
    # memory/ every 20 min and would commit it, and brief-fallback.yml's own skip gate
    # keys on pre-open.md existing — one junk file and every later fallback self-skips.
    # Nothing may touch memory/ until the plan and the judgment are known usable.
    # Repair turns. The host brief gets this for free — postflight says `fail`,
    # the model fixes the named field and reruns — and a single turn had no
    # equivalent: the first real run of this contract (rehearsal 2026-10-09)
    # lost a whole brief to one `add` decision missing its setup fields. They
    # spend what is left of the job's LLM budget, never a second full one.
    # Multi-turn messages preserve the exact Turn 1 system + user prefix so
    # provider prompt caching hits on the ~600KB input instead of re-prefilling it.
    budget = float(os.environ.get(DEADLINE_ENV) or BRIEF_LLM_TIMEOUT_SECONDS)
    for turn in range(MAX_REPAIR_TURNS + 1):
        try:
            plan, judgment, advisories = checked_reply(out, today, packet, context=audit)
            break
        except ReplyRejected as rejected:
            left = budget - (time.monotonic() - started)
            print(f'  reply rejected: {rejected}')
            if turn == MAX_REPAIR_TURNS:
                raise SystemExit(f'model reply rejected after {turn} repair turn(s): {rejected}')
            if left < REPAIR_MIN_SECONDS:
                raise SystemExit(
                    f'model reply rejected with {left:.0f}s left, no repair turn: {rejected}')
            print(f'  repair turn {turn + 1} ({left:.0f}s left of {budget:.0f}s)')
            stats = {}
            out = chat(messages=repair_messages(system, user, out, rejected),
                       max_tokens=BRIEF_MAX_TOKENS, temperature=0.2,
                       timeout=BRIEF_LLM_TIMEOUT_SECONDS, deadline_seconds=left,
                       stats_out=stats, thinking_effort=BRIEF_LLM_THINKING_EFFORT,
                       cache_control=True,
                       cache_prefix_delimiter=CACHE_PREFIX_DELIMITER)
            report_chain(stats)
    for issue in advisories:
        print(f'  warn: judgment: {issue}')

    # Atomic (#1493): the publish sweep would commit a half-written plan.json.
    # No pre-open.md here: the report is the harness's to render, from these
    # two files, in the postflight step that follows.
    paths = artifact_paths(root, today, structured=structured)
    receipt_path(root, today).unlink(missing_ok=True)
    safe_write_json(paths['plan'], plan)
    safe_write_json(paths['judgment'], judgment)
    winner = next((leg for leg in stats.get('legs') or [] if leg.get('ok')), {})
    safe_write_json(receipt_path(root, today), {
        'date': today,
        'context_generation_id': generation_id,
        **({prose_claims.FIELD: prose_claims.VERSION} if structured else {}),
        'artifacts': {name: _sha256(path) for name, path in paths.items()},
        # Which provider's reply became the plan: postflight records it as the
        # proposals' author (`decision.proposals.authorship`).
        'author_model': winner.get('model'),
        'author_provider': winner.get('provider'),
    })
    print(f'  wrote plan.json + judgment '
          f'({len(plan.get("decisions", []))} decisions, generation {generation_id})')


if __name__ == '__main__':
    sys.exit(main())
