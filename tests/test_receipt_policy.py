"""Receipt batching must not hide slot coverage, incidents or delivery changes."""
import copy
import json
from datetime import datetime, timezone
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'ops/publish'))
from receipt_policy import BUILD, HEARTBEATS, OUTCOMES, defer_receipt_details  # noqa: E402

NOW = datetime(2026, 12, 3, 4, 0, tzinfo=timezone.utc)


def generation():
    return {
        HEARTBEATS: {'schema_version': 1, 'monitoring_started_at': 'epoch', 'events': [
            {'job': 'monitor', 'slot': 'slot', 'state': 'completed', 'wechat_sent': True,
             'data_plane_status': 'published', 'timings_seconds': {'delivery': 5}}]},
        OUTCOMES: {'schema_version': 1, 'monitoring_started_at': 'epoch',
                   'updated_at': '2026-12-03T03:30:00Z', 'degradations': [], 'records': [
                       {'job': 'monitor', 'slot': 'slot', 'final_product': {'status': 'success'},
                        'stages': {'postflight': {'status': 'success', 'data_plane_status': 'published'},
                                   'primary_delivery': {'status': 'success', 'wechat_ok': True}},
                        'raw_execution': {'status': 'unknown'}}]},
        BUILD: {'ok': True, 'build_ok': True, 'publish_ok': True, 'tail': 'run one'},
    }


class Stored:
    def __init__(self, docs):
        self.files = {key: json.dumps(value) for key, value in docs.items()}

    def read(self, previous, name):
        return self.files.get(name)


def deferred(before, after, **kwargs):
    return defer_receipt_details(Stored(before), 'parent', Stored(after).files,
                                 content_changed=lambda: False, now=NOW, **kwargs)


def test_successful_details_batch_but_complete_write_set_is_untouched():
    before = generation()
    after = copy.deepcopy(before)
    after[BUILD]['tail'] = 'run two'
    after[HEARTBEATS]['events'][0]['timings_seconds']['delivery'] = 7
    after[OUTCOMES]['records'][0]['raw_execution'] = {'status': 'ok', 'finished_at_ms': 123}
    captured = copy.deepcopy(after)
    assert deferred(before, after)
    assert after == captured


@pytest.mark.parametrize('change', [
    lambda d: d[HEARTBEATS]['events'].append({'job': 'monitor', 'slot': 'new', 'state': 'completed'}),
    lambda d: d[HEARTBEATS]['events'][0].update(state='publish_failed', reason='git refused'),
    lambda d: d[OUTCOMES]['records'][0]['stages']['primary_delivery'].update(wechat_ok=False),
    lambda d: d[OUTCOMES]['records'][0]['stages']['postflight'].update(data_plane_status='failed'),
    lambda d: d[OUTCOMES]['records'][0]['final_product'].update(status='degraded'),
    lambda d: d[OUTCOMES]['records'][0]['raw_execution'].update(status='error', error_present=True),
    lambda d: d[OUTCOMES]['degradations'].append({'kind': 'failure', 'count': 1}),
    lambda d: d[BUILD].update(ok=False, tail='error'),
    lambda d: d[BUILD].update(warn_count=1),
    lambda d: d[HEARTBEATS].update(schema_version=2),
    lambda d: d.update({'dashboard-inputs/portfolio.json': 'changed'}),
])
def test_evidence_and_input_changes_never_wait(change):
    before = generation()
    after = copy.deepcopy(before)
    change(after)
    assert not deferred(before, after)


def test_two_hour_flush_and_bad_clocks_do_not_depend_on_other_branch_writers():
    for stamp in ('2026-12-03T02:00:00Z', '2026-12-03T05:00:00Z', 'bad'):
        before = generation()
        before[OUTCOMES]['updated_at'] = stamp
        assert not deferred(before, generation())


def test_unknown_or_changed_content_is_never_batched():
    files = Stored(generation()).files
    assert not defer_receipt_details(Stored(generation()), None, files,
                                     content_changed=lambda: False, now=NOW)
    assert not defer_receipt_details(Stored(generation()), 'parent', files,
                                     content_changed=lambda: True, now=NOW)


def test_deferred_receipts_are_archived_intact_and_disk_failure_refuses_deferral(tmp_path, monkeypatch):
    import gzip
    from receipt_policy import archive_receipt_details
    from clawock import safe_io
    files = Stored(generation()).files
    assert archive_receipt_details(tmp_path, files)
    assert archive_receipt_details(tmp_path, files)
    archives = list((tmp_path / 'logs/data-plane-receipts').glob('*.json.gz'))
    assert len(archives) == 1
    assert json.loads(gzip.decompress(archives[0].read_bytes())) == files

    def fail(*args):
        raise OSError('disk full')

    monkeypatch.setattr(safe_io, 'safe_write_bytes', fail)
    files[BUILD] = '{"ok":true,"tail":"a different run"}'
    assert not archive_receipt_details(tmp_path, files)
