"""Offline holdout scoring must keep local examples out of reports."""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "ops/host/shared-memory-eval/run_eval.py"


def test_offline_holdout(tmp_path):
    fixed = [line.split("\t") for line in RUNNER.with_name("queries.tsv").read_text().splitlines()
             if line.strip() and not line.startswith("#")]
    hits = {row[2]: [] for row in fixed}
    local = tmp_path / "local.tsv"
    local.write_text("local1\tprobe\tsecret question\tsecret.md\nlocal2\tprobe\tunknown\t-\n")
    ranked = tmp_path / "ranked.json"

    def run(*args):
        ranked.write_text(json.dumps(hits))
        result = subprocess.run([sys.executable, str(RUNNER), "--hits", str(ranked),
                                 "--extra-queries", str(local), *args], capture_output=True, text=True)
        assert "secret" not in result.stdout + result.stderr
        return result

    hits["secret question"] = ["topics/test/secret.md"]
    assert run().returncode == 2
    hits["unknown"] = []
    result = run()
    assert result.returncode == 0
    assert "extra passed 2/2 (top 3), false positives 0/1" in result.stdout
    hits["unknown"] = ["secret.md"]
    assert "false positives 1/1" in run().stdout
    assert run("--json", str(tmp_path / "export")).returncode == 2
    assert run("--top", "0").returncode == 2
    local.write_text(f"local1\tprobe\t{fixed[0][2]}\t-\n")
    assert run().returncode == 2
    local.write_text(f"{fixed[0][0]}\tprobe\tunknown\t-\n")
    assert run().returncode == 2


def test_evaluation_search_does_not_log_recall(tmp_path):
    import runpy

    probe = tmp_path / "probe.py"
    probe.write_text("import os\nprint(os.environ['SHARED_MEMORY_RECALL'])\n")
    search = runpy.run_path(str(RUNNER))["search"]
    assert search(str(probe), "probe") == ["0"]
