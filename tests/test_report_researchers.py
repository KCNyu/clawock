"""Researcher transports: registry, bounded mcode pass, soft failure."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from clawock.reporting.researchers import (
    RESEARCHERS,
    ResearchError,
    ResearchRequest,
    get_researcher,
    load_builtin,
)
from clawock.reporting.researchers.fake import FakeResearcher
from clawock.reporting.researchers.mcode import McodeResearcher
from clawock.reporting.researchers.none import NoResearcher


def _request(tmp_path: Path, **overrides) -> ResearchRequest:
    values = dict(
        workspace=tmp_path,
        context_file=tmp_path / "context.json",
        market="hk",
        phase="pm",
        brief="背景 brief",
        focus=("00100", "07709"),
        max_records=8,
        options={},
    )
    values.update(overrides)
    return ResearchRequest(**values)


def test_registry_lists_the_builtin_transports():
    load_builtin()
    assert set(RESEARCHERS) >= {"mcode", "none", "fake"}
    assert isinstance(get_researcher("none"), NoResearcher)
    assert isinstance(get_researcher("fake"), FakeResearcher)
    with pytest.raises(ResearchError):
        get_researcher("does-not-exist")


def test_none_returns_an_empty_result_the_runner_can_degrade_to(tmp_path):
    result = NoResearcher().run(_request(tmp_path))
    assert result.records == {} and not result.ok and not result.error


def test_fake_normalises_records_and_reports_bad_payloads(tmp_path):
    good = FakeResearcher().run(
        _request(
            tmp_path,
            options={
                "records": [
                    {
                        "key": "southbound",
                        "title": "南向净买入 51 亿",
                        "publisher": "财联社",
                        "published_at": "2026-12-11",
                    }
                ]
            },
        )
    )
    assert good.ok and list(good.records) == ["southbound"]
    bad = FakeResearcher().run(
        _request(tmp_path, options={"records": [{"title": "没有出处"}]})
    )
    assert not bad.ok and bad.error


def _fake_exec(monkeypatch, output: str, status: str = "succeeded", code: int = 0):
    calls = []

    def fake_run(cmd, **_kwargs):
        calls.append((cmd, _kwargs.get("input")))
        return SimpleNamespace(
            returncode=code,
            stdout=json.dumps(
                {
                    "status": status,
                    "sessionId": "mvs_r",
                    "output": output,
                    "usage": {"totalTokens": 42},
                }
            ),
            stderr="",
        )

    monkeypatch.setattr("clawock.reporting.researchers.mcode.subprocess.run", fake_run)
    return calls


def test_mcode_parses_a_bounded_json_array_and_caps_records(tmp_path, monkeypatch):
    payload = [
        {"key": f"r{i}", "title": f"标题 {i}", "publisher": "来源", "published_at": "2026-12-11"}
        for i in range(5)
    ]
    output = "研究完成：\n```json\n" + json.dumps(payload, ensure_ascii=False) + "\n```"
    calls = _fake_exec(monkeypatch, output)
    result = McodeResearcher().run(
        _request(tmp_path, max_records=3, options={"mcode": "mcode"})
    )
    assert result.ok and len(result.records) == 3
    assert result.session == "mvs_r" and result.usage == {"totalTokens": 42}
    cmd, prompt = calls[0]
    assert "--max-steps" in cmd and "--effort" in cmd
    assert "00100、07709" in prompt and "只输出 JSON 数组" in prompt


def test_mcode_soft_fails_on_bad_or_missing_output(tmp_path, monkeypatch):
    _fake_exec(monkeypatch, "没有 JSON")
    result = McodeResearcher().run(_request(tmp_path, options={"mcode": "mcode"}))
    assert not result.ok and "unusable" in result.error

    _fake_exec(monkeypatch, "[]", status="failed", code=2)
    result = McodeResearcher().run(_request(tmp_path, options={"mcode": "mcode"}))
    assert not result.ok and "failed" in result.error


def test_mcode_without_a_binary_is_a_configuration_error(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "clawock.reporting.researchers.mcode.shutil.which", lambda _name: None
    )
    with pytest.raises(ResearchError):
        McodeResearcher().run(_request(tmp_path))
