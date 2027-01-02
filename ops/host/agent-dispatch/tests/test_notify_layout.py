"""Tests for mobile-friendly agent-dispatch notification formatting and priority clipping."""
import json
import os
import re
import shlex
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "run-agent.sh"


def _extract_fn(name: str) -> str:
    text = RUNNER.read_text()
    m = re.search(rf"^{name}\(\)\s*\{{.*?\n\}}", text, re.M | re.S)
    if not m:
        raise AssertionError(f"function {name} not found in {RUNNER}")
    return m.group(0)


def _run_fn(fn_names, script: str, *, stdin: str = "", env=None) -> str:
    defs = "\n\n".join(_extract_fn(n) for n in fn_names)
    full = f"set -euo pipefail\n{defs}\n{script}\n"
    proc = subprocess.run(
        ["bash", "-c", full],
        input=stdin,
        text=True,
        capture_output=True,
        env=env,
        timeout=15,
    )
    if proc.returncode != 0:
        raise AssertionError(f"bash failed ({proc.returncode}): {proc.stderr}")
    return proc.stdout


class NotifyHelperTests(unittest.TestCase):
    def test_compact_quota_variants(self):
        cases = [
            (
                self._quota_doc(
                    "codex",
                    windows=[
                        self._win("5h", 20, "今天 21:00", 100),
                        self._win("周", 40, "9/20 周日 20:00", 200),
                    ],
                ),
                "额度 5h 20%（今天 21:00 重置） / 周 40%（9/20 周日 20:00 重置）",
            ),
            (
                self._quota_doc(
                    "claude",
                    windows=[
                        self._win("5h", 100, "今天 20:44", 100),
                        self._win("周", 86, "12/25 周五 12:08", 200),
                    ],
                    reason_code="windows_exhausted",
                    reason="5h额度已用尽，今天 20:44 恢复（登录正常，不用重新登录）",
                    recovery_at="今天 20:44",
                    recovery_at_ms=100,
                ),
                "额度 5h 100%⚠（今天 20:44 重置） / 周 86%⚠（12/25 周五 12:08 重置）"
                " · 5h额度已用尽，今天 20:44 恢复（登录正常，不用重新登录）",
            ),
            (
                self._quota_doc(
                    "codex",
                    windows=[
                        self._win("5h", 90, "明天 01:45", 100),
                        self._win("周", 100, "12/25 周五 12:08", 200),
                    ],
                    reason_code="windows_exhausted",
                    reason="周额度已用尽，12/25 周五 12:08 恢复（登录正常，不用重新登录）",
                    recovery_at="12/25 周五 12:08",
                    recovery_at_ms=200,
                ),
                "额度 5h 90%⚠（明天 01:45 重置） / 周 100%⚠（12/25 周五 12:08 重置）"
                " · 周额度已用尽，12/25 周五 12:08 恢复（登录正常，不用重新登录）",
            ),
            (
                self._quota_doc(
                    "agy",
                    windows=[
                        {**self._win("Gemini 5h", 25, "今天 21:39", 100), "group": "gemini"},
                        {**self._win("Gemini 周", 8, "今天 15:50", 200), "group": "gemini"},
                        {**self._win("3P 5h", 0, None, None), "group": "3p"},
                        {**self._win("3P 周", 100, "12/24 周四 03:08", 400), "group": "3p"},
                    ],
                    reason_code="windows_exhausted",
                    reason="3P 周额度已用尽，12/24 周四 03:08 恢复",
                    recovery_at="12/24 周四 03:08",
                    recovery_at_ms=400,
                ),
                "额度 Gemini 5h 25%（今天 21:39 重置） / Gemini 周 8%（今天 15:50 重置）"
                " / 3P 5h 0% / 3P 周 100%⚠（12/24 周四 03:08 重置）"
                " · 3P 周额度已用尽，12/24 周四 03:08 恢复",
            ),
            (
                self._quota_doc(
                    "dsh",
                    kind="balance",
                    balance={
                        "currency": "CNY", "symbol": "¥", "total": "92.88",
                        "granted": "0.00", "topped_up": "92.88", "available": True,
                    },
                ),
                "额度 余额 ¥92.88 · 赠金 ¥0.00 · 充值 ¥92.88",
            ),
            (
                self._quota_doc(
                    "dsh",
                    kind="balance",
                    balance={
                        "currency": "CNY", "symbol": "¥", "total": "0.00",
                        "granted": "0.00", "topped_up": "0.00", "available": False,
                    },
                    reason_code="balance_insufficient",
                    reason="官方接口判定余额不足",
                ),
                "额度 余额 ¥0.00 · 赠金 ¥0.00 · 充值 ¥0.00 · 官方接口判定余额不足",
            ),
            (
                self._quota_doc(
                    "claude",
                    ok=False,
                    status="failed",
                    reason_code="read_failed",
                    reason="读取失败（没有余额读数）",
                    read_error={
                        "code": "read_failed",
                        "message": "读取失败（没有余额读数）",
                        "raw": "没有余额读数",
                    },
                ),
                "额度 读取失败（没有余额读数）",
            ),
            (
                self._quota_doc(
                    "codex",
                    windows=[
                        self._win("5h", 20, "今天 21:00", 100),
                        self._win("周", 40, "9/20 周日 20:00", 200),
                    ],
                    ok=False,
                    status="stale",
                    stale_minutes=3,
                    read_error={"code": "read_failed", "message": "读取失败（请求过于频繁）"},
                ),
                "额度 5h 20%（今天 21:00 重置） / 周 40%（9/20 周日 20:00 重置）"
                "（3 分钟前的读数；刚才没读到，额度读不到不代表任务异常）",
            ),
            ("", ""),
            ("not-json", "额度 未读到（超时或读取脚本失败）"),
        ]
        defs = _extract_fn("compact_quota")
        for raw, expected in cases:
            with self.subTest(raw=raw[:80]):
                proc = subprocess.run(
                    ["bash", "-c", f"set -euo pipefail\n{defs}\ncompact_quota \"$1\"", "_", raw],
                    text=True,
                    capture_output=True,
                    timeout=10,
                )
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(proc.stdout, expected)

    @staticmethod
    def _win(label, used_pct, reset_at=None, reset_at_ms=None, warning=None, exhausted=None):
        return {
            "label": label,
            "used_pct": used_pct,
            "remaining_pct": None if used_pct is None else 100 - used_pct,
            "warning": (used_pct is not None and used_pct >= 80) if warning is None else warning,
            "reset_at": reset_at,
            "reset_at_ms": reset_at_ms,
            "exhausted": (used_pct is not None and used_pct >= 100) if exhausted is None else exhausted,
        }

    @staticmethod
    def _quota_doc(agent, *, kind=None, windows=(), balance=None, ok=True, status="fresh",
                   reason_code=None, reason=None, read_error=None, stale_minutes=None,
                   recovery_at=None, recovery_at_ms=None):
        if kind is None:
            kind = "balance" if agent == "dsh" else "quota"
        exhausted = [w["label"] for w in windows if w.get("exhausted")]
        if kind == "balance" and balance is not None and balance.get("available") is False:
            exhausted_flag = True
        else:
            exhausted_flag = bool(exhausted)
        return json.dumps({
            "schema": 1,
            "agent": agent,
            "kind": kind,
            "status": status,
            "ok": ok,
            "threshold": 20,
            "windows": list(windows),
            "balance": balance,
            "exhausted": exhausted_flag,
            "exhausted_windows": exhausted,
            "recovery_at": recovery_at,
            "recovery_at_ms": recovery_at_ms,
            "reason_code": reason_code,
            "reason": reason,
            "read_error": read_error,
            "stale_minutes": stale_minutes,
        }, ensure_ascii=False)

    def test_quota_recovery_stamp_variants(self):
        cases = [
            (
                self._quota_doc(
                    "codex",
                    windows=[
                        self._win("5h", 90, "明天 01:45", 100),
                        self._win("周", 100, "12/25 周五 12:08", 200),
                    ],
                    reason_code="windows_exhausted",
                    reason="周额度已用尽，12/25 周五 12:08 恢复（登录正常，不用重新登录）",
                    recovery_at="12/25 周五 12:08",
                    recovery_at_ms=200,
                ),
                "12/25 周五 12:08",
            ),
            (
                self._quota_doc(
                    "codex",
                    windows=[
                        self._win("5h", 100, "今天 20:44", 100),
                        self._win("周", 86, "12/25 周五 12:08", 900),
                    ],
                    reason_code="windows_exhausted",
                    reason="5h额度已用尽，今天 20:44 恢复（登录正常，不用重新登录）",
                ),
                "今天 20:44",
            ),
            (
                self._quota_doc(
                    "codex",
                    windows=[
                        self._win("5h", 100, "今天 20:44", 100),
                        self._win("周", 100, "12/25 周五 12:08", 900),
                    ],
                    reason_code="windows_exhausted",
                ),
                "12/25 周五 12:08",
            ),
            (
                self._quota_doc(
                    "codex",
                    windows=[
                        self._win("5h", 20, "今天 21:00", 100),
                        self._win("周", 40, "9/20 周日 20:00", 200),
                    ],
                ),
                "",
            ),
            (
                self._quota_doc(
                    "agy",
                    windows=[
                        {**self._win("Gemini 5h", 0, "今天 21:00", 100), "group": "gemini"},
                        {**self._win("Gemini 周", 0, "12/20 周日 16:41", 200), "group": "gemini"},
                        {**self._win("3P 5h", 0, None, None), "group": "3p"},
                        {**self._win("3P 周", 100, "12/24 周四 03:08", 900), "group": "3p"},
                    ],
                    reason_code="windows_exhausted",
                    recovery_at="12/24 周四 03:08",
                    recovery_at_ms=900,
                ),
                "12/24 周四 03:08",
            ),
            (
                self._quota_doc(
                    "dsh",
                    kind="balance",
                    balance={
                        "currency": "CNY", "symbol": "¥", "total": "92.88",
                        "granted": "0.00", "topped_up": "92.88", "available": True,
                    },
                ),
                "",
            ),
            (
                self._quota_doc(
                    "claude",
                    ok=False,
                    status="failed",
                    reason_code="read_failed",
                    reason="读取失败（请求过于频繁）",
                    read_error={"code": "read_failed", "message": "读取失败（请求过于频繁）"},
                ),
                "",
            ),
            ("", ""),
            ("not-json", ""),
        ]
        defs = _extract_fn("quota_recovery_stamp")
        for raw, expected in cases:
            with self.subTest(raw=raw[:80]):
                proc = subprocess.run(
                    ["bash", "-c", f"set -euo pipefail\n{defs}\nquota_recovery_stamp \"$1\"", "_", raw],
                    text=True,
                    capture_output=True,
                    timeout=10,
                )
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(proc.stdout, expected)

    def test_compact_cost_variants(self):
        cases = [
            ("0.26", "1", "约 $0.26"),
            ("0.00", "1", "约 $0.00"),
            ("0.26", "", "约 $0.26(上次)"),
            ("free", "1", "免费"),
            ("", "1", ""),
        ]
        for cost, read_ok, expected in cases:
            with self.subTest(cost=cost, read_ok=read_ok):
                out = _run_fn(
                    ["compact_cost"],
                    f'COST_USD={cost!r}; compact_cost {read_ok!r}',
                )
                self.assertEqual(out, expected)

    def test_mcode_reset_epoch_and_quota_line(self):
        future_ms = (int(time.time()) + 3600) * 1000
        past_ms = (int(time.time()) - 60) * 1000
        exhausted_win = [self._win("5h", 100, "今天 20:00", future_ms)]
        fresh_exhausted = self._quota_doc(
            "mcode",
            status="fresh",
            windows=exhausted_win,
            reason_code="windows_exhausted",
            reason="5h额度已用尽，今天 20:00 恢复",
            recovery_at="今天 20:00",
            recovery_at_ms=future_ms,
        )
        stale_exhausted = self._quota_doc(
            "mcode",
            ok=False,
            status="stale",
            windows=exhausted_win,
            recovery_at="今天 20:00",
            recovery_at_ms=future_ms,
        )
        fresh_ok = self._quota_doc(
            "mcode",
            status="fresh",
            windows=[self._win("5h", 40, "今天 20:00", future_ms)],
            recovery_at_ms=future_ms,
        )
        fresh_past = self._quota_doc(
            "mcode",
            status="fresh",
            windows=[self._win("5h", 100, "今天 10:00", past_ms)],
            recovery_at_ms=past_ms,
        )
        defs = _extract_fn("mcode_reset_epoch")

        with tempfile.TemporaryDirectory() as tmp:
            qcmd = Path(tmp) / "fake-mcode-quota"
            for label, model, payload, expect_rc, expect_out in [
                ("fresh-exhausted-future", "minimax/MiniMax-M3.1-Flash", fresh_exhausted, 0, str(future_ms // 1000)),
                ("stale-rejected", "minimax/MiniMax-M3.1-Flash", stale_exhausted, 1, ""),
                ("not-exhausted-rejected", "minimax/MiniMax-M3.1-Flash", fresh_ok, 1, ""),
                ("past-reset-rejected", "minimax/MiniMax-M3.1-Flash", fresh_past, 1, ""),
                ("non-minimax-rejected", "openai/gpt-6-luna", fresh_exhausted, 1, ""),
            ]:
                with self.subTest(label=label):
                    qcmd.write_text(f"#!/usr/bin/env bash\nprintf '%s\\n' {shlex.quote(payload)}\n")
                    qcmd.chmod(0o755)
                    proc = subprocess.run(
                        ["bash", "-c", f"set -u\n{defs}\nCUR_MODEL={shlex.quote(model)}\nQUOTA_CMD={shlex.quote(str(qcmd))}\nmcode_reset_epoch"],
                        text=True,
                        capture_output=True,
                        timeout=10,
                    )
                    self.assertEqual(proc.returncode, expect_rc, proc.stderr)
                    self.assertEqual(proc.stdout.strip(), expect_out)

            # quota_line queries MiniMax models and skips non-MiniMax models.
            ql_defs = _extract_fn("quota_line")
            qcmd.write_text(f"#!/usr/bin/env bash\nprintf '%s\\n' {shlex.quote(fresh_exhausted)}\n")
            qcmd.chmod(0o755)
            out_mm = subprocess.run(
                ["bash", "-c", f"set -euo pipefail\n{ql_defs}\nAGENT=mcode CUR_MODEL=minimax/MiniMax-M3.1-Flash MODEL=minimax/MiniMax-M3.1-Flash QUOTA_CMD={shlex.quote(str(qcmd))}\nquota_line"],
                text=True,
                capture_output=True,
                timeout=10,
            )
            self.assertEqual(out_mm.returncode, 0, out_mm.stderr)
            self.assertIn('"agent": "mcode"', out_mm.stdout)
            out_other = subprocess.run(
                ["bash", "-c", f"set -euo pipefail\n{ql_defs}\nAGENT=mcode CUR_MODEL=openai/gpt-6-luna MODEL=openai/gpt-6-luna QUOTA_CMD={shlex.quote(str(qcmd))}\nquota_line"],
                text=True,
                capture_output=True,
                timeout=10,
            )
            self.assertEqual(out_other.returncode, 0, out_other.stderr)
            self.assertEqual(out_other.stdout.strip(), "")

    def test_format_notice_body_cleans_markdown_and_machine_lines(self):
        raw = """已完成。[PR #4359](https://github.com/KCNyu/clawock/pull/4359) 已合并，提交 `da5d4d615`。

### 更新内容
| 项目 | 处理结果 |
|---|---|
| 历史记忆 | 删除 **2** 条，保留 85 条 |
| 账本回放 | 修复 `315` 处差异 |

* 验证结果：本地 120 项通过

RESTART: restart_gateway.sh / 19:15 / ok
NEEDS: none
STATUS: DONE

```agent-dispatch
{"ask": {"title": "x"}}
```
"""
        out = _run_fn(["clip", "format_notice_body"], "format_notice_body head 520", stdin=raw)
        self.assertIn("已完成。PR #4359 已合并，提交 da5d4d615。", out)
        self.assertIn("更新内容", out)
        self.assertIn("- 历史记忆：删除 2 条，保留 85 条", out)
        self.assertIn("- 账本回放：修复 315 处差异", out)
        self.assertIn("- 验证结果：本地 120 项通过", out)
        self.assertIn("已重启：restart_gateway.sh / 19:15 / ok", out)
        for forbidden in ("**", "###", "|---|", "https://github.com", "`", "NEEDS:", "STATUS:", "agent-dispatch"):
            self.assertNotIn(forbidden, out)

    def test_notice_never_falls_back_to_unfiltered_machine_text(self):
        raw = "summary\n  ```agent-dispatch\nprivate"
        out = _run_fn(["format_notice_body"], "format_notice_body", stdin=raw)
        self.assertEqual(out.strip(), "summary")
        out = _run_fn(["format_notice_body"], "command() { return 1; }; format_notice_body", stdin=raw)
        self.assertIn("摘要清洗不可用", out)
        self.assertNotIn("private", out)

    def test_format_notice_body_clips_head_and_tail_cleanly(self):
        long_report = "第一行核心结论：PR #999 已合并。\n" + "\n".join(
            f"- 第 {i} 条细节说明，包含若干补充数字和背景信息。" for i in range(1, 40)
        )
        head_out = _run_fn(["clip", "format_notice_body"], "format_notice_body head 180", stdin=long_report)
        self.assertLessEqual(len(head_out), 180)
        self.assertTrue(head_out.startswith("第一行核心结论：PR #999 已合并。"))
        self.assertTrue(head_out.endswith("…"))

        long_err = "\n".join(f"noise line {i}" for i in range(40)) + "\nFATAL: auth token expired"
        tail_out = _run_fn(["clip", "format_notice_body"], "format_notice_body tail 120", stdin=long_err)
        self.assertLessEqual(len(tail_out), 120)
        self.assertTrue(tail_out.startswith("…"))
        self.assertIn("FATAL: auth token expired", tail_out)


class NotifyEndToEndTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.work = Path(self.tmp.name)
        self.fake = self.work / "fake"
        self.fake.mkdir()
        self.bin = self.work / "bin"
        self.bin.mkdir()
        # Symlink test fakes + a lightweight fake python-free openclaw recorder
        src_bin = ROOT / "tests" / "bin"
        for name in ("codex", "dsh", "fake-quota", "systemd-run"):
            os.symlink(src_bin / name, self.bin / name)
        # Lightweight delivery stub (writes to $FAKE_DIR/sent.messages, answers gateway health)
        fake_delivery = self.bin / "openclaw"
        fake_delivery.write_text(
            "#!/usr/bin/env bash\n"
            "set -u\n"
            'if [ "${1:-}" = gateway ] && [ "${2:-}" = health ]; then echo \'{"ok":true}\'; exit 0; fi\n'
            'prev=""\n'
            'for a in "$@"; do\n'
            '  [ "$prev" = "-m" ] && printf "%s\\n----\\n" "$a" >>"$FAKE_DIR/sent.messages"\n'
            '  prev=$a\n'
            "done\n"
            "exit 0\n"
        )
        fake_delivery.chmod(0o755)
        self.codex_dir = self.work / "codex"
        self.codex_dir.mkdir()
        (self.codex_dir / "models_cache.json").write_text(
            '{"models":[{"slug":"gpt-6.1-astra"},{"slug":"gpt-6.1-sol"}]}\n'
        )
        notify_src = os.environ.get("AGENT_DISPATCH_NOTIFY_SRC")
        if not notify_src:
            for candidate in (Path.cwd() / "src", ROOT.parents[2] / "src" if len(ROOT.parents) >= 3 else None):
                if candidate and (candidate / "clawock").is_dir():
                    notify_src = str(candidate)
                    break
        self.notify_src = notify_src

        # Custom fake claude whose output is driven by $FAKE_DIR/claude.json.tmpl + exit code
        fake_claude = self.bin / "claude"
        fake_claude.write_text(
            "#!/usr/bin/env bash\n"
            "set -u\n"
            'sid="11111111-2222-3333-4444-555555555555"\n'
            'prev=""\n'
            'for a in "$@"; do case "$prev" in --session-id|--resume) sid=$a ;; esac; prev=$a; done\n'
            'if [ ! -e "$FAKE_DIR/no-session" ]; then\n'
            '  mkdir -p "$CLAUDE_CONFIG_DIR/projects/-root"\n'
            '  printf \'{"type":"user","sessionId":"%s"}\\n\' "$sid" >>"$CLAUDE_CONFIG_DIR/projects/-root/$sid.jsonl"\n'
            "fi\n"
            'if [ -e "$FAKE_DIR/hang" ]; then exec sleep 60; fi\n'
            'sed "s/__SID__/$sid/g" "$FAKE_DIR/claude.out"\n'
            'exit "$(cat "$FAKE_DIR/claude.rc" 2>/dev/null || echo 0)"\n'
        )
        fake_claude.chmod(0o755)

        self.notify_env = self.work / "notify.env"
        self.notify_env.write_text("NOTIFY_CHANNEL=test\nNOTIFY_TARGET=test\n")
        self.gateway_home = self.work / "gateway-home"
        self.gateway_home.mkdir()
        self.lockdir = self.work / "locks"
        self.lockdir.mkdir()
        self.tasks_dir = self.work / "tasks"
        self.tasks_dir.mkdir()
        self.claude_dir = self.work / "claude"
        self.claude_dir.mkdir()
        self.ops = self.work / "ops.py"
        self.ops.write_text(
            "#!/usr/bin/env python3\nimport sys\n"
            "if sys.argv[1:2] == ['usage']: print('COST_USD=0.35')\n"
        )
        self.ops.chmod(0o755)

    def _run_task(self, name: str, payload: str, *, rc: int = 0, no_session: bool = False,
                  agent: str = "claude", notify="weixin", intake="/nonexistent", quota_cmd: Path | None = None):
        for p in (self.fake / "sent.messages", self.fake / "no-session", self.fake / "hang"):
            p.unlink(missing_ok=True)
        if no_session:
            (self.fake / "no-session").write_text("1")
        (self.fake / "claude.rc").write_text(str(rc))
        if agent == "dsh":
            (self.fake / "dsh.mode").write_text("ok\n")
        doc = {
            "type": "result",
            "subtype": "success" if rc == 0 else "error",
            "is_error": rc != 0,
            "result": payload,
            "session_id": "" if no_session else "__SID__",
        }
        (self.fake / "claude.out").write_text(json.dumps(doc, ensure_ascii=False) + "\n")

        task = self.tasks_dir / f"{name}-20261219-190000"
        task.mkdir(exist_ok=True)
        (task / "prompt.md").write_text("test prompt\n")
        now = int(__import__("time").time())
        (task / "meta.env").write_text(
            f"ID={name}-20261219-190000\n"
            f"AGENT={agent}\n"
            f"NAME={name}\n"
            f"CWD=/root\n"
            f"RESUME=''\n"
            f"MODEL=claude-opus\n"
            f"EFFORT=low\n"
            f"TIMEOUT=120\n"
            f"DEADLINE='2099-01-01 00:00:00'\n"
            f"DEADLINE_EPOCH={now + 600}\n"
            f"MAX_ATTEMPTS=1\n"
            f"NOTIFY={notify}\n"
            f"CREATED=now\n"
        )
        env = {
            **os.environ,
            "PATH": f"{self.bin}:{os.environ['PATH']}",
            "AGENT_DISPATCH_PATH_PREFIX": str(self.bin),
            "CLAWOCK_OPENCLAW_BIN": str(self.bin / "openclaw"),
            "CLAWOCK_OPENCLAW_HOME": str(self.gateway_home),
            "FAKE_DIR": str(self.fake),
            "AGENT_DISPATCH_LOCKDIR": str(self.lockdir),
            "AGENT_DISPATCH_TASKS_DIR": str(self.tasks_dir),
            "AGENT_DISPATCH_NOTIFY_CONF": str(self.notify_env),
            "AGENT_DISPATCH_QUOTA_CMD": str(quota_cmd or self.bin / "fake-quota"),
            "AGENT_DISPATCH_OPS": str(self.ops),
            "MEMORY_INTAKE_SCRIPT": str(intake),
            "SHARED_MEMORY_STATE": str(self.work / "state"),
            "CLAUDE_CONFIG_DIR": str(self.claude_dir),
            "CODEX_HOME": str(self.codex_dir),
            "AGENT_DISPATCH_DSH_CREDENTIALS": str(self.work / "no-creds.yaml"),
            "MIN_RUN_SEC": "30",
            "RETRY_WAIT": "5",
            "AGENT_DISPATCH_POLL_SEC": "1",
            "AGENT_DISPATCH_QUEUE_POLL_SEC": "1",
        }
        if self.notify_src:
            env["AGENT_DISPATCH_NOTIFY_SRC"] = self.notify_src
        proc = subprocess.run(["bash", str(RUNNER), str(task)], env=env, capture_output=True, text=True, timeout=30)
        msg = (self.fake / "sent.messages").read_text() if (self.fake / "sent.messages").exists() else ""
        res = {}
        for line in (task / "result.env").read_text().splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                parts = shlex.split(v) if v else [""]
                res[k] = parts[0] if parts else ""
        return proc.returncode, msg, res

    def test_acceptance_preserves_question_and_needs(self):
        ask = {"title": "确认范围", "options": ["甲", "乙"], "key": "scope"}
        report = ("结论见编号，仍待核\nEVIDENCE 1 file /private/hidden\n" + "长报告" * 700 +
                  "\n```agent-dispatch\n" + json.dumps({"ask": ask}) +
                  "\n```\nNEEDS: 确认所有范围\nSTATUS: PARTIAL")
        _, message, result = self._run_task("acceptance", report)
        self.assertEqual(result["NEEDS"], "确认所有范围")
        self.assertEqual(message.count("----"), 1)
        self.assertIn("确认所有范围", message)
        self.assertIn("确认范围", message)
        self.assertIn("2. 乙", message)
        self.assertIn("自由回答", message)
        self.assertNotIn("private", message)
        _, silent, _ = self._run_task("silent", report, notify="none")
        self.assertEqual(silent, "")

    def test_oversized_action_blocks_link_to_the_complete_question(self):
        ask = {"title": "请选择", "text": "说明" * 245, "options": ["甲" * 80, "乙" * 80], "key": "k"}
        needs = "需" * 299 + "核"
        report = ("结论\n```agent-dispatch\n" + json.dumps({"ask": ask}) +
                  "\n```\nNEEDS: " + needs + "\nSTATUS: PARTIAL")
        _, message, _ = self._run_task("oversize", report)
        self.assertIn(needs, message)
        self.assertIn("完整问题和选项见 dispatch.sh result oversize-", message)
        task = next(self.tasks_dir.glob("oversize-*"))
        self.assertEqual(json.loads((task / "question.json").read_text())["options"], ask["options"])

    def test_learning_notice_is_generic_and_preserves_receipt(self):
        intake = ROOT.parent / "shared-memory/scripts/intake.py"
        if not intake.is_file():
            self.skipTest("checkout integration test")
        report = ("验证通过。\nLEARNING: skill | 示例技能要求先清理造成返工 | 缺少前置备份\n"
                  "- **LEARNING:** skill | 列表装饰泄露测试 | 敏感细节不可外发\n"
                  "NEEDS: none\nSTATUS: DONE")
        rc, msg, res = self._run_task("lesson", report, intake=intake)
        self.assertEqual(rc, 0)
        self.assertEqual((res["STATE"], res["OUTCOME"], res["NEEDS"]), ("ok", "DONE", "none"))
        self.assertEqual(msg.count("待本机审阅"), 1)
        self.assertNotIn("示例技能", msg)
        self.assertNotIn("前置备份", msg)
        self.assertNotIn("敏感细节", msg)

    def test_done_layout_is_clean_and_preserves_result_env(self):
        report = (
            "已完成。[PR #4359](https://github.com/KCNyu/clawock/pull/4359) 已合并。\n\n"
            "**验证结果**\n- 本地 120 项通过\n\nNEEDS: none\nSTATUS: DONE"
        )
        rc, msg, res = self._run_task("readme-refresh", report)
        self.assertEqual(rc, 0)
        self.assertEqual((res["STATE"], res["OUTCOME"], res["NEEDS"]), ("ok", "DONE", "none"))
        self.assertLessEqual(len(msg.strip()), 900)
        notice = msg.strip().removesuffix("----").strip()
        self.assertEqual(
            notice,
            "✅ readme-refresh · 已完成（claude）\n\n"
            "【结论】\n"
            "已完成。PR #4359 已合并。\n"
            "\n"
            "验证结果\n"
            "- 本地 120 项通过\n\n"
            "【备注】\n"
            "可追加指令继续（同一会话续跑）或查日志 · 约 $0.35 · "
            "额度 5h 20%（今天 21:00 重置） / 周 40%（9/20 周日 20:00 重置）",
        )
        self.assertNotIn("【需要你处理】", msg)
        for raw_field in ("STATUS: DONE", "NEEDS: none", "继续或追加要求", "claude --resume", "日志：", "id：", "**"):
            self.assertNotIn(raw_field, msg)

    def test_long_partial_prioritizes_needs_and_conclusion_under_900_chars(self):
        long_detail = "\n".join(f"- 详细条目 {i}：这里有较长的技术核对记录与变更路径说明。" for i in range(1, 50))
        report = (
            "核心结论：已完成历史数据核对，仍缺券商凭证。\n\n"
            f"{long_detail}\n\n"
            "NEEDS: 请补充 2026-06 券商历史对账单并确认拆股口径\n"
            "STATUS: PARTIAL"
        )
        rc, msg, res = self._run_task("legacy-audit", report)
        self.assertEqual(rc, 3)
        self.assertEqual((res["STATE"], res["OUTCOME"]), ("partial", "PARTIAL"))
        self.assertEqual(res["NEEDS"], "请补充 2026-06 券商历史对账单并确认拆股口径")
        self.assertLessEqual(len(msg.strip()), 900)
        self.assertTrue(msg.startswith("⚠️ legacy-audit · 部分完成（claude）\n\n"))
        self.assertIn("【结论】\n核心结论：已完成历史数据核对，仍缺券商凭证。", msg)
        self.assertIn("【需要你处理】\n请补充 2026-06 券商历史对账单并确认拆股口径", msg)
        self.assertIn(
            "【备注】\n可追加指令继续（同一会话续跑）或查日志 · 约 $0.35 · "
            "额度 5h 20%（今天 21:00 重置） / 周 40%（9/20 周日 20:00 重置）",
            msg,
        )
        self.assertIn("核心结论：已完成历史数据核对，仍缺券商凭证。", msg)
        self.assertLess(msg.index("【结论】"), msg.index("【需要你处理】"))
        self.assertLess(msg.index("【需要你处理】"), msg.index("【备注】"))
        self.assertNotIn("STATUS: PARTIAL", msg)

    def test_failed_without_session_uses_failed_icon_and_log_hint(self):
        rc, msg, res = self._run_task(
            "auth-broken",
            "Failed to authenticate: token expired",
            rc=1,
            no_session=True,
        )
        self.assertEqual(rc, 1)
        self.assertEqual(res["STATE"], "failed")
        notice = msg.strip().removesuffix("----").strip()
        self.assertEqual(
            notice,
            "❌ auth-broken · 执行失败（claude）\n\n"
            "【结论】\n"
            "Failed to authenticate: token expired\n\n"
            "【备注】\n"
            "已尝试 1/1 次；未保存会话，需重新派发或查日志 · 约 $0.35 · "
            "额度 5h 20%（今天 21:00 重置） / 周 40%（9/20 周日 20:00 重置）",
        )
        self.assertNotIn("可追加指令", msg)
        self.assertNotIn("【需要你处理】", msg)

    def test_failed_with_session_keeps_retry_hint_and_kcn_action(self):
        rc, msg, res = self._run_task(
            "auth-retry",
            "认证失败，需要重新登录后才能继续。\nNEEDS: 请更新登录凭证后重试\nSTATUS: BLOCKED",
            rc=1,
        )
        self.assertEqual(rc, 1)
        self.assertEqual((res["STATE"], res["NEEDS"]), ("failed", "请更新登录凭证后重试"))
        notice = msg.strip().removesuffix("----").strip()
        self.assertTrue(notice.startswith("❌ auth-retry · 执行失败（claude）\n\n"))
        self.assertIn("【结论】\n认证失败，需要重新登录后才能继续。", notice)
        self.assertIn("【需要你处理】\n请更新登录凭证后重试", notice)
        self.assertIn(
            "已尝试 1/1 次；可追加指令重试（同一会话续跑）或查日志 · 约 $0.35 · "
            "额度 5h 20%（今天 21:00 重置） / 周 40%（9/20 周日 20:00 重置）",
            notice,
        )
        self.assertNotIn("STATUS: BLOCKED", notice)

    def test_blocked_and_unverified_headers(self):
        rc_b, msg_b, res_b = self._run_task(
            "need-approval",
            "需要授权才能继续。\nNEEDS: 请先授权\nSTATUS: BLOCKED",
        )
        self.assertEqual(rc_b, 3)
        self.assertEqual((res_b["STATE"], res_b["OUTCOME"]), ("partial", "BLOCKED"))
        self.assertTrue(msg_b.startswith("⏸️ need-approval · 已阻塞（claude）\n\n"))
        self.assertIn("【需要你处理】\n请先授权", msg_b)

        rc_u, msg_u, res_u = self._run_task("no-status", "已完成但忘了写状态行。")
        self.assertEqual(rc_u, 3)
        self.assertEqual((res_u["STATE"], res_u["OUTCOME"]), ("unverified", ""))
        self.assertTrue(msg_u.startswith("⚠️ no-status · 待核实（claude）\n\n"))
        self.assertIn("【结论】\n已完成但忘了写状态行。", msg_u)

    def test_quota_wait_and_cancelled_layouts(self):
        import signal
        import time

        # 1) Fast codex quota wait (⏳) -> resume -> finish (✅)
        for p in (self.fake / "sent.messages", self.fake / "codex.calls", self.fake / "codex.argv"):
            p.unlink(missing_ok=True)
        (self.fake / "codex.mode").write_text("quota-then-ok\n")
        qtask = self.tasks_dir / "quota-demo-20261219-190000"
        qtask.mkdir(exist_ok=True)
        (qtask / "prompt.md").write_text("test quota prompt\n")
        now = int(time.time())
        (qtask / "meta.env").write_text(
            "ID=quota-demo-20261219-190000\n"
            "AGENT=codex\n"
            "NAME=quota-demo\n"
            "CWD=/root\n"
            "RESUME=''\n"
            "MODEL=gpt-6.1-sol\n"
            "EFFORT=low\n"
            "TIMEOUT=120\n"
            "DEADLINE='2099-01-01 00:00:00'\n"
            f"DEADLINE_EPOCH={now + 600}\n"
            "MAX_ATTEMPTS=3\n"
            "QUOTA_RESUMES=6\n"
            "NOTIFY=weixin\n"
            "CREATED=now\n"
        )
        env = {
            **os.environ,
            "PATH": f"{self.bin}:{os.environ['PATH']}",
            "AGENT_DISPATCH_PATH_PREFIX": str(self.bin),
            "CLAWOCK_OPENCLAW_BIN": str(self.bin / "openclaw"),
            "CLAWOCK_OPENCLAW_HOME": str(self.gateway_home),
            "FAKE_DIR": str(self.fake),
            "AGENT_DISPATCH_LOCKDIR": str(self.lockdir),
            "AGENT_DISPATCH_TASKS_DIR": str(self.tasks_dir),
            "AGENT_DISPATCH_NOTIFY_CONF": str(self.notify_env),
            "AGENT_DISPATCH_QUOTA_CMD": str(self.bin / "fake-quota"),
            "AGENT_DISPATCH_OPS": str(self.ops),
            "MEMORY_INTAKE_SCRIPT": "/nonexistent",
            "CLAUDE_CONFIG_DIR": str(self.claude_dir),
            "CODEX_HOME": str(self.codex_dir),
            "FAKE_RESET_SEC": "4",
            "QUOTA_WAKE_PAD_SEC": "0",
            "MIN_RUN_SEC": "30",
            "RETRY_WAIT": "5",
            "AGENT_DISPATCH_POLL_SEC": "1",
            "AGENT_DISPATCH_QUEUE_POLL_SEC": "1",
        }
        if self.notify_src:
            env["AGENT_DISPATCH_NOTIFY_SRC"] = self.notify_src
        proc = subprocess.run(["bash", str(RUNNER), str(qtask)], env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        messages = (self.fake / "sent.messages").read_text()
        self.assertIn("⏳ quota-demo · 额度等待中（codex）", messages)
        self.assertIn("【结论】\n将于 ", messages)
        self.assertIn("自动续跑（第 1/6 次），任务未卡住，不用取消。", messages)
        self.assertIn("额度恢复时间见【备注】。", messages)
        self.assertIn(
            "【备注】\n额度 5h 20%（今天 21:00 重置） / 周 40%（9/20 周日 20:00 重置） · 续跑会重放上下文",
            messages,
        )
        self.assertIn("✅ quota-demo · 已完成（codex）", messages)
        self.assertIn("【结论】\ncodex resumed fine", messages)
        self.assertIn("【备注】\n可追加指令继续（同一会话续跑）或查日志", messages)
        self.assertIn("额度 5h 20%（今天 21:00 重置） / 周 40%（9/20 周日 20:00 重置）", messages)
        for raw_field in ("id：", "日志："):
            self.assertNotIn(raw_field, messages)

        # 2) Cancelled mid-attempt with empty output -> clean ⏸️ notice
        for p in (self.fake / "sent.messages", self.fake / "no-session"):
            p.unlink(missing_ok=True)
        (self.fake / "hang").write_text("1")
        ctask = self.tasks_dir / "cancel-demo-20261219-190000"
        ctask.mkdir(exist_ok=True)
        (ctask / "prompt.md").write_text("test cancel prompt\n")
        (ctask / "meta.env").write_text(
            "ID=cancel-demo-20261219-190000\n"
            "AGENT=claude\n"
            "NAME=cancel-demo\n"
            "CWD=/root\n"
            "RESUME=''\n"
            "MODEL=claude-opus\n"
            "EFFORT=low\n"
            "TIMEOUT=120\n"
            "DEADLINE='2099-01-01 00:00:00'\n"
            f"DEADLINE_EPOCH={now + 600}\n"
            "MAX_ATTEMPTS=1\n"
            "NOTIFY=weixin\n"
            "CREATED=now\n"
        )
        p = subprocess.Popen(["bash", str(RUNNER), str(ctask)], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        deadline = time.time() + 10
        while time.time() < deadline:
            log = ctask / "run.log"
            if log.exists() and "attempt 1/" in log.read_text(errors="replace"):
                break
            time.sleep(0.1)
        time.sleep(0.3)
        p.send_signal(signal.SIGTERM)
        p.communicate(timeout=20)
        cmsg = (self.fake / "sent.messages").read_text()
        self.assertTrue(cmsg.startswith("⏸️ cancel-demo · 已取消（claude）\n\n"))
        self.assertIn("【结论】\n任务已取消。", cmsg)
        self.assertIn("【备注】\n可追加指令继续（同一会话续跑）或查日志", cmsg)

    def test_exhausted_quota_shows_reset_and_recovery_times(self):
        import time

        quota_cmd = self.work / "quota-exhausted"
        doc = NotifyHelperTests._quota_doc(
            "codex",
            windows=[
                NotifyHelperTests._win("5h", 90, "明天 01:45", 100),
                NotifyHelperTests._win("周", 100, "12/25 周五 12:08", 200),
            ],
            reason_code="windows_exhausted",
            reason="周额度已用尽，12/25 周五 12:08 恢复（登录正常，不用重新登录）",
            recovery_at="12/25 周五 12:08",
            recovery_at_ms=200,
        )
        quota_cmd.write_text(
            "#!/usr/bin/env bash\n"
            'echo "$1" >>"$FAKE_DIR/quota-exhausted.calls"\n'
            f"printf '%s\\n' {shlex.quote(doc)}\n"
        )
        quota_cmd.chmod(0o755)
        for p in (self.fake / "sent.messages", self.fake / "codex.calls", self.fake / "codex.argv"):
            p.unlink(missing_ok=True)
        (self.fake / "codex.mode").write_text("quota-then-ok\n")
        qtask = self.tasks_dir / "quota-full-20261219-190000"
        qtask.mkdir(exist_ok=True)
        (qtask / "prompt.md").write_text("test exhausted quota prompt\n")
        now = int(time.time())
        (qtask / "meta.env").write_text(
            "ID=quota-full-20261219-190000\n"
            "AGENT=codex\n"
            "NAME=quota-full\n"
            "CWD=/root\n"
            "RESUME=''\n"
            "MODEL=gpt-6.1-sol\n"
            "EFFORT=low\n"
            "TIMEOUT=120\n"
            "DEADLINE='2099-01-01 00:00:00'\n"
            f"DEADLINE_EPOCH={now + 600}\n"
            "MAX_ATTEMPTS=3\n"
            "QUOTA_RESUMES=6\n"
            "NOTIFY=weixin\n"
            "CREATED=now\n"
        )
        env = {
            **os.environ,
            "PATH": f"{self.bin}:{os.environ['PATH']}",
            "AGENT_DISPATCH_PATH_PREFIX": str(self.bin),
            "CLAWOCK_OPENCLAW_BIN": str(self.bin / "openclaw"),
            "CLAWOCK_OPENCLAW_HOME": str(self.gateway_home),
            "FAKE_DIR": str(self.fake),
            "AGENT_DISPATCH_LOCKDIR": str(self.lockdir),
            "AGENT_DISPATCH_TASKS_DIR": str(self.tasks_dir),
            "AGENT_DISPATCH_NOTIFY_CONF": str(self.notify_env),
            "AGENT_DISPATCH_QUOTA_CMD": str(quota_cmd),
            "AGENT_DISPATCH_OPS": str(self.ops),
            "MEMORY_INTAKE_SCRIPT": "/nonexistent",
            "CLAUDE_CONFIG_DIR": str(self.claude_dir),
            "CODEX_HOME": str(self.codex_dir),
            "FAKE_RESET_SEC": "4",
            "QUOTA_WAKE_PAD_SEC": "0",
            "MIN_RUN_SEC": "30",
            "RETRY_WAIT": "5",
            "AGENT_DISPATCH_POLL_SEC": "1",
            "AGENT_DISPATCH_QUEUE_POLL_SEC": "1",
        }
        if self.notify_src:
            env["AGENT_DISPATCH_NOTIFY_SRC"] = self.notify_src
        proc = subprocess.run(["bash", str(RUNNER), str(qtask)], env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        messages = (self.fake / "sent.messages").read_text()
        quota_line = (
            "额度 5h 90%⚠（明天 01:45 重置） / 周 100%⚠（12/25 周五 12:08 重置） · "
            "周额度已用尽，12/25 周五 12:08 恢复（登录正常，不用重新登录）"
        )
        self.assertIn("⏳ quota-full · 额度等待中（codex）", messages)
        self.assertIn("自动续跑（第 1/6 次），任务未卡住，不用取消。", messages)
        self.assertIn("额度预计 12/25 周五 12:08 恢复。", messages)
        self.assertIn(f"【备注】\n{quota_line} · 续跑会重放上下文", messages)
        self.assertIn("✅ quota-full · 已完成（codex）", messages)
        self.assertIn(f"【备注】\n可追加指令继续（同一会话续跑）或查日志 · 约 $0.35 · {quota_line}", messages)
        for notice in messages.split("----"):
            notice = notice.strip()
            if notice:
                self.assertLessEqual(len(notice), 900)
        for raw_field in ("id：", "日志："):
            self.assertNotIn(raw_field, messages)

    def test_structured_quota_mixed_agents_and_read_failure(self):
        # dsh money balance comes from the structured balance fields.
        rc, msg, res = self._run_task("dsh-balance", "", agent="dsh")
        self.assertEqual(rc, 0, msg)
        self.assertEqual(res["STATE"], "ok")
        self.assertIn("额度 余额 ¥92.88 · 赠金 ¥0.00 · 充值 ¥92.88", msg)
        self.assertIn("quota | 额度：余额 ¥92.88 · 赠金 ¥0.00 · 充值 ¥92.88", (self.tasks_dir / "dsh-balance-20261219-190000" / "run.log").read_text())

        # A failed quota read keeps its structured reason instead of a prose-parsed line.
        quota_cmd = self.work / "quota-failed"
        failed = NotifyHelperTests._quota_doc(
            "claude",
            ok=False,
            status="failed",
            reason_code="read_failed",
            reason="读取失败（请求过于频繁）",
            read_error={"code": "read_failed", "message": "读取失败（请求过于频繁）", "raw": "请求过于频繁"},
        )
        quota_cmd.write_text(
            "#!/usr/bin/env bash\n"
            'echo "$1" >>"$FAKE_DIR/quota-failed.calls"\n'
            f"printf '%s\\n' {shlex.quote(failed)}\n"
        )
        quota_cmd.chmod(0o755)
        rc, msg, res = self._run_task("quota-read-failed", "done\nSTATUS: DONE", quota_cmd=quota_cmd)
        self.assertEqual(rc, 0, msg)
        self.assertEqual((res["STATE"], res["OUTCOME"]), ("ok", "DONE"))
        self.assertIn("额度 读取失败（请求过于频繁）", msg)
        self.assertNotIn("额度恢复时间", msg)


if __name__ == "__main__":
    unittest.main()
