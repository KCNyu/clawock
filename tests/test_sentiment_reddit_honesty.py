"""A mention count that was never fetched must not be published as a number.

The bug these pin (#1237): Reddit's unauthenticated JSON API answered `403` to
every request for the entire recorded life of `sentiment.json` — 87 commits,
2026-05-17 onward, every ticker `0` every day — while three consumers read that
`0` as "nobody is talking about this name". The producer even recorded
`source_status.reddit == 'failed'` correctly; nothing downstream read it.

So the assertions here are mostly about the failure paths, and each one is
driven with data rather than trusted to behave: a green run of the happy path
proves nothing about the branch that only a bad day reaches.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from clawock.decision import packet
from clawock.publish import artifacts


def test_the_validator_refuses_a_number_from_a_source_that_did_not_answer(tmp_path):
    portfolio = tmp_path / 'portfolio.json'
    portfolio.write_text(json.dumps({'portfolios': {
        'us_stocks': {'holdings': [{'ticker': 'RKLX', 'shares': 1}]},
        'hk_stocks': {'holdings': []}}}), encoding='utf-8')
    snapshot = tmp_path / 'sentiment.json'
    payload = {
        'generated_at': datetime.now(timezone.utc).isoformat(),
        'sources': ['reddit-search-rss', 'google-news-rss'],
        'source_status': {'reddit': 'throttled', 'google_news': 'ok'},
        'tickers': [{
            'ticker': 'RKLX', 'name': 'x', 'region': 'us_stocks',
            'reddit_mentions_7d': 0, 'reddit_status': 'throttled',
            'reddit_posts': [], 'google_news_en': [{'title': 't'}],
            'google_news_zh': [],
        }],
    }
    snapshot.write_text(json.dumps(payload), encoding='utf-8')

    with pytest.raises(AssertionError, match='must be null, not a number'):
        artifacts.validate_sentiment(snapshot, portfolio)

    payload['tickers'][0]['reddit_mentions_7d'] = None
    snapshot.write_text(json.dumps(payload), encoding='utf-8')
    artifacts.validate_sentiment(snapshot, portfolio)


def test_the_decision_packet_does_not_turn_an_absent_count_into_zero():
    """`int(x or 0)` is what told the model nobody was talking, for 87 days."""
    assert packet._mention_count(None) is None
    assert packet._mention_count(0) == 0
    assert packet._mention_count(4) == 4

    view = packet._sentiment_view(
        [{'ticker': 'RKLX', 'reddit_mentions_7d': None,
          'reddit_status': 'throttled', 'news_top': []}], 'RKLX', 'RKLX')
    assert view['reddit_mentions_7d'] is None
    assert view['reddit_status'] == 'throttled'
    assert packet._sentiment_view([], 'RKLX', 'RKLX')['coverage'] == 'missing'


def test_the_brief_prints_a_dash_not_a_zero_for_a_count_it_does_not_have():
    """`0 mentions` went out in a published report every day for three months."""
    from clawock.harness import brief_render

    def render(count):
        return brief_render.sentiment_section(
            {'sentiment': {'tickers': [{'ticker': '07226',
                                        'reddit_mentions_7d': count,
                                        'news_top': []}]}}, {})

    assert '0 mentions' in render(0)
    assert 'mentions' not in render(None) and brief_render.MISSING in render(None)


def test_the_brief_prints_the_move_the_preflight_actually_wrote():
    """The producer writes {px_pct, n_sessions}; reading `pct_5d` printed — (#1892)."""
    from clawock.harness import brief_render

    def render(move):
        return brief_render.sentiment_section(
            {'sentiment': {'tickers': [{'ticker': '07226', 'recent_move': move,
                                        'news_top': []}]}}, {})

    assert '近 5 日 +2.3%' in render({'px_pct': 2.3, 'n_sessions': 5})
    assert '近 3 日 -1.0%' in render({'px_pct': -1.0, 'n_sessions': 3})
    assert f'近 5 日 {brief_render.MISSING}' in render(None)
