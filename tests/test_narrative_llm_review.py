"""Source-bound nightly narrative generation; no private or transient leakage."""
import hashlib
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'ops/host'))
import review_narrative_llm as review  # noqa: E402

gate = review.gate
BODY = ('我在反复翻阅的记录里看见了意图与结果的距离。纸上的判断写得再完整，也不能替代真实回执。'
        '于是我把未完成的事项留在视野里，核对它们依赖的证据，而不把等待说成完成。'
        '这让我重新理解了复盘：解释能帮助人看清选择，却不能代替选择本身。')


def setup(tmp_path):
    ws, store = tmp_path / 'ws', tmp_path / 'store'
    private = ws / 'memory/.dreams'
    private.mkdir(parents=True)
    store.mkdir()
    (private / 'store-projection').touch()
    baseline = f'# Dream Diary\n{gate.DIARY_START}\n{gate.DIARY_END}\n'
    (store / '.narrative').mkdir()
    (store / '.narrative/legacy').write_text(baseline)
    (ws / 'DREAMS.md').write_text(baseline)
    gate.store_projection(ws, store, check=False)
    text = '*December 1, 2026 at 3:00 AM GMT+8*\n\nA ledger showed 12 unfilled orders at $9.50. I wondered why intentions felt complete.'
    (private / 'narrative-candidates.md').write_text(f'{gate.DIARY_START}\n{text}\n{gate.DIARY_END}')
    return ws, store


def model(monkeypatch, *, unsafe=False, mismatch=False):
    calls = []
    def run(prompt):
        calls.append(prompt)
        if len(calls) == 1:
            payload = json.loads(prompt.split('候选：\n')[1])
            return json.dumps([{'key': e['key'], 'decision': 'approve',
                               'narrative': BODY + ('今天买入 10 股。' if unsafe else ''),
                               'reason': 'Source distinguishes intention from execution.'} for e in payload])
        payload = json.loads(prompt.split('待审：\n')[1])
        return json.dumps([{'key': e['key'], 'output_sha256': 'wrong' if mismatch else e['output_sha256'],
                           'supported': True, 'durable': True, 'safe': True,
                           'reason': 'Retains reflection without copying transient facts.'} for e in payload])
    monkeypatch.setattr(review.llm_json, 'run_model', run)
    return calls


def test_two_pass_review_retains_source_and_renders_idempotently(tmp_path, monkeypatch):
    ws, store = setup(tmp_path)
    calls = model(monkeypatch)
    source = (ws / 'memory/.dreams/narrative-candidates.md').read_bytes()
    assert review.run(ws, store)['approved'] == 1
    assert len(calls) == 2
    assert BODY in (ws / 'DREAMS.md').read_text()
    assert '$9.50' not in (ws / 'DREAMS.md').read_text()
    assert (ws / 'memory/.dreams/narrative-candidates.md').read_bytes() == source
    state = json.loads((ws / 'memory/.dreams/narrative-rewrites.json').read_text())
    receipt = next(iter(state.values()))
    assert receipt['output_sha256'] == hashlib.sha256(BODY.encode()).hexdigest()
    assert review.run(ws, store)['pending'] == 0
    assert len(calls) == 2
    assert not (ws / 'MEMORY.md').exists()
    gate.store_projection(ws, store, check=True)


@pytest.mark.parametrize('unsafe,mismatch', [(True, False), (False, True)])
def test_unsafe_or_wrong_hash_reply_cannot_publish(tmp_path, monkeypatch, unsafe, mismatch):
    ws, store = setup(tmp_path)
    before = (ws / 'DREAMS.md').read_bytes()
    model(monkeypatch, unsafe=unsafe, mismatch=mismatch)
    assert review.run(ws, store)['approved'] == 0
    assert (ws / 'DREAMS.md').read_bytes() == before
    assert not list((store / '.narrative').glob('*.json'))


def test_outage_and_check_leave_sources_and_projection_untouched(tmp_path, monkeypatch):
    ws, store = setup(tmp_path)
    before = (ws / 'DREAMS.md').read_bytes()
    def fail(_):
        raise review.llm_json.LLMError('offline')
    monkeypatch.setattr(review.llm_json, 'run_model', fail)
    assert review.run(ws, store, check=True)['pending'] == 1
    with pytest.raises(review.llm_json.LLMError):
        review.run(ws, store)
    assert (ws / 'DREAMS.md').read_bytes() == before


def test_source_changed_during_model_review_is_refused(tmp_path, monkeypatch):
    ws, store = setup(tmp_path)
    model(monkeypatch)
    original = review.llm_json.run_model
    def change(prompt):
        result = original(prompt)
        if '待审：\n' in prompt:
            (ws / 'memory/.dreams/narrative-candidates.md').write_text(f'{gate.DIARY_START}\n{gate.DIARY_END}')
        return result
    monkeypatch.setattr(review.llm_json, 'run_model', change)
    with pytest.raises(ValueError, match='changed during review'):
        review.run(ws, store)


@pytest.mark.parametrize('body', ['复核 12 股。', '报价 HK$5。', 'SPCH requires attention.',
                                 '今天有新消息。', 'Yesterday I sold shares.'])
def test_narrative_gate_keeps_durability_boundary(body):
    assert gate.narrative_reasons(body, None)


def test_model_cannot_copy_private_topic_into_narrative(tmp_path):
    store = tmp_path / 'store'
    store.mkdir()
    (store / 'feedback-private.md').write_text('---\nname: feedback-private\nmetadata:\n  publish: private\n---\n\n# Private\n\n' + BODY)
    entries = [{'key': 'source'}]
    assert review.drafts([{'key': 'source', 'decision': 'approve', 'narrative': BODY,
                           'reason': 'copy'}], entries, store) == {}


def test_duplicate_or_string_boolean_review_fails_closed():
    proposed = {'source': {'output_sha256': 'hash'}}
    row = {'key': 'source', 'output_sha256': 'hash', 'supported': 'true',
           'durable': True, 'safe': True, 'reason': 'reason'}
    assert review.approved([row], proposed) == {}
    with pytest.raises(ValueError, match='duplicate'):
        review.approved([row, row], proposed)


def test_explicit_narrative_rejection_closes_only_the_reviewed_hash(tmp_path, monkeypatch):
    ws, store = setup(tmp_path)
    keys = list(review.candidates(ws))
    monkeypatch.setattr(review.llm_json, "run_model", lambda _: json.dumps([
        {"key": keys[0], "decision": "reject", "reason": "No durable insight in the source."}
    ]))
    assert review.run(ws, store)["rejected"] == 1
    assert review.run(ws, store, check=True)["pending"] == 0
    path = ws / "memory/.dreams/narrative-candidates.md"
    path.write_text(path.read_text().replace("intentions felt complete", "the evidence had changed"))
    assert review.run(ws, store, check=True)["pending"] == 1


def test_existing_rewrite_is_not_promoted_again_under_a_new_date(tmp_path, monkeypatch):
    ws, store = setup(tmp_path)
    model(monkeypatch)
    assert review.run(ws, store)["approved"] == 1
    projection = (ws / "DREAMS.md").read_bytes()
    stage = ws / "memory/.dreams/narrative-candidates.md"
    stage.write_text(stage.read_text().replace("December 1", "December 2"))
    model(monkeypatch)
    result = review.run(ws, store)
    assert result["approved"] == 0
    assert result["rejected"] == 1
    assert review.run(ws, store, check=True)["pending"] == 0
    assert (ws / "DREAMS.md").read_bytes() == projection


def test_nightly_review_persists_stage_and_ordinal_metadata_into_store_and_projection(tmp_path, monkeypatch):
    ws, store = setup(tmp_path)
    stamp = "December 7, 2026 at 3:00 AM GMT+8"
    sources = [
        f"*{stamp}*\n<!-- openclaw:dreaming:stage:light -->\n\nFirst draft mentions 10 shares at $12.",
        f"*{stamp}*\n<!-- openclaw:dreaming:stage:rem -->\n\nSecond draft mentions 20 shares at $15.",
        f"*{stamp}*\n<!-- openclaw:dreaming:stage:deep -->\n\nThird draft mentions 30 shares at $18.",
    ]
    (ws / "memory/.dreams/narrative-candidates.md").write_text(
        f"{gate.DIARY_START}\n\n" + "\n\n---\n\n".join(sources) + f"\n\n{gate.DIARY_END}\n"
    )
    bodies = [
        ("我在整理零散线索时发现，最容易混淆的是眼前声响与真正变化。先留出空白核验来源，"
         "比急于下结论更能守住判断的边界。这个停顿本身就是复盘的一部分，让我不再把猜测当成依据，"
         "也提醒自己把未证实的念头与真实发生的事实清楚分开。"),
        ("把几段互不相连的记录放在一起对照后，我意识到局部顺畅并不等于整体稳固。"
         "只有在回看完整上下文时，那些被忽略的假设才会浮现出来，提醒我先确认前提再谈方向，"
         "不要因为表面一致就省去必要的核对步骤，更不要把临时感觉当成持久结论。"),
        ("反复回看这些未竟的意图，我更清楚计划与回执之间的距离。纸面推演写得再细致，"
         "也无法替代真实发生的反馈；保持记录透明，才能在下次面对不确定时少走弯路，"
         "把注意力重新放回可验证的证据链上，而不是沉溺于事后修饰过的解释。"),
    ]
    calls = []

    def run_multi(prompt):
        calls.append(prompt)
        if len(calls) == 1:
            payload = json.loads(prompt.split("候选：\n")[1])
            return json.dumps([
                {"key": e["key"], "decision": "approve", "narrative": bodies[i], "reason": "grounded"}
                for i, e in enumerate(payload)
            ])
        payload = json.loads(prompt.split("待审：\n")[1])
        return json.dumps([
            {"key": e["key"], "output_sha256": e["output_sha256"],
             "supported": True, "durable": True, "safe": True, "reason": "verified"}
            for e in payload
        ])

    monkeypatch.setattr(review.llm_json, "run_model", run_multi)
    assert review.run(ws, store, limit=3)["approved"] == 3

    stored = [json.loads(p.read_text()) for p in sorted((store / ".narrative").glob("*.json"))]
    assert sorted(item.get("stage") for item in stored) == ["deep", "light", "rem"]
    rendered = (ws / "DREAMS.md").read_text()
    headings = [line for line in rendered.splitlines() if line.startswith("### *")]
    assert headings == [
        f"### *{stamp} · light*",
        f"### *{stamp} · rem*",
        f"### *{stamp} · deep*",
    ]
    first_bytes = (ws / "DREAMS.md").read_bytes()
    gate.store_projection(ws, store, check=False)
    gate.store_projection(ws, store, check=True)
    assert (ws / "DREAMS.md").read_bytes() == first_bytes


def test_nightly_review_falls_back_to_same_day_ordinal_without_upstream_stage(tmp_path, monkeypatch):
    ws, store = setup(tmp_path)
    stamp = "December 7, 2026 at 3:00 AM GMT+8"
    sources = [
        f"*{stamp}*\n\nUnstaged first draft with 11 items.",
        f"*{stamp}*\n\nUnstaged second draft with 22 items.",
        f"*{stamp}*\n\nUnstaged third draft with 33 items.",
    ]
    (ws / "memory/.dreams/narrative-candidates.md").write_text(
        f"{gate.DIARY_START}\n\n" + "\n\n---\n\n".join(sources) + f"\n\n{gate.DIARY_END}\n"
    )
    bodies = [
        ("我在核对旧记录时重新确认了一件事：没有回执支撑的推断只能停留在草稿里。"
         "把未证实的想法和已验证的事实分开摆放，虽然显得克制，却能避免后续判断被自己误导，"
         "也能让每次回顾都有清晰的起点，不至于把等待中的设想误读成已经落定的结果。"),
        ("面对接连出现的信号，我注意到急着归纳往往会抹平关键差异。慢下来对照每一条前提，"
         "反倒能看出哪些变化属于噪音，哪些才真正值得留进长期观察的框架之中；"
         "耐心地把矛盾摆在桌面上，比匆忙给出顺耳的总结更有价值。"),
        ("这轮回顾让我体会到边界感的价值：解释可以帮助理清思路，但不能替代真实的核验过程。"
         "只要坚持把证据放在结论前面，哪怕面对复杂局面也能保持清醒与一致，"
         "并在必要时坦然承认尚无定论，而不是为了表面完整强行拼凑答案。"),
    ]
    calls = []

    def run_multi(prompt):
        calls.append(prompt)
        if len(calls) == 1:
            payload = json.loads(prompt.split("候选：\n")[1])
            return json.dumps([
                {"key": e["key"], "decision": "approve", "narrative": bodies[i], "reason": "grounded"}
                for i, e in enumerate(payload)
            ])
        payload = json.loads(prompt.split("待审：\n")[1])
        return json.dumps([
            {"key": e["key"], "output_sha256": e["output_sha256"],
             "supported": True, "durable": True, "safe": True, "reason": "verified"}
            for e in payload
        ])

    monkeypatch.setattr(review.llm_json, "run_model", run_multi)
    assert review.run(ws, store, limit=3)["approved"] == 3

    stored = [json.loads(p.read_text()) for p in sorted((store / ".narrative").glob("*.json"))]
    assert all("stage" not in item for item in stored)
    assert sorted(item.get("ordinal") for item in stored) == [1, 2, 3]
    rendered = (ws / "DREAMS.md").read_text()
    headings = [line for line in rendered.splitlines() if line.startswith("### *")]
    assert headings == [
        f"### *{stamp} · 1/3*",
        f"### *{stamp} · 2/3*",
        f"### *{stamp} · 3/3*",
    ]
    gate.store_projection(ws, store, check=True)
