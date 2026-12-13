"""Offline regression checks for dispatch model selection."""
import json
import os
import runpy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
resolver = runpy.run_path(str(ROOT / "resolve-model.py"))
codex = resolver["codex"]


class Models(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, CODEX_HOME=tmp.name, CLAUDE_CONFIG_DIR=tmp.name)
        env.start()
        self.addCleanup(env.stop)
        self.cache = Path(tmp.name) / "models_cache.json"
        rows = [{"slug": f"gpt-{v}-{family}"} for v in ("6", "6.9", "6.10")
                for family in resolver["FAMILIES"]]
        rows.append({"slug": "gpt-7-astra", "visibility": "hide"})
        self.cache.write_text(json.dumps({"models": rows}))

    def test_latest(self):
        self.assertEqual(codex(""), "gpt-6.10-sol")
        for family in resolver["FAMILIES"]:
            self.assertEqual(codex(family), f"gpt-6.10-{family}")
        for model in ("gpt-6-astra", "gpt-6.9-astra"):
            self.assertEqual(codex(model), "gpt-6.10-astra")
            self.assertEqual(codex(model, True), model)

    def test_unavailable(self):
        for model in ("unknown", "gpt-6.8-astra", "gpt-7-astra", "astra"):
            with self.assertRaisesRegex(ValueError, "Available IDs: .*gpt-6.10-sol"):
                codex(model, model == "astra")

    def test_degraded(self):
        self.cache.unlink()
        for content in (None, "{", '{"models":[{"slug":"gpt-6-astra"}]}'):
            if content:
                self.cache.write_text(content)
            for request in ("", "astra", "unknown"):
                with self.assertRaises(ValueError):
                    codex(request)
            self.assertEqual(codex("gpt-6-astra"), "gpt-6-astra")

    def test_claude(self):
        catalog = self.cache.parent / "cache/model-catalog/account-cc.json"
        catalog.parent.mkdir(parents=True)
        models = [{"id": "claude-opus-5-10"}, {"id": "claude-opus-6", "disabled": True}]
        catalog.write_text(json.dumps({"staleAt": 10**14, "catalog": {"config": {"models": models}}}))
        self.assertEqual(resolver["claude"]("claude-opus-5-9"), "claude-opus-5-10")

    def test_agy(self):
        agy = runpy.run_path(str(ROOT / "agy-stream.py"))
        ids = ["gemini-4.9-neon-high", "gemini-4.10-neon-high", "gemini-5-carbon-high"]
        self.assertEqual(agy["default_effort_map"](ids)["high"], ids[1])
        ids = ["claude-opus-5-9-high", "claude-opus-5-10-high"]
        self.assertEqual(agy["_claude_choice"](ids, "opus", "high"), ids[1])


if __name__ == "__main__":
    unittest.main()
