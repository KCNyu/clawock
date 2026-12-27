"""Historical market path with a controlled cross-sectional signal and reversal."""
from datetime import date, datetime, timedelta
import hashlib
import json
from pathlib import Path
import random

from clawock import sessions
from clawock.strategies.plugins import factor_news
from clawock.strategy_lab import lab, ledger, releases
from clawock.strategy_lab.plugins.strategy_scores import StrategyScores

ROOT = Path(__file__).resolve().parents[1]


class Tape:
    def __init__(self):
        market = json.loads((ROOT / 'tests/fixtures/signal_sources/bars.json').read_text())['series']['NVDA']
        self.dates = [date.fromisoformat(b['date']) for b in market]
        for _ in range(40):
            self.dates.insert(0, sessions.previous_trading_day('us', self.dates[0]))
        self.data = {}
        self.features = {}
        rnd = random.Random(421)
        for number in range(12):
            ticker = f'SIM{number}'
            self.data[ticker], self.features[ticker] = [], {}
            level, delayed = 1, [0, 0]
            for i, day in enumerate(self.dates):
                low, mom = rnd.uniform(-.25, .25), rnd.uniform(-.25, .25)
                signed = rnd.choice([-1., 1.])
                self.features[ticker][str(day)] = low, mom, [(.9, signed)]
                delayed.append(.25 * low + .75 * mom + .25 * signed)
                level *= 1 + (.09 if i < 220 else -.09) * delayed.pop(0)
                self.data[ticker].append(dict(date=str(day), close=level * market[max(0, i-40)]['close']))

    def tickers(self):
        return sorted(self.data)

    def series(self, ticker):
        return self.data[ticker][:self.n]

    def leg(self, ticker):
        return 'us'

    def describe(self):
        names = self.tickers()
        return dict(source='simulated split-free paths', adjustment='qfq', tickers=len(names),
                    corporate_actions_adjusted=True, digest=f'sim-{self.n}', left_out={},
                    basis=dict(adjusted=names[:-2], no_action_on_record=names[-2:]),
                    last_sessions={t: self.series(t)[-1]['date'] for t in names})


def test_automatic_adoption_hold_and_rollback(tmp_path, monkeypatch):
    tape = Tape()
    monkeypatch.setenv('CLAWOCK_WORKSPACE', str(tmp_path))
    monkeypatch.delenv('CLAWOCK_DATA_DIR', raising=False)
    monkeypatch.setattr(factor_news, 'features', lambda root: {
        t: {bar['date']: tape.features[t][bar['date']] for bar in tape.series(t)}
        for t in tape.tickers()})
    (tmp_path / 'config').mkdir()
    for file in (lab.CONFIG, Path('config/cost-model.json')):
        (tmp_path / file).write_bytes((ROOT / file).read_bytes())
    config = tmp_path / lab.CONFIG
    kernel = lab.mount(lab.load_rows(config))
    optimizer = kernel.get('optimizer')
    optimizer.bars = tape
    optimizer.settings['bootstrap_samples'] = 300
    store = tmp_path / 'memory/bars'
    store.mkdir(parents=True)
    for n, expected in [(146, 'hold'), (218, 'adopt'), (256, 'rollback')]:
        tape.n = n
        now = datetime.combine(tape.dates[n-1] + timedelta(days=1),
                               datetime.min.time(), sessions.HKT) + timedelta(hours=9)

        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return now.astimezone(tz)

        monkeypatch.setattr(ledger, 'datetime', Clock)
        result = optimizer.run('factor-news', registrations=ledger.registrations())
        result['config_digest'] = hashlib.sha256(config.read_bytes()).hexdigest()
        lab.keep(kernel, result)
        lab.propose(kernel, result)
        receipt = {'input_failures': []}
        releases.publish(tmp_path, now, receipt)
        decision = receipt['releases']['factor-news']
        print(now.date(), decision['action'], decision['reasons'],
              [trial['paired'] for trial in result['prospective']])
        assert decision['action'] == expected
        for t in tape.tickers():
            (store / f'{t}.json').write_text(json.dumps(dict(
                leg='us', bars={b['date']: b for b in tape.series(t)})))
        reading = StrategyScores().read(tmp_path, at=now)
        assert reading['live_permission'] is False
        block = reading['strategies']['factor-news']
        assert block['params'] == decision['to'] and block['ranked'] == 12
        assert 'release_error' not in block
        if expected == 'adopt':
            assert block['params']['news_weight'] > 0
            before = (tmp_path / releases.LOG).read_bytes()
            failed = {'input_failures': ['news_freshness']}
            releases.publish(tmp_path, now, failed)
            assert failed['releases']['factor-news']['action'] == 'hold'
            assert (tmp_path / releases.LOG).read_bytes() == before
        if expected == 'rollback':
            assert block['params'] == result['registered_params']
    log = json.loads((tmp_path / releases.LOG).read_text())
    assert [r['action'] for r in log] == ['adopt', 'rollback']
    assert log[0]['from'] == log[1]['to']
    assert not releases.effective(tmp_path, now)
    log[0]["to"]["news_weight"] = 4
    (tmp_path / releases.LOG).write_text(json.dumps(log))
    block = StrategyScores().read(tmp_path, at=now)["strategies"]["factor-news"]
    assert block["params"] == log[0]["from"] and block["release_error"] == "ValueError"
    assert config.read_bytes() == (ROOT / lab.CONFIG).read_bytes()
    kernel.dispose()


def test_news_cutoff_original_ranks_and_duplicate_cluster(tmp_path):
    folder = tmp_path / 'assets/data'
    folder.mkdir(parents=True)
    day = '2026-12-17'
    ranks = dict(feature_as_of=day, ranks_provenance='recorded_at_snapshot',
                 sector_universe_size=3, sector_neutral_ranks=dict(low_volatility=.2, residual_mom_1m=-.2))
    cross = dict(as_of=day, rows={'MSFT': ranks, 'NVDA': dict(ranks, ranks_provenance='backfill')})
    (folder / 'cross_sectional_factor_history.jsonl').write_text(json.dumps(cross))
    event = dict(ticker='MSFT', event_id='e', novelty_cluster='one', source_reliability=.9,
                 information_signed_score=.8, published_at='2026-12-18T00:00:00Z')
    news = dict(as_of='2026-12-18', observed_at='2026-12-18T01:00:00Z',
                events=[event, dict(event, event_id='duplicate'),
                        dict(event, novelty_cluster='two', published_at='2026-12-18T03:00:00Z')])
    path = folder / 'news_evidence_history.jsonl'
    path.write_text(json.dumps(news))
    values = factor_news.features(tmp_path)
    assert values == {'MSFT': {'2026-12-18': (.2, -.2, [(.9, .8)])}}
    path.write_text(json.dumps(dict(news, observed_at='2026-12-18T02:00:00Z')))
    assert factor_news.features(tmp_path) == {}


def test_news_grid_matches_scalar_with_one_event_pass_per_threshold():
    from clawock.strategy_lab.plugins.walkforward import configurations

    class Events(list):
        scans = 0

        def __iter__(self):
            self.scans += 1
            return super().__iter__()

    configs = configurations(dict(low_vol_weight=[.25, .5, .75], news_weight=[0, .25],
                                  min_reliability=[.8, .5]))
    events = Events([(.8, 1.), (.5, -2.), (.4, .3)])
    bar = dict(features=(.4, .8, events))
    expected = [factor_news.score([bar], params) for params in configs]
    assert events.scans == 12
    events.scans = 0
    step = factor_news.grid_step(configs)
    assert step(bar) == expected
    assert events.scans == 2
    assert step({}) == [None] * len(configs)
