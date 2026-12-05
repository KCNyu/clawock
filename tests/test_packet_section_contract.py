"""All packet entry points accept the owner's sections without a prose enum."""
import json
import sys

import pytest

from clawock.decision import packet
from clawock.tools import build_registry
from clawock.tools.context_tools import DecisionPacketQuery
from clawock.tools.base import ToolError


@pytest.mark.parametrize('section', packet.QUERYABLE_SECTIONS)
def test_section_reaches_both_entry_points(section, tmp_path, monkeypatch, capsys):
    manifest = tmp_path / 'manifest.json'
    manifest.write_text('{}')
    source = {'_meta': {'generation_id': 'test'}, 'tickers': {
        'TEST': {section: {'sentinel': section}}}}
    monkeypatch.setattr(packet, 'read_packet', lambda path: source)
    expected = json.loads(DecisionPacketQuery().execute(
        tmp_path, manifest=str(manifest), ticker='TEST', section=section))
    monkeypatch.setattr(sys, 'argv', ['packet', '--manifest', str(manifest),
                                     '--ticker', 'TEST', '--section', section])
    assert packet.main() == 0
    assert json.loads(capsys.readouterr().out) == expected
    assert section in json.dumps(expected)


def test_public_schema_exposes_every_owned_section(tmp_path):
    schemas = build_registry(tmp_path).schemas('openai')
    schema = next(s['function'] for s in schemas
                  if s['function']['name'] == 'decision_packet_query')
    assert schema['parameters']['properties']['section']['enum'] == list(
        packet.QUERYABLE_SECTIONS)


@pytest.mark.parametrize('section', ['', 'not-a-section', 'Technical'])
def test_unknown_section_fails_before_reading_artifacts(section, tmp_path, monkeypatch):
    def unexpected_read(path):
        pytest.fail('invalid section read an artifact')
    monkeypatch.setattr(packet, 'read_packet', unexpected_read)
    with pytest.raises(ToolError, match='unknown section'):
        DecisionPacketQuery().execute(tmp_path, manifest='absent', ticker='TEST',
                                      section=section)
    monkeypatch.setattr(sys, 'argv', ['packet', '--manifest', 'absent',
                                     '--ticker', 'TEST', '--section', section])
    with pytest.raises(SystemExit) as exc:
        packet.main()
    assert exc.value.code == 2
