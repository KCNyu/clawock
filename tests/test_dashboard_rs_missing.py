"""The first-paint RS row retains both legs even without a session return."""
import json
import re
import subprocess
from pathlib import Path

import pytest

from clawock.publish.dashboard import _aggregate_indices

JS = Path(__file__).resolve().parents[1] / 'site/assets/js'


@pytest.mark.parametrize('us,hk', [(None, -2.44), (None, None), (0, 0)])
@pytest.mark.parametrize('proxy', [None, 'SPY'])
def test_rs_keeps_both_legs_and_labels_the_index_source(us, hk, proxy):
    core = (JS / 'dashboard.core.js').read_text()
    hero = (JS / 'dashboard.hero.js').read_text()
    render = re.search(r'^  function renderMarketSnapshot\(\) \{.*?^  \}', hero, re.M | re.S)[0]
    data = {'delta': {'us': {'today_pct': us, 'session_date': '2026-10-12'},
                      'hk': {'today_pct': hk, 'session_date': '2026-10-13'}},
            'indices': _aggregate_indices(
                {'indices_snapshot': {'SPX': {'change_pct': 0, 'is_etf_proxy': proxy,
                                              'source': 'Tencent usINX index @ 10:51 ET'}}},
                {'indices_snapshot': {'HSI': {'change_pct': -0.37,
                                              'source': 'Tencent qt.gtimg.cn 2026/11/27 11:03 HKT'}}},
            )}
    script = core + '\n' + """
const MARKET_INDICES = ['SPX', 'HSI'];
const nodes = {}; const document = {getElementById: id => nodes[id] ||= {}};
""" + 'DATA = ' + json.dumps(data) + ';\n' + render + """
renderMarketSnapshot();
process.stdout.write(JSON.stringify([nodes['market-rs'].innerHTML, nodes['market-grid'].innerHTML]));
"""
    text, grid = json.loads(subprocess.check_output(['node', '-e', script], text=True))
    assert f'<div class="lbl">{proxy or "SPX"}</div>' in grid
    assert '<div class="lbl">HSI</div>' in grid
    assert '<div class="src">Tencent usINX index</div>' in grid
    assert '<div class="src">行情已过期 Tencent qt.gtimg.cn</div>' in grid
    assert 'title="Tencent qt.gtimg.cn 2026/11/27 11:03 HKT"' in grid
    assert proxy is None or '<div class="lbl">SPX</div>' not in grid
    assert f'vs {proxy or "SPX"} +0.00%' in text
    assert 'US' in text and 'HK' in text and 'vs HSI' in text
    assert '（2026-10-12）' not in text and '（2026-10-13）' not in text
    assert 'title="US 组合 2026-10-12 收盘"' in text
    assert 'title="HK 组合 2026-10-13 收盘"' in text
    for leg, value in [('us', us), ('hk', hk)]:
        if value is None:
            assert data['delta'][leg]['session_date'] in text
            assert '—' in text
    if us == hk == 0:
        assert '0.00%' in text and 'pp' in text
