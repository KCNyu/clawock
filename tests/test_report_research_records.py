"""Research records: agent findings that postflight can cite."""

from __future__ import annotations

import json

import pytest

from clawock import prose_claims
from clawock.reporting import evidence, research
from clawock.reporting.brief import build_brief


def _context(research_rows=None) -> dict:
    ctx = {
        "market": "hk",
        "phase": "pm",
        "date": "2026-12-11",
        "status": "ok",
        "needs_risk_section": False,
        "holdings": {
            "00100": {
                "ticker": "00100",
                "shares": 10,
                "current_price": 214.4,
                "today_change_pct": 15.02,
            }
        },
        "anomalies": [{"ticker": "00100", "move_pct": 15.02, "reason": "跳空"}],
    }
    if research_rows is not None:
        ctx["research"] = research_rows
    return ctx


def _record(**overrides) -> dict:
    row = {
        "title": "南向资金连续 7 日净买入、合计逾 23 亿港元",
        "publisher": "同花顺财经",
        "published_at": "2026-12-11",
        "url": "https://example.invalid/northbound",
    }
    row.update(overrides)
    return row


def test_normalise_accepts_a_list_or_a_records_envelope_and_drops_uncitable():
    payload = {
        "records": [
            _record(),
            {"title": "只有标题没有出处"},
            {"publisher": "没有标题"},
        ]
    }
    records = research.normalise(payload)
    # A title-only key cannot be a semantic ID (placeholders are ASCII), so an
    # unnamed record falls back to record_<n>; the researcher should send a key.
    assert list(records) == ["record_1"]
    assert records["record_1"]["publisher"] == "同花顺财经"
    keyed = research.normalise({"records": [_record(key="southbound_net_buy")]})
    assert list(keyed) == ["southbound_net_buy"]
    with pytest.raises(research.ResearchError):
        research.normalise({"records": [{"title": "只有标题没有出处"}]})


def test_catalog_exposes_one_cite_token_per_record_and_no_leaf_ids():
    ctx = _context({"southbound": _record()})
    catalog = evidence.build_catalog(ctx)
    assert "research.southbound" in catalog
    assert catalog["research.southbound"]["token"] == "[[/ctx/research/southbound|cite]]"
    assert "南向资金" in catalog["research.southbound"]["value"]
    assert not [ident for ident in catalog if ident.startswith("research.southbound.")]


def test_research_cite_carries_the_reading_as_a_quotation():
    ctx = _context({"southbound": _record()})
    renderer = prose_claims.ClaimRenderer(ctx)
    rendered = renderer.render(
        "南向资金 [[/ctx/research/southbound|cite]]，构成流动性背景。", "报告"
    )
    assert "南向资金连续 7 日净买入、合计逾 23 亿港元" in rendered
    assert "同花顺财经" in rendered
    assert renderer.issues == []


def test_brief_prints_the_record_as_a_cite_token():
    ctx = _context({"southbound": _record()})
    catalog = evidence.build_catalog(ctx)
    brief = build_brief(ctx, catalog, market="hk", phase="pm", budget=3800)
    assert "外部研究事实" in brief
    assert "{{research.southbound}}" in brief
    assert "同花顺财经" in brief


def test_a_record_without_a_publisher_is_not_offered_to_the_writer():
    ctx = _context({"bad": {"title": "没有出处的事实"}})
    catalog = evidence.build_catalog(ctx)
    assert "research.bad" not in catalog


def test_merge_leaves_the_generation_context_untouched():
    ctx = _context()
    merged = research.merge(ctx, {"southbound": _record()})
    assert "research" not in ctx
    assert merged["research"]["southbound"]["publisher"] == "同花顺财经"
