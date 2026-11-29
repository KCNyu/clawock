from clawock.publish.sidecars import HOST_PUBLIC, published_brief_version, published_sidecar


def test_sidecar_paths_expose_market_outputs_without_runtime_book_inputs():
    assert published_sidecar("assets/data/macro.json")
    assert published_sidecar("assets/data/decision_map.json")
    assert published_sidecar("assets/data/factor-snapshots/macro/2026-11-23.json")
    assert not published_sidecar("portfolio.json")
    assert not published_sidecar("memory/decisions.jsonl")
    assert not published_sidecar("assets/data/../portfolio.json")
    assert not published_sidecar("assets/data/factor-snapshots/private/2026-11-23.json")


def test_host_publish_set_keeps_public_histories_and_respects_workflow_ownership():
    assert "assets/data/decision_map.json" in HOST_PUBLIC
    assert "assets/data/t0_setups.json" in HOST_PUBLIC
    assert "assets/data/archive/cross_sectional_factor_history.jsonl" in HOST_PUBLIC
    assert "assets/data/macro.json" not in HOST_PUBLIC
    assert "assets/data/coverage.json" not in HOST_PUBLIC
    assert "assets/data/validation.json" not in HOST_PUBLIC


def test_brief_version_paths_select_only_immutable_public_files_and_the_index():
    assert published_brief_version("memory/brief-versions/2026-11-27/v1-1f72bedc.md")
    assert published_brief_version("memory/brief-versions/2026-11-27/index.json")
    assert not published_brief_version("memory/brief-versions/2026-11-27/private.md")
