from datetime import datetime, timedelta
import json

from clawock.strategy_lab import daily
from clawock.strategy_lab.attribution import replay
from clawock.strategy_lab.plugins.row_edits import Promoter
from clawock.strategy_lab.boundaries import promotion_thresholds

NOW = datetime.fromisoformat('2026-12-18T09:00:00+08:00')


def test_replay_uses_observation_then_exact_next_close_and_settlement():
    quant = [{'as_of': f'2026-12-{d+1}', 'rows': {'MSFT': {
        'row_as_of': f'2026-12-{d}', 'close': price, 'trend_on': True}}}
        for d, price in [(14, 90), (15, 120), (16, 100), (17, 110), (18, 1)]]
    event = dict(ticker='MSFT', information_signed_score=1, event_id='a',
                 source_type='filing', event_type='earnings',
                 published_at='2026-12-14T00:00:00Z')
    news = [dict(as_of='2026-12-15', observed_at='2026-12-15T01:00:00Z',
                 events=[event, event, dict(event, event_id='b', event_type='later',
                                            published_at='2026-12-16T00:00:00Z')])]
    result = replay(quant, [], news, {'2026-12-15': {'MSFT': 2}}, NOW)
    for key in ('quant.trend_on_follow', 'news.filing.earnings.positive', 'attention.mentions'):
        assert result[key]['recent']['signed_return'] == .1
        assert result[key]['recent']['n'] == 1
        assert result[key]['change'] == 'insufficient'
    assert len(result) == 3
    signal = 'news.filing.earnings.positive'
    before = replay(quant, [], news, {}, NOW, trials={signal: '2026-12-14'})
    assert before[signal]['forward']['omission_minus_signal_gross'] == -.1
    same = replay(quant, [], news, {}, NOW, trials={signal: '2026-12-15'})
    assert same[signal]['forward']['n'] == 0
    assert replay(quant[:2] + quant[3:], [], news, {}, NOW) == {}


def test_pair_must_beat_baseline_after_costs_and_survive_coverage():
    promoter = Promoter(promotion_thresholds({}))
    pair = dict(sessions=60, ic_ci95=[.1, .2], lift_ci95=[.1, .2],
                net_ci95=[.01, .02], net_lift_ci95=[.001, .002])
    trial = dict(params={'period': 21}, after_session='2026-08-03', paired=pair,
                 sessions=61, ic_ci95=[.1, .2])
    row = dict(strategy='rsi', status='candidate', refused_because=[],
               live_review=dict(alternates=['net-of-cost'], objections=[], cleared=True),
               alternate_gates=[dict(id='net-of-cost', would_pass=True)],
               measured=dict(oos_sessions=100, pbo=.1, oos_ic_ci95=[.1, .2],
                             oos_lift_ci95=[.1, .2], oos_net_excess_ci95=[.001, .002]),
               registered_params={'period': 14}, selected_params=trial['params'],
               coverage_sensitivity=dict(verdict_survives=True, cleared=True,
                                         selected_params=trial['params']),
               prospective=[trial])
    edits = promoter.review(row)
    assert not daily.objections(row, edits, promoter)
    assert 'no_promoter_edit' in daily.objections(row, [], promoter)
    pair['net_lift_ci95'][0] = -.001
    row['coverage_sensitivity']['cleared'] = False
    assert set(daily.objections(row, edits, promoter)) == {'net_lift_ci95', 'adjusted_only'}


def test_receipt_failure_withdrawal_and_expiry(tmp_path, monkeypatch):
    row = dict(registered_params={'period': 14}, selected_params={'period': 21},
               recorded_at=NOW.isoformat())
    def collect(root, now, receipt):
        receipt['proposal'] = row
    monkeypatch.setattr(daily, 'collect', collect)
    monkeypatch.setattr(daily, 'evidence', lambda root: (row, []))
    assert daily.write(tmp_path, NOW, True)['action'] == 'compare'
    baseline = row['registered_params']
    assert daily.comparison(tmp_path, NOW, baseline) == row['selected_params']
    assert daily.comparison(tmp_path, NOW + timedelta(hours=37), baseline) is None
    assert daily.comparison(tmp_path, NOW, {}) is None
    assert daily.write(tmp_path, NOW + timedelta(days=1), False)['action'] == 'withdraw'
    assert daily.comparison(tmp_path, NOW + timedelta(days=1), baseline) is None


def test_missing_data_records_hold(tmp_path):
    result = daily.write(tmp_path, NOW, True)
    assert result['action'] == 'hold' and result['failures']
    assert json.loads(next((tmp_path / daily.DIRECTORY).glob('*.json')).read_text()) == result
    assert result['live_permission'] is False
    assert result['action_scope'] == 'research_only'
