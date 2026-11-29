from clawock.publish.sidecars import published_sidecar


def test_sidecar_paths_expose_market_outputs_without_runtime_book_inputs():
    assert published_sidecar("assets/data/macro.json")
    assert published_sidecar("assets/data/decision_map.json")
    assert published_sidecar("assets/data/factor-snapshots/macro/2026-11-23.json")
    assert not published_sidecar("portfolio.json")
    assert not published_sidecar("memory/decisions.jsonl")
    assert not published_sidecar("assets/data/../portfolio.json")
    assert not published_sidecar("assets/data/factor-snapshots/private/2026-11-23.json")
