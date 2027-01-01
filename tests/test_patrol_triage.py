"""clawock-patrol triage (2026-10-01): severity is backed by evidence, filing counts
never limit findings, one root cause is one issue, and the round's
yield is readable by the dsh panel. Since 2026-10-11 a P3 owes a line on what leaving it costs.
Unit tests on the pure half plus gate runs against a stub `gh`."""
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "ops/host/clawock-patrol"
sys.path.insert(0, str(TOOL))

import patrol_intel  # noqa: E402
import triage  # noqa: E402

INFRA = "无（基础设施）"


def assess(title="[patrol] x", body="", surface="面板", refs=(("src/clawock/a.py", "3"),), red="", lens="logic", noisy=None):
    return triage.assess(title=title, body=body, surface=surface, infra_label=INFRA, refs=list(refs), red=red,
                         lens=lens, noisy=noisy)


def test_declared_levels_hold_only_with_todays_artifacts():
    body = "## 分级\n严重度: P0\n领域: data\n类型: bug\n关联: 无\n"
    v = assess(body=body, red="python3 -c \"import json; d=json.load(open('assets/data/dashboard.json'))\"")
    assert (v.severity, v.area, v.kind) == ("P0", "data", "bug") and not v.notes
    # the same claim read only from source: a P0 nobody showed in real output becomes P2
    v = assess(body=body, red="grep -n total src/clawock/a.py")
    assert v.severity == "P2" and "真实产物" in v.notes[0]
    # P0 is kept for money/decision/delivery/leaks
    v = assess(body=body.replace("data", "dashboard"), red="cat assets/data/x.json")
    assert v.severity == "P1"


def test_nits_are_p3_whatever_the_draft_says():
    v = assess(body="严重度: P1\n领域: docs\n类型: drift\n", refs=[("README.md", "12")], red="grep memory/ README.md")
    assert v.severity == "P3"
    v = assess(title="[patrol] 卡片 hover 对比度只有 2.1:1", body="严重度: P2\n领域: dashboard\n类型: bug\n",
               refs=[("site/assets/css/dashboard.css", "40")])
    assert v.severity == "P3"
    # colour that carries the money reading is not a nit
    v = assess(title="[patrol] 涨跌颜色反了：下跌印成绿色", body="严重度: P2\n领域: dashboard\n类型: bug\n",
               refs=[("site/assets/css/dashboard.css", "40")])
    assert v.severity == "P2"
    v = assess(body="严重度: P1\n领域: ops\n类型: gate-gap\n", surface=INFRA, red="cat logs/x.json")
    assert v.severity == "P2"


def test_missing_fields_are_inferred_and_features_are_capped():
    v = assess(title="[patrol] README 仍写「六个产物」", body="", refs=[("README.md", "3")])
    assert v.area == "docs" and v.kind == "drift" and v.severity == "P3" and set(v.inferred) == {"severity", "area", "kind"}
    v = assess(body="严重度: P1\n领域: delivery\n类型: feature\n", red="cat memory/x.md", lens="peers")
    assert v.severity == "P2"


def test_noise_feedback_demotes_the_category():
    v = assess(body="严重度: P2\n领域: dashboard\n类型: bug\n", noisy={("dashboard", "bug")})
    assert v.severity == "P3" and "反馈回路" in v.notes[-1]


def test_noise_feedback_never_touches_a_finding_shown_on_todays_artifact():
    # data/bug was "noisy" on 10-11 (4 rejected among 22 fixed): a wrong P&L number filed that day
    # would have been labelled P3. Other drafts being rejected does not make this one less true.
    red = "python3 -c \"import json; d=json.load(open('assets/data/dashboard.json'))\""
    for sev in ("P0", "P1"):
        v = assess(body=f"严重度: {sev}\n领域: data\n类型: bug\n", red=red, noisy={("data", "bug")})
        assert v.severity == sev and not v.notes


def test_filing_counts_never_limit_any_severity_and_a_p3_owes_its_cost():
    now = time.time()
    rows = [{"route": "issue", "ts": now - 60, "severity": "P2", "kind": "feature"}] * 2000
    for severity in ("P0", "P1", "P2"):
        for kind in ("bug", "feature"):
            assert triage.route(triage.Verdict(severity, "data", kind, "peers"), rows, now) == ("issue", "")
    assert not hasattr(triage, "BUDGET")
    # a P3 is filed like the rest once the draft says what leaving it costs; otherwise it goes back
    p3 = triage.Verdict("P3", "docs", "drift", "docs")
    assert triage.route(p3, rows, now, cost="下一个按注释找输出的人会漏掉第五个文件") == ("issue", "")
    where, why = triage.route(p3, rows, now)
    assert where == "candidate" and "代价" in why


def test_the_cost_line_is_free_text_but_none_is_not_a_cost():
    grade = "## 分级\n严重度: P3\n领域: docs\n类型: drift\n关联: 无\n"
    assert triage.stated_cost(grade) == ""
    for empty in ("无", "没有。", "N/A", "none", "—", "不一致"):          # the last one is just too short to mean anything
        assert triage.stated_cost(grade + f"代价: {empty}\n") == "", empty
    # internal cost counts: a P3 is judged on being true and specific, not on having a victim
    assert "第五个" in triage.stated_cost(grade + "代价: 下一个按注释找输出的人会漏掉第五个文件，#2543 就是这么来的\n")
    # a debt draft already answers it in 反证
    assert triage.stated_cost("## 落点与收益\n反证: 无先例，本次为预防性；不改的话每加一条政策都要改 285 行的同一个函数\n")


def test_fingerprint_groups_by_enclosing_function(tmp_path):
    src = tmp_path / "src/clawock/x.py"
    src.parent.mkdir(parents=True)
    src.write_text("import os\n\ndef alpha(v):\n    a = 1\n    return a\n\nclass B:\n    def beta(self):\n        return 2\n")
    assert triage.fingerprint([("README.md", "1"), ("src/clawock/x.py", "5")], tmp_path) == "src/clawock/x.py::alpha"
    assert triage.fingerprint([("src/clawock/x.py", "9")], tmp_path) == "src/clawock/x.py::beta"
    assert triage.fingerprint([("src/clawock/x.py", "1")], tmp_path) == "src/clawock/x.py::<module>"
    js = tmp_path / "site/a.js"
    js.parent.mkdir()
    js.write_text("const x = 1\nexport function renderRow(r) {\n  return r\n}\nconst fmt = (v) => {\n  return v\n}\n")
    assert triage.fingerprint([("site/a.js", "3")], tmp_path) == "site/a.js::renderRow"
    assert triage.fingerprint([("site/a.js", "6")], tmp_path) == "site/a.js::fmt"
    now = time.time()
    index = [{"route": "issue", "fingerprint": "src/clawock/x.py::alpha", "area": "data", "number": 7, "ts": now - 100}]
    assert triage.cluster_target(index, "src/clawock/x.py::alpha", "data", {7}, now) == 7
    assert triage.cluster_target(index, "src/clawock/x.py::alpha", "data", set(), now) is None   # closed
    assert triage.cluster_target(index, "src/clawock/x.py::alpha", "risk", {7}, now) is None


def test_digest_flush_and_render_stay_under_githubs_body_cap():
    now = time.time()
    pending = [{"ts": now - 10, "title": f"[patrol] 小问题 {i}", "severity": "P3", "area": "docs", "kind": "drift",
                "lens": "docs", "body": "x" * 20000} for i in range(15)]
    assert triage.should_flush(pending, now)
    assert triage.should_flush(pending[:1], now)
    assert not triage.should_flush([], now)
    assert triage.should_flush([dict(pending[0], ts=now - 25 * 3600)], now)
    title, body, labels = triage.render_digest(pending, "2026-10-01")
    assert title.startswith("[patrol] ") and "15 条" in title
    assert len(body) < 65536 and body.count("- [ ] **小问题") == 15
    assert {"patrol", "patrol:digest", "severity:P3", "area:docs"} <= set(labels)


def test_taxonomy_covers_every_label_a_verdict_can_carry():
    lenses = triage.lenses_from_axes(TOOL / "axes.tsv")
    assert {"money", "peers", "recent", "manual"} <= set(lenses)
    tax = triage.label_taxonomy(lenses)
    for sev in triage.SEVERITIES:
        for area in triage.AREAS:
            for kind in triage.KINDS:
                assert set(triage.Verdict(sev, area, kind, "peers").labels()) <= set(tax)
    assert all(len(desc) <= 100 for _, desc in tax.values())   # GitHub's label description limit
    rotation = open(TOOL / "rotation").read()
    names = [w for line in rotation.splitlines() for w in line.split("#")[0].split()]
    assert set(names) <= set(lenses) and names.count("peers") == 1


def test_feedback_counts_only_labelled_noise(tmp_path, monkeypatch):
    monkeypatch.setattr(patrol_intel, "LOGDIR", tmp_path)
    now = time.time()
    iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 3600))
    issues = [{"number": n, "title": "[patrol] 面板某卡显示错", "state": "CLOSED", "stateReason": "NOT_PLANNED",
               "labels": [{"name": "area:dashboard"}, {"name": "kind:bug"}, {"name": "lens:render"}],
               "createdAt": iso, "closedAt": iso} for n in (1, 2, 3)]
    issues.append({"number": 4, "title": "[patrol] CI lane 漏了", "state": "CLOSED", "stateReason": "NOT_PLANNED",
                   "labels": [], "createdAt": iso, "closedAt": iso})
    saved = tmp_path / "issues.json"
    saved.write_text(json.dumps(issues))
    text, noisy = patrol_intel.brief("render", "", str(saved), now)
    assert noisy == [("dashboard", "bug")]
    assert "本范围（render）单独开 3 条" in text and "#4" in text


def test_feedback_is_a_rate_so_a_busy_category_is_not_silenced_by_three_rejections(tmp_path, monkeypatch):
    monkeypatch.setattr(patrol_intel, "LOGDIR", tmp_path)
    now = time.time()
    iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 3600))

    def issue(n, area, reason):
        return {"number": n, "title": "[patrol] x", "state": "CLOSED", "stateReason": reason,
                "labels": [{"name": f"area:{area}"}, {"name": "kind:bug"}], "createdAt": iso, "closedAt": iso}

    issues = ([issue(n, "data", "NOT_PLANNED") for n in range(1, 5)]            # 4 rejected
              + [issue(n, "data", "COMPLETED") for n in range(10, 32)]          # among 22 fixed
              + [issue(n, "dsh", "NOT_PLANNED") for n in range(40, 43)]         # 3 rejected
              + [issue(n, "dsh", "COMPLETED") for n in range(50, 53)])          # as many as were fixed
    saved = tmp_path / "issues.json"
    saved.write_text(json.dumps(issues))
    text, noisy = patrol_intel.brief("logic", "", str(saved), now)
    assert noisy == [("dsh", "bug")]
    assert "dsh/bug" in text and "data/bug" not in text.split("降权中")[1]


def test_round_yield_is_a_slash_free_field(tmp_path, monkeypatch):
    monkeypatch.setattr(patrol_intel, "LOGDIR", tmp_path)
    for row in ({"task": "t1", "route": "issue", "severity": "P1", "number": 2240},
                {"task": "t1", "route": "digest"}, {"task": "t1", "route": "digest"},
                {"task": "t1", "route": "comment", "number": 2100}, {"task": "t2", "route": "issue"}):
        triage.append_jsonl(tmp_path / "filed/index.jsonl", row)
    assert patrol_intel.round_yield("t1") == "P1#2240 +2 digest +1 comment"
    assert patrol_intel.round_yield("nobody") == ""


def _gate(tmp_path, draft_text, env_extra=None, name="a"):
    tmp_path = tmp_path / name
    wt = tmp_path / "wt"
    (wt / "src/clawock").mkdir(parents=True)
    (wt / "assets/data").mkdir(parents=True)
    (wt / "src/clawock/money.py").write_text("def total(rows):\n" + "    x = 1\n" * 30 + "    return x\n")
    (wt / "assets/data/dashboard.json").write_text('{"total": 3}')
    state = tmp_path / "state"
    (state / "filed").mkdir(parents=True)
    draft = state / "R1-x.md"
    draft.write_text(draft_text)
    env = {k: v for k, v in os.environ.items() if k != "CLAWOCK_WORKSPACE"}
    env.update({"PATROL_STATE": str(state), "PATROL_WORKTREE": str(wt), "GATE_DRY_RUN": "1",
                "AGENT_DISPATCH_TASK_ID": "patrol-money-20261001-010203", **(env_extra or {})})
    return subprocess.run([sys.executable, str(TOOL / "gate_issue.py"), str(draft)], env=env,
                          capture_output=True, text=True, timeout=120)


DRAFT = """# [patrol] 面板总市值少算一行：total() 只加第一条

## 现象
src/clawock/money.py:31 `return x` 只返回常数；assets/data/dashboard.json:1 今天是 3。

## 为什么是问题
调用链：publish → total()，面板印的总市值来自这里，今天的产物与持仓逐行相加不一致。

## 分级
严重度: {sev}
领域: data
类型: bug
关联: 无

## 用户能看到的差别
SURFACE: 面板
现在: 面板总市值印 3，少算了其余持仓
修完: 面板总市值等于持仓逐行相加

## 反证自查
全仓搜索: git grep -n 'def total' 命中 1 处 src/clawock/money.py
历史: git log -S total 显示 abc1234 引入，无修复
设计意图: 附近注释没有解释为什么只取常数
量化: 今天 1 个数字错，差 2 行
对照已关: 无同形态

## 建议修法
逐行相加，并加一条对照持仓的测试。

<!-- RED-CHECK
python3 -c "
import json
d = json.load(open('assets/data/dashboard.json'))
src = open('src/clawock/money.py').read()
print('total', d['total'])
assert d['total'] == 5, 'total is %s' % d['total']
"
-->
"""


def test_gate_dry_run_reports_triage_and_route(tmp_path):
    r = _gate(tmp_path, DRAFT.format(sev="P0"))
    assert r.returncode == 0, r.stderr
    assert "triage P0 area:data kind:bug lens:money → issue" in r.stderr
    assert "labels: patrol severity:P0 area:data kind:bug lens:money" in r.stderr
    r = _gate(tmp_path, DRAFT.format(sev="P3"), name="b")
    assert r.returncode == 0, r.stderr
    assert "triage P3 area:data kind:bug lens:money → candidate" in r.stderr
    r = _gate(tmp_path, DRAFT.format(sev="P3").replace("关联: 无\n", "关联: 无\n代价: 面板总市值每天少算两行，看盘的人按错的总数判断仓位\n"), name="c")
    assert r.returncode == 0, r.stderr
    assert "triage P3 area:data kind:bug lens:money → issue" in r.stderr


def test_gate_files_a_p3_that_states_its_cost_and_returns_one_that_does_not(tmp_path, monkeypatch):
    # A real (not dry) run, with a `gh` that records what it is asked: reads answer empty, any write fails.
    bin_dir, calls = tmp_path / "bin", tmp_path / "gh.calls"
    bin_dir.mkdir()
    (bin_dir / "gh").write_text(
        f"#!/bin/sh\necho \"$@\" >> {calls}\n"
        "case \"$1 $2\" in 'workflow run'|'issue create'|'issue comment'|'label create') exit 1;; esac\n"
        "case \"$*\" in *--json*) echo '[]';; esac\nexit 0\n")
    (bin_dir / "gh").chmod(0o755)
    env = {"GATE_DRY_RUN": "", "PATH": f"{bin_dir}:{os.environ['PATH']}"}
    r = _gate(tmp_path, DRAFT.format(sev="P3"), env_extra=env)
    assert r.returncode == 0, r.stderr
    assert "gate: CANDIDATE" in r.stdout and "代价" in r.stdout
    state = tmp_path / "a" / "state"
    rows = triage.read_jsonl(state / "filed" / "index.jsonl")
    assert [(row["route"], row["number"], row["severity"]) for row in rows] == [("candidate", None, "P3")]
    # The regression watch links a check to the issue it produced by these two fields.
    assert len(rows[0]["red_digest"]) == 64 and rows[0]["related"] == []
    # not kept under filed/: the same draft with the line added must not be its own duplicate
    assert not (state / "filed" / "R1-x.md").exists()
    asked = calls.read_text() if calls.exists() else ""
    assert "workflow run" not in asked and "issue create" not in asked and "issue comment" not in asked
    monkeypatch.setattr(patrol_intel, "LOGDIR", state)
    assert patrol_intel.round_yield("patrol-money-20261001-010203") == "+1 candidate"
    assert "另有 1 条 P3 因没写不修的代价退回候选" in patrol_intel.filing_line(time.time())
    # the same P3 with its cost goes on to be filed: the stub refuses, so the gate dies at create
    costed = DRAFT.format(sev="P3").replace("关联: 无\n", "关联: 无\n代价: 面板总市值每天少算两行，看盘的人按错的总数判断仓位\n")
    r = _gate(tmp_path, costed, name="c", env_extra=env)
    assert r.returncode != 0 and "workflow run" in calls.read_text()


def test_gate_refuses_a_feature_outside_the_peers_lens(tmp_path):
    r = _gate(tmp_path, DRAFT.format(sev="P2").replace("类型: bug", "类型: feature"))
    assert r.returncode == 2 and "只在 peers" in r.stderr


def test_regression_watch_reruns_old_checks_only_for_code_a_commit_touched(tmp_path, monkeypatch):
    wt, state = tmp_path / "wt", tmp_path / "state"
    (wt / "src").mkdir(parents=True)
    (wt / "tests").mkdir()
    git = lambda *a: subprocess.run(["git", "-C", str(wt), *a], check=True, capture_output=True)
    git("init", "-q", "-b", "master")
    (wt / "src/a.py").write_text("x = 1\n")
    (wt / "tests/test_a.py").write_text("y = 1\n")
    git("add", "-A")
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "one")
    git("update-ref", "refs/remotes/origin/master", "HEAD")
    (state / "filed").mkdir(parents=True)
    red = "<!-- RED-CHECK\npython3 -c \"assert open('src/a.py').read()\"\n-->\n"
    (state / "filed/R1-a.md").write_text("# [patrol] a\nsrc/a.py:1\n" + red)
    (state / "filed/R2-t.md").write_text("# [patrol] t\ntests/test_a.py:1\n" + red.replace("src/a.py", "tests/test_a.py"))
    (state / "filed/created.tsv").write_text(
        "1\tR1-a.md\t[patrol] a\thttps://github.com/KCNyu/clawock/issues/11\tpatrol-logic-20260901-000000\n"
        "1\tR2-t.md\t[patrol] t\thttps://github.com/KCNyu/clawock/issues/12\tpatrol-logic-20260901-000000\n")
    monkeypatch.setattr(patrol_intel, "LOGDIR", state)
    monkeypatch.setattr(patrol_intel, "WORK", wt)
    fixed = lambda n: {"number": n, "fixed": True, "closed": 1.0, "severity": "P1",
                       "state": "CLOSED", "noise": False, "title": "[patrol] x"}
    out, skipped = patrol_intel.regression_watch([fixed(11), fixed(12)], "2000-01-01 00:00:00",
                                                 patrol_intel.task_by_issue())
    assert len(out) == 1 and "#11" in out[0] and "src/a.py" in out[0], out
    assert not skipped
    script = (state / "regress/11.sh").read_text()
    assert script.startswith("#!/usr/bin/env bash") and "kind=red" in script
    assert "python3 -c" in script and "digest: sha256:" in script


def _regress_fixture(tmp_path):
    """A worktree whose src/a.py is touched, plus one filed draft for a fixed issue #11."""
    wt, state = tmp_path / "wt", tmp_path / "state"
    (wt / "src").mkdir(parents=True)
    (wt / "tests").mkdir()
    git = lambda *a: subprocess.run(["git", "-C", str(wt), *a], check=True, capture_output=True)
    git("init", "-q", "-b", "master")
    (wt / "src/a.py").write_text("x = 1\n")
    (wt / "tests/test_a.py").write_text("y = 1\n")
    git("add", "-A")
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "one")
    git("update-ref", "refs/remotes/origin/master", "HEAD")
    (state / "filed").mkdir(parents=True)
    (state / "filed/created.tsv").write_text(
        "1\tR1-a.md\t[patrol] a\thttps://github.com/KCNyu/clawock/issues/11\tpatrol-logic-20260901-000000\n")
    return wt, state


def _fixed(n=11):
    return {"number": n, "fixed": True, "closed": 1.0, "severity": "P1",
            "state": "CLOSED", "noise": False, "title": "[patrol] x"}


def _regression_issue(n=20, state="OPEN", noise=False):
    return {"number": n, "fixed": False, "closed": 2.0, "severity": "P1",
            "state": state, "noise": noise, "title": "[patrol] regression"}


def test_regression_watch_prefers_a_green_check(tmp_path, monkeypatch):
    wt, state = _regress_fixture(tmp_path)
    (state / "filed/R1-a.md").write_text(
        "# [patrol] a\nsrc/a.py:1\n\n"
        "<!-- RED-CHECK\npython3 -c \"assert open('src/a.py').read() == 'old'\"\n-->\n\n"
        "<!-- GREEN-CHECK\npython3 -c \"assert open('src/a.py').read().strip() == 'x = 1'\"\n-->\n")
    monkeypatch.setattr(patrol_intel, "LOGDIR", state)
    monkeypatch.setattr(patrol_intel, "WORK", wt)
    out, skipped = patrol_intel.regression_watch([_fixed()], "2000-01-01 00:00:00",
                                                 patrol_intel.task_by_issue())
    assert len(out) == 1 and "forward guard" in out[0] and not skipped
    script = (state / "regress/11.sh").read_text()
    assert "kind=green" in script and "x = 1" in script
    status = json.loads((state / "regress/state.json").read_text())
    assert status["checks"]["11"]["kind"] == "green"


def test_regression_watch_notes_a_frozen_repro_without_calling_it_a_regression(tmp_path, monkeypatch):
    wt, state = _regress_fixture(tmp_path)
    (state / "filed/R1-a.md").write_text(
        "# [patrol] a\nsrc/a.py:1\n\n<!-- RED-CHECK\n"
        "python3 -c \"assert '33%' not in open('memory/2026-10-21-pre-open.md').read()\"\n-->\n")
    monkeypatch.setattr(patrol_intel, "LOGDIR", state)
    monkeypatch.setattr(patrol_intel, "WORK", wt)
    out, _ = patrol_intel.regression_watch([_fixed()], "2000-01-01 00:00:00",
                                           patrol_intel.task_by_issue())
    assert len(out) == 1 and "红不等于代码回归" in out[0]


def test_regression_watch_tracks_then_suppresses_a_filed_regression(tmp_path, monkeypatch):
    wt, state = _regress_fixture(tmp_path)
    (state / "filed/R1-a.md").write_text(
        "# [patrol] a\nsrc/a.py:1\n\n<!-- RED-CHECK\n"
        "python3 -c \"assert open('src/a.py').read() == 'old'\"\n-->\n")
    monkeypatch.setattr(patrol_intel, "LOGDIR", state)
    monkeypatch.setattr(patrol_intel, "WORK", wt)
    rows = [_fixed(), _regression_issue(state="OPEN")]
    out, skipped = patrol_intel.regression_watch(rows, "2000-01-01 00:00:00", patrol_intel.task_by_issue())
    assert len(out) == 1 and not skipped
    # The gate recorded that #20 was filed for #11. While it is open, do not offer the check again.
    (state / "filed/index.jsonl").write_text(
        json.dumps({"ts": 3, "route": "issue", "number": 20, "related": [11]}) + "\n")
    out, skipped = patrol_intel.regression_watch(rows, "2000-01-01 00:00:00", patrol_intel.task_by_issue())
    assert not out and skipped == ["#11 已由 #20 跟踪（open）"]
    # Closed as not planned: the same check is now adjudicated and never offered again.
    rows = [_fixed(), _regression_issue(state="CLOSED", noise=True)]
    out, skipped = patrol_intel.regression_watch(rows, "2000-01-01 00:00:00", patrol_intel.task_by_issue())
    assert not out and "suppressed" in skipped[0] and "已按误报/不修关闭" in skipped[0]
    status = json.loads((state / "regress/state.json").read_text())
    assert status["checks"]["11"]["verdict"] == "suppressed"
    # reset is the only way back: the check is deliberately live again.
    patrol_intel.regress_verdict(11, "reset", now=99)
    out, _ = patrol_intel.regression_watch(rows, "2000-01-01 00:00:00", patrol_intel.task_by_issue())
    assert len(out) == 1


def test_regress_verdict_suppresses_and_reports(tmp_path, monkeypatch, capsys):
    wt, state = _regress_fixture(tmp_path)
    (state / "filed/R1-a.md").write_text(
        "# [patrol] a\nsrc/a.py:1\n\n<!-- RED-CHECK\n"
        "python3 -c \"assert open('src/a.py').read() == 'old'\"\n-->\n")
    monkeypatch.setattr(patrol_intel, "LOGDIR", state)
    monkeypatch.setattr(patrol_intel, "WORK", wt)
    patrol_intel.regress_verdict(11, "suppressed", linked=20, reason="历史正文不改写", now=100)
    printed = capsys.readouterr()
    assert "suppressed" in printed.out and "历史正文不改写" in printed.out
    patrol_intel.regress_status()
    assert "#11\tsuppressed\t#20" in capsys.readouterr().out


def test_gate_refuses_a_red_check_adjudicated_not_actionable(tmp_path):
    digest = hashlib.sha256(patrol_intel.RED_BLOCK.search(DRAFT).group(1).strip().encode()).hexdigest()
    state = tmp_path / "a" / "state"
    (state / "regress").mkdir(parents=True)
    (state / "regress/state.json").write_text(json.dumps({"version": 1, "checks": {"11": {
        "verdict": "suppressed", "red_digest": digest, "issue": 20, "reason": "历史正文不改写"}}}))
    r = _gate(tmp_path, DRAFT.format(sev="P0"))
    assert r.returncode == 2 and "已被裁定" in r.stderr and "regress-verdict 11 reset" in r.stderr


def test_gate_refuses_the_retired_repro_when_a_green_guard_replaced_it(tmp_path):
    red = patrol_intel.RED_BLOCK.search(DRAFT).group(1).strip()
    digest = hashlib.sha256(red.encode()).hexdigest()
    state = tmp_path / "a" / "state"
    (state / "regress").mkdir(parents=True)
    (state / "regress/state.json").write_text(json.dumps({"version": 1, "checks": {"11": {
        "kind": "green", "red_digest": digest,
        "digest": hashlib.sha256(b"forward guard").hexdigest(),
        "source": "filed/R1-x.md"}}}))
    r = _gate(tmp_path, DRAFT.format(sev="P0"))
    assert r.returncode == 2 and "已退役的原始复现" in r.stderr and "GREEN-CHECK" in r.stderr


def test_inference_guesses_p1_only_for_money_delivery_and_blind_gates():
    assert triage.infer("[patrol] 微信卡把已实现盈亏印成 $0", "简报")["severity"] == "P1"
    assert triage.infer("[patrol] 盘中 watchdog 对港股半日市失明，漏发不告警", "投递")["severity"] == "P1"
    assert triage.infer("[patrol] 面板 hover 底色没定义", "面板")["severity"] == "P2"
    assert triage.infer("[patrol] README 仍写 08:00", "站点静态页")["severity"] == "P3"


def test_gate_sanitizes_the_actual_filed_body_and_log(tmp_path):
    draft = DRAFT.format(sev="P2") + "\n参考 idea: example/project#42 @someone https://github.com/example/project/issues/42\n"
    r = _gate(tmp_path, draft)
    assert r.returncode == 0, r.stderr
    body = next((tmp_path / 'a' / 'state' / 'filed').glob('*.body')).read_text()
    assert 'example/project#42' not in body and '@someone' not in body
    assert 'github.com/example' not in body


def test_saved_check_validates_shell_decoded_python_payload():
    broken = '''python3 -c "
src = open('src/clawock/a.py').read()
assert "fx_path='.cache/fx_rate.json'" in src
"'''
    assert patrol_intel.check_syntax(broken)
    assert patrol_intel.check_syntax("python3 -c 'assert True'") is None
    assert patrol_intel.check_syntax("python3 - <<'PY'\nassert True\nPY\n") is None
    assert patrol_intel.check_syntax("echo 'unterminated")


def test_gate_rejects_python_syntax_error_without_traceback(tmp_path):
    draft = DRAFT.format(sev='P2')
    start = draft.index('<!-- RED-CHECK')
    draft = draft[:start] + '补充核验：' + '逐行对照公开账本与输入，确认并非舍入或窗口差异。' * 6 + '\n' + '''<!-- RED-CHECK
python3 -c "print('src/clawock/money.py'); if"
-->
'''
    result = _gate(tmp_path, draft)
    assert result.returncode != 0
    assert '解释阶段' in result.stdout + result.stderr


def test_broken_regression_is_not_emitted_until_its_digest_changes(tmp_path, monkeypatch):
    wt, state = _regress_fixture(tmp_path)
    draft = state / 'filed/R1-a.md'
    draft.write_text("# [patrol] a\nsrc/a.py:1\n<!-- RED-CHECK\npython3 -c 'if'\n-->\n")
    monkeypatch.setattr(patrol_intel, 'LOGDIR', state)
    monkeypatch.setattr(patrol_intel, 'WORK', wt)
    for _ in range(2):
        out, skipped = patrol_intel.regression_watch([_fixed()], '2000-01-01 00:00:00',
                                                    patrol_intel.task_by_issue())
        assert out == []
        assert skipped
        assert not (state / 'regress/11.sh').exists()
        assert json.loads((state / 'regress/state.json').read_text())['checks']['11']['verdict'] == 'broken'
    draft.write_text("# [patrol] a\nsrc/a.py:1\n<!-- RED-CHECK\npython3 -c 'assert True'\n-->\n")
    out, _ = patrol_intel.regression_watch([_fixed()], '2000-01-01 00:00:00',
                                         patrol_intel.task_by_issue())
    assert out and (state / 'regress/11.sh').exists()


def test_python_launcher_rejections_are_not_red_criteria(tmp_path):
    for command in ('python3 -m clawock_missing_module_3558',
                    'python3 /nonexistent/clawock_missing_3558.py',
                    'python3 --clawock-invalid-option'):
        draft = DRAFT.format(sev='P2')
        start = draft.index('<!-- RED-CHECK')
        draft = draft[:start] + '补充核验：' + '逐行对照公开账本与输入，确认并非舍入或窗口差异。' * 6
        draft += '\n<!-- RED-CHECK\n' + command + '\n-->\n'
        result = _gate(tmp_path, draft, name=command.split()[-1].replace('/', '_'))
        assert result.returncode != 0
        assert '解释阶段' in result.stdout + result.stderr


def test_static_python_options_are_not_confused_with_script_arguments():
    for command in ("python3 -u -c 'if'", "python3 -B -c 'if'", "python3.11 -c 'if'",
                    "/usr/bin/python3 -X dev -W error -c 'if'"):
        assert patrol_intel.check_syntax(command), command
    for command in ("python3 script.py -c 'if'", "python3 -m module -c 'if'",
                    "python3.11 -u -c 'assert True'"):
        assert patrol_intel.check_syntax(command) is None, command


def test_missing_recent_cursor_surfaces_unreviewed_gap_before_history_lookup(tmp_path, monkeypatch):
    monkeypatch.setattr(patrol_intel, "LOGDIR", tmp_path)
    (tmp_path / "rounds.tsv").write_text(
        "end\tR1\trecent\tpatrol-recent-20261208-111603\tok/DONE/P1#1\t242s\n"
        "end\tR2\trecent\tpatrol-recent-20261229-111603\tyielded:ok/DONE\t30s\n"
        "end\tR3\trecent\tpatrol-recent-20261230-111603\tfailed\t30s\n")
    since = "2026-12-28 12:26:00"
    assert not patrol_intel.recent_gap("2026-12-07 00:00:00")
    assert not (tmp_path / "recent-backlog.tsv").exists()
    text, _ = patrol_intel.brief("recent", since, tmp_path / "missing")
    assert "2026-12-08 11:16:03 至 " + since in text
    assert "待核历史区间" not in patrol_intel.brief("money", since, tmp_path / "missing")[0]
    assert not (tmp_path / "recent-since").exists()
    assert (tmp_path / "recent-backlog.tsv").exists()
    # Writing recent-since after a normal recent round must NOT erase the persisted backlog.
    (tmp_path / "recent-since").write_text("2026-12-31 13:29:11\n")
    assert "2026-12-08 11:16:03 至 " + since in patrol_intel.recent_gap("2026-12-31 13:29:11")
    # Advancing shrinks the pending window; advancing to/past end or clearing removes it.
    matched, rows = patrol_intel.recent_backlog_advance("2026-12-08 11:16:03", since, "2026-12-18 00:00:00")
    assert matched and rows == [("2026-12-18 00:00:00", since, "missing recent-since")]
    assert "2026-12-18 00:00:00 至 " + since in patrol_intel.recent_gap("2026-12-31 13:29:11")
    assert patrol_intel.recent_backlog_clear("2026-12-18 00:00:00", since) == 1
    assert not patrol_intel.recent_gap("2026-12-31 13:29:11")


@pytest.mark.parametrize("target", [None, 42])
def test_publish_round_trip_through_workflow(tmp_path, monkeypatch, target):
    """Feed the host envelope to the real non-smoke step and poll its actual post."""
    import runpy

    import yaml

    import filing

    workflow = yaml.safe_load((ROOT / ".github/workflows/patrol-publish.yml").read_text())
    step = next(s for s in workflow["jobs"]["publish"]["steps"] if s.get("shell") == "python")
    script = tmp_path / "publish.py"
    script.write_text(step["run"])
    event = tmp_path / "event.json"
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event))
    monkeypatch.setenv("GITHUB_RUN_ID", "123")
    monkeypatch.setattr(filing, "LOGDIR", tmp_path)
    monkeypatch.delenv("PATROL_PUBLISHER", raising=False)
    monkeypatch.setattr(filing.time, "sleep", lambda _: None)
    path = tmp_path / "finding"
    path.write_text('中文 "quoted"\n<!-- patrol-gate: passed test -->')
    endpoint = "repos/KCNyu/clawock/issues" + ("/42/comments" if target else "")
    posts = []
    polls = []

    def api(args, *, input):
        if input is None:
            assert target and args == ["gh", "api", "repos/KCNyu/clawock/issues/42"]
            return b'{"state":"open"}'
        assert args == ["gh", "api", endpoint, "-X", "POST", "--input", "-"]
        post = json.loads(input)
        assert post["body"].startswith(path.read_text() + "\n")
        if target is None:
            assert post["title"] == "[patrol] test" and post["labels"] == ["patrol"]
        posts.append(dict(post, user={"login": "github-actions[bot]"}, html_url="verified"))
        return json.dumps(posts[-1]).encode()

    def run(args, **kwargs):
        if args[1] == "workflow":
            assert args[2:4] == ["run", "patrol-publish.yml"] and "--json" in args
            event.write_text(json.dumps({"inputs": json.loads(kwargs["input"])}))
            runpy.run_path(str(script))
            return subprocess.CompletedProcess(args, 0, "")
        assert args[1] == "api" and args[2].split("?")[0] == endpoint
        polls.append(args)
        assert len(polls) == 1, "workflow output did not satisfy the host receipt check"
        rows = [posts] if "--slurp" in args else posts
        return subprocess.CompletedProcess(args, 0, json.dumps(rows))

    monkeypatch.setattr(subprocess, "check_output", api)
    monkeypatch.setattr(subprocess, "run", run)
    assert filing.publish(path, title="[patrol] test", labels=("patrol",), target=target) == "verified"
    assert len(posts) == 1


def test_publish_requires_bot_and_matching_receipt(tmp_path, monkeypatch):
    import filing

    monkeypatch.setattr(filing, "LOGDIR", tmp_path)
    path = tmp_path / "finding"
    path.write_text("中文\n<!-- patrol-gate: passed test -->")
    calls = []

    def run(args, **kwargs):
        calls.append(args)
        if args[1] == "workflow":
            payload = json.loads(json.loads(kwargs["input"])["payload"])
            assert payload["body"] == path.read_text() and payload["target"] == 42
            run.marker = f"<!-- patrol-id: {payload['receipt']} -->"
            return subprocess.CompletedProcess(args, 0, "")
        assert "/issues/42/comments?since=" in args[2]
        assert "sort=" not in args[2] and "direction=" not in args[2]
        assert "--paginate" in args and "--slurp" in args
        # Simulate >100 comments across two slurped pages; matching bot comment is on page 2.
        page1 = [{"user": {"login": "owner"}, "body": "old", "html_url": f"old-{i}"} for i in range(100)]
        page2 = [{"user": {"login": author}, "body": marker, "html_url": url}
                 for author, marker, url in [("owner", run.marker, "wrong"),
                                             ("github-actions[bot]", "old", "stale"),
                                             ("github-actions[bot]", run.marker, "verified")]]
        return subprocess.CompletedProcess(args, 0, json.dumps([page1, page2]))

    monkeypatch.delenv("PATROL_PUBLISHER", raising=False)
    monkeypatch.setattr(filing.subprocess, "run", run)
    monkeypatch.setattr(filing.time, "sleep", lambda _: None)
    assert filing.publish(path, target=42) == "verified"
    assert len(calls) == 2
    assert not list((tmp_path / "filed" / "pending").glob("*.json"))


def test_publish_new_issue_target_none_and_utf8_byte_limit(tmp_path, monkeypatch):
    import filing

    monkeypatch.setattr(filing, "LOGDIR", tmp_path)
    monkeypatch.delenv("PATROL_PUBLISHER", raising=False)
    path = tmp_path / "finding"
    path.write_text("中文发现\n<!-- patrol-gate: passed test -->")
    calls = []

    def run(args, **kwargs):
        calls.append(args)
        if args[1] == "workflow":
            payload = json.loads(json.loads(kwargs["input"])["payload"])
            assert payload["title"] == "[patrol] test"
            assert payload["labels"] == ["patrol", "severity:P2"]
            assert payload["target"] is None
            run.marker = f"<!-- patrol-id: {payload['receipt']} -->"
            return subprocess.CompletedProcess(args, 0, "")
        assert "/issues?state=all&since=" in args[2]
        rows = [
            {"user": {"login": "github-actions[bot]"}, "pull_request": {}, "body": run.marker, "html_url": "pr"},
            {"user": {"login": "github-actions[bot]"}, "body": run.marker, "html_url": "https://example/issues/99"},
        ]
        return subprocess.CompletedProcess(args, 0, json.dumps(rows))

    monkeypatch.setattr(filing.subprocess, "run", run)
    monkeypatch.setattr(filing.time, "sleep", lambda _: None)
    assert filing.publish(path, title="[patrol] test", labels=("patrol", "severity:P2")) == "https://example/issues/99"
    assert len(calls) == 2

    # 21,000 Chinese chars is < 65,000 Python chars, but > 60,000 UTF-8 bytes -> must reject before dispatch.
    big = tmp_path / "big"
    big.write_text("中" * 21000 + "\n<!-- patrol-gate: passed test -->", encoding="utf-8")
    with pytest.raises(RuntimeError, match="too large"):
        filing.publish(big, title="[patrol] big", labels=("patrol",))
    assert len(calls) == 2


def test_publish_personal_mode_ensures_labels_and_falls_back_bare(tmp_path, monkeypatch):
    import filing

    monkeypatch.setattr(filing, "LOGDIR", tmp_path)
    monkeypatch.setenv("PATROL_PUBLISHER", "personal")
    path = tmp_path / "finding"
    path.write_text("内容\n<!-- patrol-gate: passed test -->")
    ensured = []
    monkeypatch.setattr(filing, "ensure_labels", lambda labs: ensured.append(list(labs)))
    gh_calls = []

    def fake_gh(*args, **kwargs):
        gh_calls.append(args)
        if "--label" in args:
            return subprocess.CompletedProcess(["gh", *args], 1, "", "label error")
        return subprocess.CompletedProcess(["gh", *args], 0, "https://github.com/KCNyu/clawock/issues/777\n", "")

    monkeypatch.setattr(filing, "gh", fake_gh)
    url = filing.publish(path, title="[patrol] fallback", labels=("patrol", "area:ops"))
    assert url == "https://github.com/KCNyu/clawock/issues/777"
    assert ensured == [["patrol", "area:ops"]]
    assert len(gh_calls) == 2 and "--label" in gh_calls[0] and "--label" not in gh_calls[1]


def test_publish_pending_guard_blocks_duplicate_dispatch_and_recovers_late_receipt(tmp_path, monkeypatch):
    import filing

    monkeypatch.setattr(filing, "LOGDIR", tmp_path)
    monkeypatch.delenv("PATROL_PUBLISHER", raising=False)
    path = tmp_path / "finding"
    path.write_text("内容\n<!-- patrol-gate: passed test -->")
    dispatches = 0
    late_rows = []
    t = [0.0]

    def fake_monotonic():
        t[0] += 60.0
        return t[0]

    def run(args, **kwargs):
        nonlocal dispatches
        if args[1] == "workflow":
            dispatches += 1
            payload = json.loads(json.loads(kwargs["input"])["payload"])
            run.marker = f"<!-- patrol-id: {payload['receipt']} -->"
            return subprocess.CompletedProcess(args, 0, "")
        assert "/issues?state=all&since=" in args[2] and "per_page=100" in args[2]
        assert "--paginate" in args and "--slurp" in args
        return subprocess.CompletedProcess(args, 0, json.dumps([[{}] * 100, late_rows]))

    monkeypatch.setattr(filing.subprocess, "run", run)
    monkeypatch.setattr(filing.time, "sleep", lambda _: None)
    monkeypatch.setattr(filing.time, "monotonic", fake_monotonic)

    with pytest.raises(RuntimeError, match="bot publication unconfirmed"):
        filing.publish(path, title="[patrol] slow", labels=("patrol",))
    assert dispatches == 1

    # Retry while still unconfirmed: must NOT redispatch.
    with pytest.raises(RuntimeError, match="previous bot publication unconfirmed"):
        filing.publish(path, title="[patrol] slow", labels=("patrol",))
    assert dispatches == 1

    # Once the delayed Actions run lands, retry recovers URL using the saved receipt and clears the guard.
    late_rows.append({"user": {"login": "github-actions[bot]"}, "body": run.marker, "html_url": "https://example/issues/88"})
    assert filing.publish(path, title="[patrol] slow", labels=("patrol",)) == "https://example/issues/88"
    assert dispatches == 1
    assert not list((tmp_path / "filed" / "pending").glob("*.json"))


def test_digest_does_not_redispatch_after_timeout(tmp_path, monkeypatch):
    import filing

    pending = tmp_path / "digest/pending.jsonl"
    pending.parent.mkdir()
    pending.write_text("{}\n")
    monkeypatch.setattr(filing, "LOGDIR", tmp_path)
    monkeypatch.setattr(filing, "DIGEST_PENDING", pending)
    monkeypatch.setattr(triage, "render_digest", lambda *_: ("[patrol] digest", "body", []))
    attempts = []

    def timeout(*args, **kwargs):
        attempts.append(args)
        raise RuntimeError("receipt missing")

    monkeypatch.setattr(filing, "publish", timeout)
    filing.flush_digest(force=True)
    filing.flush_digest(force=True)
    assert pending.exists() and len(attempts) == 1


def test_digest_clears_guard_on_deterministic_pre_dispatch_failure(tmp_path, monkeypatch):
    import filing

    pending = tmp_path / "digest/pending.jsonl"
    pending.parent.mkdir()
    pending.write_text("{}\n")
    monkeypatch.setattr(filing, "LOGDIR", tmp_path)
    monkeypatch.setattr(filing, "DIGEST_PENDING", pending)
    monkeypatch.setattr(triage, "render_digest", lambda *_: ("[patrol] digest", "body", []))
    attempts = []

    def too_large(*args, **kwargs):
        attempts.append("publish")
        raise RuntimeError("patrol workflow input too large")

    monkeypatch.setattr(filing, "publish", too_large)
    assert filing.flush_digest(force=True) is None
    guard = pending.with_suffix(".publishing")
    assert not guard.exists()
    assert filing.flush_digest(force=True) is None
    assert attempts == ["publish", "publish"]
    assert pending.exists() and not guard.exists()

    # Real publish() with invalid PATROL_PUBLISHER also clears the guard and stays retryable.
    monkeypatch.undo()
    monkeypatch.setattr(filing, "LOGDIR", tmp_path)
    monkeypatch.setattr(filing, "DIGEST_PENDING", pending)
    monkeypatch.setattr(triage, "render_digest", lambda *_: ("[patrol] digest", "body", []))
    monkeypatch.setenv("PATROL_PUBLISHER", "bogus-mode")
    assert filing.flush_digest(force=True) is None
    assert not guard.exists()
    assert pending.exists()


def test_review_batches_require_complete_evidence_and_survive_adoption(tmp_path, monkeypatch):
    monkeypatch.setattr(patrol_intel, "LOGDIR", tmp_path)
    monkeypatch.setattr(patrol_intel, "WORK", tmp_path)
    git = lambda *args: subprocess.check_output(
        ["git", "-c", "user.name=test", "-c", "user.email=test@example.org", *args], cwd=tmp_path, text=True)
    git("init", "-q")
    for key in ("GIT_AUTHOR_DATE", "GIT_COMMITTER_DATE"):
        monkeypatch.setenv(key, "2026-12-12T10:10:10+0800")
    for n in range(7):
        (tmp_path / "file").write_text(str(n))
        git("add", "file")
        git("commit", "-qm", str(n))
    start, end = "2026-12-08 11:19:07", "2026-12-28 13:29:11"
    patrol_intel.recent_backlog_add(start, end)
    (tmp_path / "recent-since").write_text(end)
    manifest = patrol_intel.batch_path(start, end)
    shas = git("rev-list", "--reverse", "HEAD").splitlines()
    for n, outcome in enumerate(["ok/DONE", "yielded:ok/DONE", "ok/DONE", "ok/DONE", "ok/DONE"]):
        prompt = patrol_intel.plan_review(n, end)
        batch = shas if n == 0 else shas[:5] if n < 4 else shas[5:]
        assert all(sha in prompt for sha in batch)
        task = tmp_path / f"task-{n}"
        task.mkdir()
        evidence = ''.join(f"REVIEW {sha} file verified change {i}\n" for i, sha in enumerate(batch))
        if n == 0:
            evidence = evidence.replace("REVIEW", "SAMPLE", 1)
        if n == 2:
            evidence = evidence.replace(" file ", " wrong ", 1)
        (task / "runner-summary.txt").write_text(evidence)
        for _ in range(2):
            assert patrol_intel.settle_review(n, task, outcome) == (n >= 3)
            review = json.loads(manifest.read_text())
            assert list(review["receipts"]) == shas[:(0 if n < 3 else 5 if n == 3 else 7)]
            assert len(review["rounds"]) == n + 1
            assert bool(patrol_intel.load_recent_backlog()) == (n < 4)
            assert ("WARNING" in patrol_intel.review_status(review)) == (n == 2)


def test_lessons_queue_survives_window_and_recognizes_reviewed_fixes(tmp_path, monkeypatch):
    monkeypatch.setattr(patrol_intel, "LOGDIR", tmp_path)
    fixed = {4572, 4573, 4574, 4581, 4585, 4586, 4587, 4589, 4590, 4591, 4592, 4593}
    tasks = fixed | {500001, 500002}
    rows = [dict(number=n, fixed=n != 500002, digest=False, closed=1800000000) for n in tasks | {500003}]
    assert patrol_intel.pending_lessons(rows, tasks) == [500001]
    assert patrol_intel.pending_lessons([], tasks) == [500001]
    assert not patrol_intel.pending_lessons([dict(number=500001, fixed=False)], tasks)


def test_review_plan_checks_only_its_own_first_parent_history(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    monkeypatch.setattr(patrol_intel, "WORK", repo)
    monkeypatch.setattr(patrol_intel, "LOGDIR", tmp_path)
    monkeypatch.setenv("GIT_AUTHOR_DATE", "2026-12-12T10:00:00+0800")
    monkeypatch.setenv("GIT_COMMITTER_DATE", "2026-12-12T10:00:00+0800")

    def git(*args):
        return subprocess.check_output(
            ["git", "-c", "user.name=test", "-c", "user.email=test@example.org", *args],
            cwd=repo, text=True).strip()

    git("init", "-q", "-b", "master")
    git("commit", "--allow-empty", "-qm", "root")
    git("checkout", "-qb", "unrelated")
    git("commit", "--allow-empty", "-qm", "side")
    side = git("rev-parse", "HEAD")
    git("checkout", "-q", "master")
    git("commit", "--allow-empty", "-qm", "main")
    head = git("rev-parse", "HEAD")
    shallow = repo / ".git/shallow"
    start, end = "2026-12-08 00:00:00", "2026-12-13 00:00:00"
    patrol_intel.recent_backlog_add(start, end)
    shallow.write_text(head + "\n")
    with pytest.raises(ValueError, match="truncated first-parent"):
        patrol_intel.plan_review(1, end)
    assert not patrol_intel.batch_path(start, end).exists()
    assert not (tmp_path / "recent-plan-1.json").exists()
    shallow.write_text(side + "\n")
    assert git("rev-parse", "--is-shallow-repository") == "true"
    assert head in patrol_intel.plan_review(1, end)
    assert json.loads((tmp_path / "recent-plan-1.json").read_text())["batch"] == [git("rev-parse", "HEAD^"), head]


def test_review_batch_budget(monkeypatch):
    review = dict(commits=list("abcdefghi"), receipts={})
    for cost, expected in [("100\t50", 8), ("200\t50", 6), ("-\t-", 5), ("500\t0", 5)]:
        monkeypatch.setattr(patrol_intel, "review_git", lambda *args, row=cost: [row + "\tfile"])
        assert patrol_intel.review_batch(review) == review["commits"][:expected]
