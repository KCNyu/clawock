"""Tavily credential resolution: env first, then the host dsh refs seam."""
import os
from types import SimpleNamespace

from clawock.evidence import web_search
from clawock.providers import dsh


def test_tavily_key_comes_from_env_then_the_dsh_seam(tmp_path, monkeypatch):
    creds = tmp_path / "creds.yaml"
    monkeypatch.setattr(dsh, "DEFAULT_CREDENTIALS", creds)
    monkeypatch.setattr(dsh, "credentials_path", lambda: creds)
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    assert web_search.tavily_api_key() is None
    creds.write_text(
        "other:\n  X: 1\nrefs:\n  MINIMAX_API_KEY: m\n  TAVILY_API_KEY: \"from-dsh\"\n"
        "next:\n  TAVILY_API_KEY: wrong\n"
    )
    assert web_search.tavily_api_key() == "from-dsh"
    monkeypatch.setenv("TAVILY_API_KEY", "from-env")
    assert web_search.tavily_api_key() == "from-env"


def test_run_tavily_injects_the_resolved_key_without_touching_the_host_env(
    tmp_path, monkeypatch
):
    script = tmp_path / "skills/tavily-search/scripts/search.mjs"
    script.parent.mkdir(parents=True)
    script.write_text("// fixture")
    creds = tmp_path / "creds.yaml"
    creds.write_text("refs:\n  TAVILY_API_KEY: \"from-dsh\"\n")
    monkeypatch.setattr(dsh, "credentials_path", lambda: creds)
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    seen = {}

    def run(argv, **kwargs):
        seen["argv"] = argv
        seen["env"] = kwargs.get("env")
        return SimpleNamespace(
            stdout="- **标题** (relevance: 80%)\n  https://example.com/a\n  摘要\n"
        )

    monkeypatch.setattr(web_search.subprocess, "run", run)
    status, reason, items = web_search.run_tavily(
        "q", bucket="intraday", workspace=tmp_path, count=3, days=1
    )
    assert status == "ok" and reason is None and items[0]["url"] == "https://example.com/a"
    assert seen["argv"][1] == str(script)
    assert seen["env"]["TAVILY_API_KEY"] == "from-dsh"
    assert "TAVILY_API_KEY" not in os.environ


def test_no_key_leaves_the_script_graceful_notice_unchanged(tmp_path, monkeypatch):
    script = tmp_path / "skills/tavily-search/scripts/search.mjs"
    script.parent.mkdir(parents=True)
    script.write_text("// fixture")
    monkeypatch.setattr(web_search, "tavily_api_key", lambda *a, **k: None)
    seen = {}

    def run(argv, **kwargs):
        seen["env"] = kwargs.get("env")
        return SimpleNamespace(
            stdout="## Web search unavailable\n\n"
            "Tavily is not configured (TAVILY_API_KEY unset). Skip this source"
        )

    monkeypatch.setattr(web_search.subprocess, "run", run)
    status, reason, items = web_search.run_tavily(
        "q", bucket="intraday", workspace=tmp_path, count=3
    )
    assert status == "unavailable" and "TAVILY_API_KEY unset" in reason and items == []
    assert seen["env"] is None
