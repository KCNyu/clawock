import json

import pytest

from clawock.publish import offhost_inputs as inputs


def test_offhost_manifest_binds_the_approved_generation(tmp_path):
    expected = {"portfolio.json", "memory/decisions.jsonl", "assets/data/risk.json",
                "memory/2026-11-29-plan.json", "memory/snapshots/_archive/2026-11-28.json"}
    for name in expected | {"memory/.dreams/private.json", "memory/2026-02-31-plan.json"}:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('{"synthetic":1}\n')
    files = inputs.collect(tmp_path)
    assert inputs.entries(files[inputs.MANIFEST]).keys() == expected
    assert not inputs.allowed("memory/bars/../private.json")
    inputs.verify(files)
    files[inputs.PREFIX + "portfolio.json"] += " "
    with pytest.raises(ValueError, match="hash mismatch"):
        inputs.verify(files)


def test_manifest_refuses_private_paths_and_missing_ledger(tmp_path):
    assert not inputs.allowed("../portfolio.json")
    assert not inputs.allowed("memory/snapshots/2026-11-29-plan.json")
    with pytest.raises(ValueError, match="invalid off-host input manifest"):
        inputs.entries(json.dumps({"version": 1, "sha256": {}}))
    with pytest.raises(FileNotFoundError):
        inputs.collect(tmp_path)
