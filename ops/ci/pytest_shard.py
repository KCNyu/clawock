"""Partition test files deterministically; xdist workers agree exactly.

Every test belongs to one shard, including tests added after the last CI run.
Keep a file together so module-scoped fixtures are not rebuilt on each machine.
Normal local pytest is unchanged unless both shard environment variables are set.
"""
import hashlib
import os

import pytest


# Spread the heaviest test modules across distinct shards instead of letting
# path hashes pile multiple slow suites onto shard 0.
_HEAVY_SHARD_HINTS = {
    'tests/test_shared_memory.py': 0,
    'tests/test_regime_hmm.py': 1,
    'tests/test_memory_consolidation.py': 2,
    'tests/test_shared_memory_corpus.py': 2,
    'tests/test_clawock_launcher.py': 3,
    'tests/test_runtime_coupling_ratchet.py': 3,
}


def shard_for(nodeid: str, total: int) -> int:
    path = nodeid.split('::', 1)[0]
    hint = _HEAVY_SHARD_HINTS.get(path)
    if hint is not None:
        return hint % total
    return int.from_bytes(hashlib.sha256(path.encode()).digest()[:8], 'big') % total


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config, items):
    index = os.environ.get('CI_SHARD_INDEX')
    total = os.environ.get('CI_SHARD_TOTAL')
    if index is None and total is None:
        return
    try:
        index, total = int(index), int(total)
        if not 0 <= index < total:
            raise ValueError
    except (ValueError, TypeError) as exc:
        raise pytest.UsageError('CI_SHARD_INDEX must be in [0, CI_SHARD_TOTAL)') from exc
    selected, deselected = [], []
    for item in items:
        (selected if shard_for(item.nodeid, total) == index else deselected).append(item)
    items[:] = selected
    config.hook.pytest_deselected(items=deselected)
