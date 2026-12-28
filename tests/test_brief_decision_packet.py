"""Contracts for harness-owned analysis and the Pages projection boundary."""
from __future__ import annotations

import json
import copy
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]

from clawock.context import brief as brief_context
from clawock.decision import packet as packet_mod


def _context():
    return {
        "generated_at": "2026-07-28T08:00:00+08:00",
        "date": "2026-07-28",
        "portfolio": {
            "portfolios": {
                "us_stocks": {
                    "holdings": [{
                        "ticker": "LEVX", "name": "2x Example", "shares": 10,
                        "cost_basis": 20, "current_price": 12,
                        "pnl_percent": -40, "today_change_pct": -3,
                        "data_source": "fixture",
                    }]
                },
                "hk_stocks": {
                    "cash_hkd": 2000,
                    "holdings": [{
                        "ticker": "00100", "name": "Example HK", "shares": 100,
                        "lot_size": 20, "current_value": 1100,
                        "cost_basis": 10, "current_price": 11,
                        "pnl_percent": 10, "today_change_pct": 2,
                        "data_source": "fixture",
                    }, {
                        "ticker": "HK2", "name": "Other HK", "shares": 100,
                        "lot_size": 20, "current_value": 1100,
                        "cost_basis": 10, "current_price": 11,
                        "pnl_percent": 10, "today_change_pct": 0,
                        "data_source": "fixture",
                    }]
                },
            }
        },
        "book_totals": {"usd_total_pnl": -10},
        "concentration": {"us": {"hhi": 1}, "hk": {"hhi": 1}},
        "risk_guardrail": {
            "directive": "delever",
            "lev_regime": {
                "us": {
                    "tier": "red",
                    "names": [{"etf": "LEVX", "underlying": "BASE"}],
                },
                "hk": {"tier": "green"},
            },
            "breaches": [],
            "hard_stop_watch": [{
                "ticker": "LEVX",
                "breach_id": "risk-hard",
                "detail": "hard stop",
                "action": "swap to BASE",
                "required_reduction": {
                    "kind": "full_leveraged_position",
                    "minimum_shares": 10,
                    "target_tickers": ["LEVX"],
                    "swap_to": "BASE",
                },
            }],
        },
        "quant_signals": {
            "rows": {
                "BASE": {
                    "status": "fresh", "row_as_of": "2026-07-27",
                    "trend_on": False, "rsi14": 28,
                    "dist_ma200_pct": -12, "pct_52w_range": 9,
                    "stop_distance_pct": -2, "tag": "趋势OFF",
                    "note": "LEVX 的标的",
                },
                "00100": {
                    "status": "fresh", "row_as_of": "2026-07-28",
                    "trend_on": True, "rsi14": 55,
                    "dist_ma200_pct": 8, "pct_52w_range": 70,
                    "stop_distance_pct": 5, "tag": "趋势ON",
                    "technical_setups": [{
                        "setup_id": "trend_pullback", "label": "趋势回踩",
                        "campaign_id": "trend_pullback:2026-07-28",
                        "entry_type": "price_above", "entry_price": 11,
                        "invalidation_price": 9.5, "max_tranches": 2,
                        "tranche_pct_of_position": 0.1,
                        "detail": "reclaim",
                    }],
                },
            }
        },
        "cross_sectional_factor": {
            "activation": {"usable_for_decisions": False},
            "held_rankings": {
                "BASE": {
                    "feature_as_of": "2026-07-27",
                    "composite_score": 0.4,
                    "factor_coverage_pct": 90,
                    "usable_for_decisions": False,
                }
            },
        },
        "peer_residual": {
            "rule_activation": {"active": False},
            "held": {
                "BASE": {
                    "feature_as_of": "2026-07-27",
                    "residual_blend_1d": 0.1,
                    "usable_for_decisions": False,
                }
            },
        },
        "sentiment": {
            "tickers": [{
                "ticker": "BASE",
                "reddit_mentions_7d": 4,
                "news_top": ["headline one", "headline two"],
            }]
        },
        "news_evidence_graph": {
            "events": [{
                "event_id": "evt_good",
                "ticker": "00100",
                "headline": "primary event",
                "actionable_escalation": True,
            }, {
                # Real, reported, but not escalated — the common case. Most
                # events on a given day look like this one, not like evt_good.
                "event_id": "evt_quiet",
                "ticker": "00100",
                "headline": "quarterly results, no escalation",
                "actionable_escalation": False,
            }]
        },
        "integrity": {"ok": True, "error_count": 0, "warn_count": 0},
        "thesis_registry": {
            "status": "ready",
            "theses": {"00100": {
                "status": "resolved", "thesis_id": "thesis-hk",
                "state": "intact", "checked_at": "2026-07-28T00:00:00Z",
            }},
        },
    }


def _compiled():
    context = _context()
    generation = brief_context.compute_generation_id(context)
    return packet_mod.compile_packet(context, generation)


def _valid_overlay(packet):
    overlay = packet_mod.judgment_template(packet)
    overlay["portfolio_assessment"] = "风险规则优先。"
    overlay["portfolio_counterargument"] = "反方认为超卖可能快速反弹。"
    for row in overlay["ticker_judgments"]:
        row["assessment"] = "结构化信号支持当前判断。"
        row["counterargument"] = "短线可能反向波动。"
        row["rationale"] = "在趋势和风险约束冲突时优先风险。"
        row["falsifier"] = "突破失效或一手证据转负。"
        row["next_evidence"] = "下一时段价格确认与发行人披露。"
        row["fundamentals"] = "最新披露期营收与利润率无转向。"
        row["cross_market"] = "跟随指数，未见背离。"
        row["sentiment_read"] = "热度低，无硬催化。"
        row["peer_read"] = "板块内中位，不构成换股理由。"
    overlay["narrative"] = {
        "regime_read": "两地趋势 OFF，杠杆上限收紧。",
        "bull": "超卖叠加硬催化，最坏定价已部分吃掉。",
        "bear": "纪律未执行是最大风险，β 放大回撤。",
        "devils_advocate": "最强共识建立在单一情绪来源上，不可重复。",
        "attacked_consensus": "板块仍有 alpha 这条共识",
        "risk_voice_first": "conservative",
        "aggressive": "留一半敞口赌反弹。",
        "conservative": "波动与回撤三条都破阈值，硬闸今天必须执行。",
        "neutral": "硬闸执行，其余维持持有。",
        "sector_read": "板块内部分化，持仓落后龙头。",
        "macro_read": "指数小幅向下但不构成 regime 切换。",
        "calibration_read": "risk_rule 是唯一 edge 显著的方向。",
        "next_session": ["开盘后确认成交", "收盘前复核杠杆敞口"],
        "data_holes": ["财报公告日未确认"],
    }
    return overlay


def test_compiler_owns_proxy_join_risk_status_and_action_bounds():
    packet = _compiled()
    lev = packet["tickers"]["LEVX"]
    hk = packet["tickers"]["00100"]

    assert lev["technical"]["source_ticker"] == "BASE"
    assert lev["technical"]["is_proxy"] is True
    assert lev["technical"]["rsi_state"] == "oversold"
    assert lev["status"] == {
        "rank": 0, "label": "止损/换1x", "state": "critical",
    }
    assert lev["constraints"]["allowed_actions"] == ["cut"]
    assert lev["constraints"]["max_sell_shares"] == 10

    assert hk["status"]["label"] == "趋势ON"
    assert "cut" in hk["constraints"]["allowed_actions"]
    assert hk["constraints"]["actionable_evidence_ids"] == ["evt_good"]
    assert hk["execution"]["lot_size"] == 20
    assert hk["constraints"]["min_tranche_shares"] == 20
    assert hk["constraints"]["max_add_shares"] % 20 == 0
    assert "add_only_on_trigger" in hk["constraints"]["allowed_actions"]
    assert hk["quant"]["add_authority"]["tier"] == "none"
    # The summary has its own budget: it is the brief's always-resident input and
    # grows with the book, unlike a per-ticker section query.
    assert len(
        json.dumps(packet_mod.summary_view(packet), ensure_ascii=False).encode()
    ) < packet_mod.MAX_SUMMARY_BYTES


def _exploration_context():
    """Context where 00100 reaches `exploration` authority through the
    factor/peer/information payloads (used by the #666 zero-value contract)."""
    context = _context()
    context["cross_sectional_factor"] = {
        "activation": {"usable_for_decisions": False},
        "live_rankings": {"00100": {
            "feature_as_of": "2026-07-28", "market_percentile": 0.9,
            "sector_universe_size": 6, "factor_coverage_pct": 95,
            "usable_for_decisions": False,
        }},
    }
    context["peer_residual"] = {
        "rule_activation": {},
        "live": {"00100": {
            "feature_as_of": "2026-07-28",
            "triggered_rules": ["leader_continuation"],
            "available_peer_count": 5, "usable_for_decisions": False,
        }},
    }
    context["news_evidence_graph"]["information_overlay"] = {
        "as_of": "2026-07-28T08:00:00+08:00",
        "status": "warming_up", "usable_for_decisions": False,
        "activation": {"blockers": ["history_dates"]},
        "tickers": {"00100": {
            "status": "warming_up", "usable_for_decisions": False,
            "signed_score": 0.12, "attention_rank": 0.9,
            "attention_acceleration": 2.0, "attention_event_count": 1,
            "attention_source_type_count": 1,
            "attention_components": [{"event_id": "attention-1"}],
            "event_components": [{
                "event_id": "positive-1", "direction": 1,
                "novelty": 1, "reliability": 0.9,
                "price_nonreaction": 1,
            }],
        }},
    }
    context["quant_signals"]["rows"]["00100"].update(
        close=11, ma20=10, prior_5d_high=11.2, prior_5d_low=9.5,
        chandelier_stop=9.8,
    )
    return context


def test_production_factor_and_peer_keys_reach_add_authority():
    context = _exploration_context()

    packet = packet_mod.compile_packet(
        context, brief_context.compute_generation_id(context)
    )
    row = packet["tickers"]["00100"]

    assert row["quant"]["add_authority"]["tier"] == "exploration"
    assert row["quant"]["add_authority"]["evidence_families"] == [
        "price_relative", "point_in_time_information",
    ]
    assert any(
        setup["setup_id"] == "alpha_confirmation"
        for setup in row["technical"]["setups"]
    )
    # This 20-share lot is 10% of the tiny fixture book, above the separate 3%
    # hard exploration envelope, so it may not masquerade as a 2.5% sample.
    assert row["execution"]["max_add_shares"] == 0
    assert "tranche_below_market_unit" in row["execution"]["blockers"]


def test_the_authority_reads_the_components_and_the_packet_does_not_store_them():
    """Trim at storage, never at computation.

    `classify_authority` reads `event_components` to find the positive events
    that authorise an add and both lists to collect the evidence ids it cites,
    so a fix that stripped them inside `_information_view` would quietly
    withdraw the authority instead of shrinking the packet. This asserts both
    halves at once: the exploration tier is still granted off `positive-1`, and
    the stored row carries none of the arithmetic that granted it.

    Why it matters that they are gone (#1039 tiered the same two lists out of
    the ledger for the same reason): on the 2026-09-04 book they were 17,969 of
    93,780 bytes against a 98,304 hard cap — 95.4% full, one holding from the
    `ValueError` that took the pre-open brief down on 2026-08-17. Their
    canonical store is `assets/data/news_evidence_graph.json`, committed daily.
    """
    context = _exploration_context()

    packet = packet_mod.compile_packet(
        context, brief_context.compute_generation_id(context)
    )
    row = packet["tickers"]["00100"]
    authority = row["quant"]["add_authority"]

    assert authority["tier"] == "exploration", (
        "the components were withdrawn before the decision that reads them")
    assert "point_in_time_information" in authority["evidence_families"]
    # The ids the decision cited survive; the rows it read them from do not.
    assert "positive-1" in authority["information_event_ids"]
    assert "attention-1" in authority["information_event_ids"]
    for cold_key in packet_mod.INFORMATION_COLD_KEYS:
        assert cold_key not in row["information"], (
            f"{cold_key} is back in the stored packet; it is per-event "
            f"arithmetic with no reader of the stored copy, and the packet is "
            f"the one place where bytes are a hard cap")
    # Everything a reader of the stored packet uses is still there.
    for kept in ("signed_score", "attention_rank", "attention_acceleration",
                 "attention_event_count", "attention_source_type_count",
                 "status", "usable_for_decisions"):
        assert kept in row["information"]


def test_every_structured_section_of_a_row_can_be_asked_for_on_its_own():
    """A dimension with no section is a dimension nobody narrows to.

    `SECTIONS` was hand-kept in the tool layer and had drifted to seven of the
    twelve structured keys a row carries. `information` was the expensive one:
    `summary_view` does not project it either, so the only way to read a
    ticker's information state was the whole-row query that both the tool
    description ("Prefer a section") and SKILL.md ("需要单一维度时必须带
    --section") tell the agent not to make. `history` arrived with #1349 and
    was never added either.
    """
    from clawock.tools import context_tools

    context = _exploration_context()
    packet = packet_mod.compile_packet(
        context, brief_context.compute_generation_id(context)
    )
    row = packet["tickers"]["00100"]
    structured = {key for key, value in row.items()
                  if isinstance(value, (dict, list))}

    assert set(packet_mod.QUERYABLE_SECTIONS) == structured, (
        "a compiled row and the queryable sections have drifted: "
        f"unqueryable={sorted(structured - set(packet_mod.QUERYABLE_SECTIONS))} "
        f"unbuilt={sorted(set(packet_mod.QUERYABLE_SECTIONS) - structured)}")
    # And the tool layer must not keep a second copy of the answer.
    assert context_tools.SECTIONS is packet_mod.QUERYABLE_SECTIONS


def test_the_summary_the_model_reads_is_unchanged_by_the_trim():
    """The components were never in the resident input, which is why dropping
    them buys headroom without taking anything off the model's desk."""
    context = _exploration_context()
    packet = packet_mod.compile_packet(
        context, brief_context.compute_generation_id(context)
    )
    summary = packet_mod.summary_view(packet)

    assert "information" not in summary["tickers"][0], (
        "if the summary ever projects `information`, the cold keys have to be "
        "reconsidered along with it")


def test_exploration_max_book_pct_zero_means_zero_exploration_budget():
    """#666: `exploration_max_book_pct: 0` (0 = 封死探索敞口) is legal config;
    `X or DEFAULT` would silently swallow it into 0.03."""
    context = _exploration_context()
    add_policy = json.loads(
        (ROOT / "config" / "add-alpha-policy.json").read_text(encoding="utf-8"))
    add_policy["exploration_max_book_pct"] = 0
    context["add_alpha_policy"] = add_policy

    packet = packet_mod.compile_packet(
        context, brief_context.compute_generation_id(context)
    )
    execution = packet["tickers"]["00100"]["execution"]

    assert execution["exploration_budget_value"] == 0.0
    assert execution["max_add_value"] == 0


def test_one_us_share_can_collect_exploration_inside_the_hard_book_cap():
    execution = packet_mod._execution_view(
        {"shares": 2, "current_price": 100, "current_value": 200},
        "US", 10_000, 1_000,
        {"setups": [{"tranche_pct_of_position": 0.025}]},
        {"state": "unknown"}, False,
        authority_tier="exploration", exploration_max_book_pct=0.03,
    )

    assert execution["max_add_shares"] == 1
    assert execution["max_add_value"] == 100


def test_a_cold_start_slice_is_budgeted_like_exploration_not_sized_like_validated():
    """Cloud review F17: `exploration_cold_start` fell into the validated
    branch, `max(lot, rounded)`, so a unit the exploration budget refuses was
    still suggested — the least validated tier sized the most loosely."""
    def view(tier):
        return packet_mod._execution_view(
            {"shares": 2, "current_price": 400, "current_value": 800},
            "US", 10_000, 1_000,
            {"setups": [{"tranche_pct_of_position": 0.0125}]},
            {"state": "unknown"}, False,
            authority_tier=tier, exploration_max_book_pct=0.03,
        )

    # One 400 unit is above the 300 budget (3% of 10,000): neither exploration
    # tier may suggest it; validated keeps its one-unit minimum.
    assert view("exploration")["max_add_shares"] == 0
    assert view("exploration_cold_start")["max_add_shares"] == 0
    assert view("validated")["max_add_shares"] == 1


def test_packet_is_deterministic_and_manifest_hash_bound(tmp_path):
    context = {
        "fx": {"rate": 7.84},
        "portfolio_path": "portfolio.json",
        "snapshot_path": "memory/snapshots/2026-07-28.json",
        "lookthrough_exposure": {},
        "risk_discipline": {},
        "integrity": {"ok": True},
        "thesis_registry": {},
        "research_surface": {},
        "issues": [],
        **_context(),
    }
    generation = brief_context.compute_generation_id(context)
    packet = packet_mod.compile_packet(context, generation)
    audit_path = tmp_path / "brief-context-2026-07-28.json"

    stamped, manifest = brief_context.write_run_bundle(
        context,
        audit_path,
        tool_artifacts={"decision_packet": packet},
    )
    manifest_path = Path(manifest["manifest_path"])
    assert packet_mod.read_packet(manifest_path) == packet
    assert brief_context.validate_run_bundle(audit_path, manifest_path) == []
    assert stamped["generation_id"] == generation

    tool_path = Path(manifest["tools"]["decision_packet"]["path"])
    tool_path.write_text(tool_path.read_text() + " ", encoding="utf-8")
    assert any(
        "tool artifact hash" in issue
        for issue in brief_context.validate_run_bundle(audit_path, manifest_path)
    )


def test_judgment_schema_allows_opinions_but_rejects_market_fields():
    packet = _compiled()
    overlay = _valid_overlay(packet)
    assert packet_mod.validate_judgment_overlay(packet, overlay) == []

    overlay["ticker_judgments"][0]["rsi14"] = 28
    issues = packet_mod.validate_judgment_overlay(packet, overlay)
    assert any("unknown fields" in issue and "rsi14" in issue for issue in issues)

    overlay = _valid_overlay(packet)
    overlay["context_generation_id"] = "stale"
    assert any(
        "generation" in issue
        for issue in packet_mod.validate_judgment_overlay(packet, overlay)
    )


def test_judgment_may_nominate_a_candidate_the_policy_did_not():
    """The add policy nominates on tier or early trend; the judgment may
    nominate another name. That is a departure to show, not an error (#2842)."""
    packet = _compiled()
    overlay = _valid_overlay(packet)
    assert packet_mod.judgment_departures(packet, overlay) == []
    lev = next(row for row in overlay["ticker_judgments"] if row["ticker"] == "LEVX")
    lev["disposition"] = "candidate"

    assert packet_mod.validate_judgment_overlay(packet, overlay) == []
    assert packet_mod.judgment_departures(packet, overlay) == ["LEVX"]


def test_judgment_prose_may_not_carry_layout():
    """The report is rendered from these fields, so markdown in them is not a
    style preference — a pipe lands inside a table cell the harness is drawing.
    """
    packet = _compiled()

    for field, value in (
        ("assessment", "多头 | 空头 各执一词"),
        ("rationale", "**硬闸优先**"),
        ("falsifier", "- 收复 200 线"),
    ):
        overlay = _valid_overlay(packet)
        overlay["ticker_judgments"][0][field] = value
        issues = packet_mod.validate_judgment_overlay(packet, overlay)
        assert any(field in issue and "harness writes the layout" in issue
                   for issue in issues), f"{field} accepted layout: {value!r}"


def test_judgment_narrative_is_required_and_named():
    packet = _compiled()

    overlay = _valid_overlay(packet)
    overlay["narrative"]["bear"] = ""
    assert any("narrative bear must be non-empty" in issue
               for issue in packet_mod.validate_judgment_overlay(packet, overlay))

    overlay = _valid_overlay(packet)
    overlay["narrative"]["risk_voice_first"] = "judge"
    assert any("risk_voice_first" in issue
               for issue in packet_mod.validate_judgment_overlay(packet, overlay))

    overlay = _valid_overlay(packet)
    overlay["narrative"]["tier4"] = "额外一层"
    assert any("narrative unknown fields" in issue and "tier4" in issue
               for issue in packet_mod.validate_judgment_overlay(packet, overlay))

    overlay = _valid_overlay(packet)
    overlay["narrative"]["next_session"] = []
    assert any("next_session must hold 1-8 entries" in issue
               for issue in packet_mod.validate_judgment_overlay(packet, overlay))


def test_judgment_rejects_a_deterministic_candidate_without_removing_the_hint():
    context = _context()
    context["quant_signals"]["rows"]["00100"].update({
        "trend_on": None, "close": 11, "prior_20d_high": 10, "zscore20": 1,
    })
    context["peer_residual"]["held"]["00100"] = {
        "feature_as_of": "2026-07-28", "residual_blend_5d": .2,
        "peer_dispersion_5d": .05, "available_peer_count": 4,
    }
    packet = packet_mod.compile_packet(
        context, brief_context.compute_generation_id(context)
    )
    overlay = _valid_overlay(packet)
    hk = next(row for row in overlay["ticker_judgments"] if row["ticker"] == "00100")
    hk["disposition"] = "reject"

    assert packet_mod.validate_judgment_overlay(packet, overlay) == []
    projection = packet_mod.compile_pages_projection(packet, overlay)
    row = next(row for row in projection["tickers"] if row["ticker"] == "00100")
    candidate = next(
        row for row in projection["add_campaign"]["candidates"]
        if row["ticker"] == "00100"
    )
    assert row["candidate_disposition"]["effective"] == "reject"
    assert candidate["early_trend"]["observed"] is True


def test_short_history_is_unknown_not_trend_off():
    context = _context()
    context["quant_signals"]["rows"]["00100"].update({
        "trend_on": None, "tag": "趋势OFF · z+2.1σ极端",
    })

    row = packet_mod.compile_packet(
        context, brief_context.compute_generation_id(context)
    )["tickers"]["00100"]

    assert row["technical"]["trend"] == "unknown"
    assert "趋势未知" in row["technical"]["tag"]
    assert row["status"]["label"] == "趋势未知·短历史"


def test_invalid_overlay_cannot_corrupt_deterministic_pages_rows(tmp_path):
    packet = _compiled()
    overlay = _valid_overlay(packet)
    overlay["ticker_judgments"][0]["current_price"] = 999999
    overlay_path = tmp_path / "judgment.json"
    output_path = tmp_path / "brief_projection.json"
    overlay_path.write_text(json.dumps(overlay), encoding="utf-8")

    projection, issues = packet_mod.write_pages_projection(
        packet, overlay_path, output_path
    )
    assert issues
    assert projection["judgment_status"] == "invalid"
    assert all(row["judgment"] is None for row in projection["tickers"])
    lev = next(row for row in projection["tickers"] if row["ticker"] == "LEVX")
    assert lev["facts"]["pnl_pct"] == -40
    assert lev["status"]["label"] == "止损/换1x"
    assert json.loads(output_path.read_text()) == projection


def test_pages_projection_write_never_emits_bare_nan(tmp_path):
    """#3477: a browser rejects `NaN`/`Infinity`; the projection writer now
    takes the same safe-JSON path as every other published JSON document."""
    target = tmp_path / "brief_projection.json"
    packet_mod._atomic_write(target, {"v": float("nan"), "ok": 1})
    raw = target.read_text(encoding="utf-8")
    assert "NaN" not in raw and "Infinity" not in raw
    parsed = json.loads(raw, parse_constant=lambda token: (_ for _ in ()).throw(
        ValueError(token)))
    assert parsed == {"v": None, "ok": 1}


def test_pages_projection_exposes_add_campaign_without_raw_run_card_inputs():
    context = _context()
    context["cross_sectional_factor"] = {
        "activation": {"usable_for_decisions": False},
        "live_rankings": {"00100": {
            "feature_as_of": "2026-07-28", "market_percentile": 0.9,
            "sector_universe_size": 6, "factor_coverage_pct": 95,
            "usable_for_decisions": False,
        }},
    }
    context["news_evidence_graph"]["information_overlay"] = {
        "as_of": "2026-07-28T08:00:00+08:00", "status": "warming_up",
        "usable_for_decisions": False, "activation": {"blockers": []},
        "tickers": {"00100": {
            "status": "warming_up", "usable_for_decisions": False,
            "signed_score": 0.2, "event_components": [{
                "event_id": "positive-1", "direction": 1, "novelty": 1,
                "reliability": 0.9, "price_nonreaction": 1,
            }],
        }},
    }
    packet = packet_mod.compile_packet(
        context, brief_context.compute_generation_id(context)
    )
    card = {
        "run_id": "add_alpha_walkforward-fixture", "generated_at": "now",
        "reproduction_key": "sha256:fixture", "inputs": [{"raw": "vendor"}],
        "params": {"policy_version": 2, "parameter_fit": "none"},
        "metrics": {
            "us": {"interaction": {
                "t1": {"n": 4, "n_dates": 4, "n_tickers": 1,
                       "mean_return": 0.03, "hit_rate": 1, "status": "collecting"},
                "t5": {"n": 0, "status": "collecting"},
                "t20": {"n": 0, "status": "collecting"},
            }},
            "hk": {"interaction": {
                horizon: {"n": 0, "status": "collecting"}
                for horizon in ("t1", "t5", "t20")
            }},
            "coverage": {
                "factor_dates": 11, "information_dates": 12,
                "overlap_dates": 10, "prospective_information_dates": 0,
                "authority_classifications": {"none": 186, "exploration": 6,
                                               "validated": 0},
                "claim": "diagnostic_not_validated_alpha",
                "early_trend": {"observed_candidates": 5},
            },
            "early_trend": {
                "us": {"observed": {
                    "t1": {"n": 3, "mean_return": .02, "hit_rate": .67,
                           "status": "collecting"},
                    "t5": {"n": 2, "mean_return": .04, "hit_rate": 1,
                           "status": "collecting"},
                }},
                "hk": {"observed": {
                    "t1": {"n": 1, "mean_return": -.01, "hit_rate": 0,
                           "status": "collecting"},
                    "t5": {"n": 0, "status": "collecting"},
                }},
            },
        },
    }

    projection = packet_mod.compile_pages_projection(
        packet, add_alpha_run_card=card
    )
    campaign = projection["add_campaign"]
    assert campaign["status"] == "current"
    assert campaign["diagnostics"]["held_names"] == 3
    assert [row["ticker"] for row in campaign["candidates"]] == [
        "00100", "HK2", "LEVX",
    ]
    hk = next(row for row in campaign["candidates"] if row["ticker"] == "00100")
    assert "price_relative" in hk["evidence_families"]
    assert set(hk) >= {
        "state", "tier", "source_ticker", "is_proxy", "sources", "evidence_families",
        "authority_blockers", "execution_blockers", "entry_price",
        "invalidation_price", "target_tranche_level", "max_add_shares",
    }
    run_card = campaign["run_card"]
    assert run_card["markets"]["us"]["t1"]["n"] == 4
    assert run_card["markets"]["hk"]["t20"]["status"] == "collecting"
    assert run_card["coverage"]["prospective_information_dates"] == 0
    assert run_card["coverage"]["early_trend"]["observed_candidates"] == 5
    assert run_card["early_trend"]["us"]["observed"]["t1"]["n"] == 3
    assert "inputs" not in run_card


def test_candidate_diagnostics_deduplicate_proxy_and_underlying_as_one_idea():
    context = _context()
    context["portfolio"]["portfolios"]["us_stocks"]["holdings"].append({
        "ticker": "BASE", "name": "Underlying", "shares": 10,
        "cost_basis": 10, "current_price": 11, "current_value": 110,
    })
    for ticker in ("BASE",):
        context["quant_signals"]["rows"][ticker] = {
            "status": "fresh", "row_as_of": "2026-07-28", "trend_on": None,
            "close": 11, "prior_20d_high": 10, "zscore20": 2.1,
        }
    context["peer_residual"]["held"]["BASE"] = {
        "feature_as_of": "2026-07-28", "residual_blend_5d": .2,
        "peer_dispersion_5d": .05, "available_peer_count": 4,
    }

    diagnostics = packet_mod.compile_packet(
        context, brief_context.compute_generation_id(context)
    )["add_alpha_diagnostics"]

    assert diagnostics["observed_candidate_count"] == 2
    assert diagnostics["observed_idea_count"] == 1


def test_early_exploration_reports_its_real_tranche_and_evidence_families():
    context = _context()
    context["quant_signals"]["rows"]["00100"].update({
        "trend_on": None, "close": 11, "prior_20d_high": 10,
        "prior_5d_low": 9.5, "ma20": 10, "zscore20": 1,
    })
    context["peer_residual"]["held"]["00100"] = {
        "feature_as_of": "2026-07-28", "residual_blend_5d": .2,
        "peer_dispersion_5d": .05, "available_peer_count": 4,
    }
    context["news_evidence_graph"]["events"][0].update({
        "source_type": "issuer_announcement", "impact_direction": "positive",
    })
    # This case is about the EARLY lane, which is the path a name takes when
    # `classify_authority` refuses it. The 2026-09-05 cold-start relief gives a
    # single-family name a half-slice instead of a refusal, which would route
    # this fixture through the authority lane and never reach the assertions
    # below. Turning it off states which of the two lanes is under test rather
    # than leaving the answer to whichever feature shipped last.
    context.setdefault("add_alpha_policy", dict(packet_mod._add_alpha_policy(context)))
    context["add_alpha_policy"]["cold_start_single_family_enabled"] = False
    packet = packet_mod.compile_packet(
        context, brief_context.compute_generation_id(context)
    )
    row = next(
        row for row in packet["add_alpha_diagnostics"]["candidates"]
        if row["ticker"] == "00100"
    )

    assert row["state"] == "exploration_ready"
    assert row["target_tranche_level"] == .25
    # `close 11 > prior_20d_high 10` with `zscore20 1` is a clean, un-overheated
    # breakout, so #1086's third family fires here too. That this fixture — built
    # for a different purpose — lights it up end-to-end through `compile_packet`
    # is the evidence that the classifier is actually handed the price trend,
    # rather than merely having grown a parameter nobody passes.
    assert row["evidence_families"] == [
        "point_in_time_information", "price_relative", "technical_breakout",
    ]
    assert row["entry_price"] == 11


def test_pages_projection_names_a_packet_that_predates_add_policy():
    packet = _compiled()
    packet.pop("add_alpha_diagnostics")
    packet.pop("add_alpha_policy")

    campaign = packet_mod.compile_pages_projection(packet)["add_campaign"]

    assert campaign["status"] == "pre_policy_packet"
    assert campaign["diagnostics"] is None
    assert campaign["candidates"] == []


def test_plan_is_constrained_by_harness_actions_evidence_and_inventory():
    packet = _compiled()
    good = {
        "decisions": [{
            "ticker": "LEVX",
            "action": "cut",
            "driven_by": "risk_rule",
            "evidence_event_id": None,
            "size": {"shares": 10},
        }]
    }
    assert packet_mod.validate_plan_constraints(good, packet) == []

    bad = {
        "decisions": [{
            "ticker": "LEVX",
            "action": "add_only_on_trigger",
            "driven_by": "catalyst",
            "evidence_event_id": "evt_fake",
            "size": {"shares": 11},
        }]
    }
    issues = packet_mod.validate_plan_constraints(bad, packet)
    # A hard stop is in force: only the cut is open. And the event is invented.
    assert any("is not open on this name" in issue and "AUTH_OBLIGATION_IN_FORCE" in issue
               for issue in issues)
    assert any("does not match any event" in issue and "FACT_UNKNOWN_EVENT" in issue
               for issue in issues)


def test_technical_add_requires_approved_trigger_and_hk_board_lot():
    packet = _compiled()
    good = {"decisions": [{
        "ticker": "00100", "strategy_id": "tactical_entry",
        "action": "add_only_on_trigger", "driven_by": "technical",
        "evidence_event_id": None,
        "condition": {"type": "price_above", "price": 11},
        "technical_setup_id": "trend_pullback",
        "technical_campaign_id": "trend_pullback:2026-07-28",
        "invalidation_price": 9.5,
        "tranche_number": 1,
        "size": {"shares": 20},
    }]}
    assert packet_mod.validate_plan_constraints(good, packet) == []

    odd_lot = json.loads(json.dumps(good))
    odd_lot["decisions"][0]["size"]["shares"] = 21
    issues = packet_mod.validate_plan_constraints(odd_lot, packet)
    assert any("board-lot multiple" in issue for issue in issues)

    # A different entry is a different strategy, not an arithmetic error: it
    # is filed, with the registered setup's objection on the record (#2842).
    own_entry = json.loads(json.dumps(good))
    own_entry["decisions"][0]["condition"]["price"] = 10.5
    assert packet_mod.validate_plan_constraints(own_entry, packet) == []
    review = packet_mod.bind_policy_review(own_entry, packet)["decisions"][0]["policy_review"]
    assert review["agrees_with_policy"] is False
    assert [item["code"] for item in review["objections"]] == [
        "STRAT_ENTRY_DIFFERS_FROM_SETUP"]
    agreed = packet_mod.bind_policy_review(good, packet)["decisions"][0]["policy_review"]
    assert agreed["agrees_with_policy"] is True and agreed["objections"] == []


def test_leveraged_or_broken_thesis_never_gets_add_authority():
    context = _context()
    context["quant_signals"]["rows"]["BASE"]["technical_setups"] = [{
        "setup_id": "confirmed_breakout", "label": "breakout",
        "entry_type": "price_above", "entry_price": 12,
        "invalidation_price": 10, "max_tranches": 2,
        "tranche_pct_of_position": 0.1, "detail": "breakout",
    }]
    context["thesis_registry"]["theses"]["00100"]["state"] = "broken"
    packet = packet_mod.compile_packet(
        context, brief_context.compute_generation_id(context)
    )

    assert not any(
        action.startswith("add_")
        for action in packet["tickers"]["LEVX"]["constraints"]["allowed_actions"]
    )


def test_unknown_registry_leveraged_name_is_blocked_without_a_risk_breach():
    context = _context()
    context["risk_guardrail"]["hard_stop_watch"] = []
    context["quant_signals"]["rows"]["BASE"]["technical_setups"] = [{
        "setup_id": "confirmed_breakout", "label": "breakout",
        "entry_type": "price_above", "entry_price": 12,
        "invalidation_price": 10, "max_tranches": 2,
        "tranche_pct_of_position": 0.1, "detail": "breakout",
    }]

    packet = packet_mod.compile_packet(
        context, brief_context.compute_generation_id(context)
    )

    assert "leveraged_requires_validated_evidence" in (
        packet["tickers"]["LEVX"]["execution"]["blockers"]
    )
    assert not any(
        action.startswith("add_")
        for action in packet["tickers"]["LEVX"]["constraints"]["allowed_actions"]
    )


def test_book_cluster_blocks_adds_only_for_its_target_members():
    context = _context()
    context["risk_guardrail"]["breaches"] = [{
        "type": "factor_concentration", "leg": "BOOK", "severity": "high",
        "detail": "measured cluster", "action": "reduce cluster",
        "required_reduction": {"target_tickers": ["00100"]},
    }]

    packet = packet_mod.compile_packet(
        context, brief_context.compute_generation_id(context)
    )

    assert "add_only_on_trigger" not in (
        packet["tickers"]["00100"]["constraints"]["allowed_actions"]
    )
    assert packet["tickers"]["HK2"]["risk"] == []


def test_open_add_order_blocks_duplicate_tranche():
    context = _context()
    context["open_decisions"] = {"open": [{
        "ticker": "00100", "action": "add_only_on_trigger",
        "execution_status": "unknown",
    }]}

    packet = packet_mod.compile_packet(
        context, brief_context.compute_generation_id(context)
    )
    hk = packet["tickers"]["00100"]

    assert "open_add_order" in hk["execution"]["blockers"]
    assert "add_only_on_trigger" not in hk["constraints"]["allowed_actions"]


def test_open_add_ledger_error_blocks_every_new_tranche():
    context = _context()
    context["open_decisions"] = {
        "open_add_tickers": [],
        "open_add_gate_error": "OSError: ledger unreadable",
    }

    packet = packet_mod.compile_packet(
        context, brief_context.compute_generation_id(context)
    )

    assert "open_add_order" in packet["tickers"]["00100"]["execution"]["blockers"]
    assert "add_only_on_trigger" not in (
        packet["tickers"]["00100"]["constraints"]["allowed_actions"]
    )


def test_completed_tranches_exhaust_setup_authority():
    context = _context()
    context["technical_setup_usage"] = {
        "00100": {"trend_pullback:2026-07-28": 2}
    }

    packet = packet_mod.compile_packet(
        context, brief_context.compute_generation_id(context)
    )
    setup = packet["tickers"]["00100"]["technical"]["setups"][0]

    assert setup["remaining_tranches"] == 0
    assert setup["next_tranche_number"] is None
    assert "add_only_on_trigger" not in (
        packet["tickers"]["00100"]["constraints"]["allowed_actions"]
    )
    assert not any(
        action.startswith("add_")
        for action in packet["tickers"]["00100"]["constraints"]["allowed_actions"]
    )


def test_add_room_solves_the_post_trade_60_percent_boundary(monkeypatch):
    # The room arithmetic under a target below the whole leg (60% until 2026-10-11).
    monkeypatch.setattr("clawock.decision.add_policy.TARGET_MAX_PCT", 60.0)
    context = _context()
    hk_book = context["portfolio"]["portfolios"]["hk_stocks"]
    hk_book["cash_hkd"] = 10_000
    hk_book["holdings"][0].update(
        shares=100, current_price=5, current_value=500, lot_size=20,
    )
    hk_book["holdings"][1].update(
        shares=100, current_price=5, current_value=500, lot_size=20,
    )

    packet = packet_mod.compile_packet(
        context, brief_context.compute_generation_id(context)
    )
    execution = packet["tickers"]["00100"]["execution"]

    # (500 + 250) / (1_000 + 250) == 60%; cash is only an affordability cap.
    # Concentration room and one-tranche authority are distinct. The setup only
    # authorizes 10% of the existing 100 shares = one 20-share board lot.
    assert execution["position_room_shares"] == 40
    assert execution["max_add_shares"] == 20
    assert execution["max_tranche_shares"] == 20
    assert (500 + execution["position_room_value"]) / (
        1_000 + execution["position_room_value"]
    ) < 0.60
    next_lot_value = execution["position_room_value"] + 20 * 5
    assert (500 + next_lot_value) / (1_000 + next_lot_value) > 0.60


def test_inactive_and_active_information_only_resize_existing_authority():
    context = _context()
    base = packet_mod.compile_packet(
        context, brief_context.compute_generation_id(context)
    )["tickers"]["00100"]
    assert base["execution"]["information_overlay"]["sizing_multiplier"] == 1

    context["news_evidence_graph"]["information_overlay"] = {
        "as_of": "2026-07-28T08:00:00+08:00",
        "status": "active", "usable_for_decisions": True,
        "activation": {"blockers": []},
        "tickers": {"00100": {
            "status": "active", "usable_for_decisions": True,
            "signed_score": 0.4, "cross_section_rank": 0.9,
            "sizing_tilt": "positive", "event_count": 2,
        }},
    }
    active = packet_mod.compile_packet(
        context, brief_context.compute_generation_id(context)
    )["tickers"]["00100"]
    assert active["execution"]["information_overlay"]["sizing_multiplier"] == 1.2
    assert active["constraints"]["max_add_shares"] <= active["constraints"]["position_room_shares"]

    # Removing the setup removes action authority even though information stays high.
    context["quant_signals"]["rows"]["00100"]["technical_setups"] = []
    no_setup = packet_mod.compile_packet(
        context, brief_context.compute_generation_id(context)
    )["tickers"]["00100"]
    assert "add_only_on_trigger" not in no_setup["constraints"]["allowed_actions"]


def test_plan_provenance_is_replaced_from_generation_bound_packet():
    packet = _compiled()
    plan = {"decisions": [{
        "ticker": "00100",
        "signal_provenance": {"information": {"signed_score": 999}},
    }]}

    bound = packet_mod.bind_plan_provenance(plan, packet)

    provenance = bound["decisions"][0]["signal_provenance"]
    assert provenance["context_generation_id"] == packet["_meta"]["generation_id"]
    # Hot tier (#1039): scalars the overlay metrics and identity fields read.
    assert provenance["information"].get("signed_score") != 999
    assert provenance["information"] == {
        k: v for k, v in packet["tickers"]["00100"]["information"].items()
        if k not in ("attention_components", "event_components")
    }
    assert provenance["sizing"] == (
        packet["tickers"]["00100"]["execution"]["information_overlay"]
    )
    # Cold tier: zero-reader bulk whose canonical stores are the committed
    # news/factor/peer histories plus the on-disk run bundle. Must not come
    # back: one regression here re-grows master ~3MB/month (see #1039).
    for cold_key in ("attention_components", "event_components"):
        assert cold_key not in provenance["information"]
    for cold_block in ("factor", "peer_residual", "add_authority",
                       "early_trend"):
        assert cold_block not in provenance


def _catalyst(action, evidence_id, ticker="00100"):
    return {"decisions": [{
        "ticker": ticker,
        "action": action,
        "driven_by": "catalyst",
        "evidence_event_id": evidence_id,
        "size": {},
    }]}


# --- catalyst evidence gate, active vs passive (#342) -----------------------
#
# `actionable_evidence_ids` holds only escalated events, so requiring it of
# EVERY catalyst-driven decision left a passive stance no way to cite a real but
# un-escalated event. On 2026-08-06 all three watched names (CRCL/SKHY/SPCX) had
# 6-7 real events and zero escalated ones, and the only ways past the gate were
# to relabel `driven_by` or drop the id — both destroying the attribution that
# `by_driver` bucketing reads.

def test_passive_catalyst_may_cite_a_real_unescalated_event():
    packet = _compiled()
    assert packet_mod.validate_plan_constraints(
        _catalyst("hold_and_watch", "evt_quiet"), packet) == []


def test_passive_catalyst_still_rejects_an_event_id_that_matches_nothing():
    """Relaxing escalation must not relax the hallucination check."""
    issues = packet_mod.validate_plan_constraints(
        _catalyst("hold_and_watch", "evt_nonexistent"), _compiled())
    assert any("does not match any event" in issue for issue in issues)


def test_an_unescalated_event_is_an_objection_and_an_invented_one_is_an_error():
    """Whether an event exists is a fact. Whether it was escalated is the
    news-evidence policy's opinion of it."""
    packet = _compiled()
    quiet = _catalyst("cut", "evt_quiet")
    assert packet_mod.validate_plan_constraints(quiet, packet) == []
    codes = [item["code"] for item in packet_mod.review_plan(quiet, packet)]
    assert "STRAT_EVENT_NOT_ESCALATED" in codes
    assert packet_mod.review_plan(_catalyst("cut", "evt_good"), packet) == []
    invented = packet_mod.validate_plan_constraints(_catalyst("cut", "evt_fake"), packet)
    assert len(invented) == 1 and "FACT_UNKNOWN_EVENT" in invented[0]


def test_pages_prefers_projection_and_keeps_a_backward_fallback():
    ui = (ROOT / "site" / "assets" / "js" / "dashboard.ui.js").read_text()
    renderer = (ROOT / "site" / "assets" / "js" / "dashboard.render.js").read_text()
    references = ROOT / "skills/daily-deep-brief/references"
    packet_doc = (references / "packet.md").read_text()
    output_doc = (references / "plan-schema.md").read_text()

    assert 'brief_projection: "drill"' in ui
    assert 'safe(DATA, "brief_projection")' in renderer
    assert "projection.schema_version === 1" in renderer
    # 四张按 ticker 的表合并成一张可展开主表后（#875），projection 的优先级
    # 由 bookEvidence() 归堆、renderBook 消费；契约不变：有 projection 就用它的
    # technical/risk，没有才回落到 quant_signals。
    assert "const ev = bookEvidence()" in renderer
    assert 'put(r.ticker, "proj", r)' in renderer
    assert "const proj = e.proj" in renderer
    assert "q = { ...q, ...(proj.technical || {}) }" in renderer
    assert "(h.shares ?? 0) > 0" in renderer
    # The compiled status schema is {rank, label, state}; keep the Pages
    # consumer on the same key so a populated projection cannot print
    # JavaScript's literal "undefined" in the 综合 column.
    # 消费的仍是 {rank,label,state} 的结论（不是 txt），且现在还过了转义：
    # 状态徽标直接写完整结论（v.fullLabel），不再另起一行重复短标签。
    assert "escapeHtml(v.fullLabel)" in renderer
    assert "v.txt" not in renderer
    # Both reads go through package-owned tool contracts; neither requires a
    # Python source file in the KCNyu workspace.
    assert "decision_packet_summary" in packet_doc
    assert "decision_packet_judgment_template" in output_doc
    assert "禁止加入价格、RSI、MA" in output_doc


def _book_with(n_holdings: int):
    """The fixture context, scaled to `n_holdings` US positions."""
    context = _context()
    template = context["portfolio"]["portfolios"]["us_stocks"]["holdings"][0]
    context["portfolio"]["portfolios"]["us_stocks"]["holdings"] = [
        {**copy.deepcopy(template), "ticker": f"TK{i:02d}", "name": f"Holding {i}"}
        for i in range(n_holdings)
    ]
    return context


def test_the_summary_budget_is_measured_against_a_real_sized_book():
    """The old assertion compared a 2-holding fixture against the query cap.

    That is true for any cap and proved nothing: on 2026-08-17 the live book
    reached 10 holdings, the summary hit 33,543 bytes against a 24,576 cap, and
    `decision_packet_summary` — the brief's Step 2 "唯一常驻输入" — started
    failing outright. The gate has to be exercised at the size where it breaks.
    """
    context = _book_with(12)
    packet = packet_mod.compile_packet(context, brief_context.compute_generation_id(context))
    report = packet_mod.summary_budget_report(packet)

    assert report["tickers"] >= 12, "the fixture must actually carry a real-sized book"
    assert not report["over_budget"], (
        f"a {report['tickers']}-holding book must fit the summary budget: "
        f"{report['bytes']} / {report['budget']}"
    )
    # And it must still be a *summary* — not the whole packet under a new name.
    assert report["bytes"] < len(packet_mod._compact(packet).encode())


def test_the_summary_prints_each_bound_once_and_each_constant_once():
    """#3109: a row's `constraints` copies six sizing keys from `execution`,
    and two discipline sentences are one code constant on every row; the
    summary printed all of them per holding. The full row still has them."""
    context = _book_with(3)
    packet = packet_mod.compile_packet(context, brief_context.compute_generation_id(context))
    summary = packet_mod.summary_view(packet)
    row = summary["tickers"][0]
    full = packet["tickers"][row["ticker"]]
    for key in packet_mod._EXECUTION_IN_CONSTRAINTS:
        assert key not in row["execution"]
        assert row["constraints"][key] == full["execution"][key] == full["constraints"][key]
    assert "discipline" not in row["early_trend"]
    assert summary["row_notes"]["early_trend.discipline"] == (
        full["quant"]["early_trend"]["discipline"])
    assert "folded" not in summary


def test_a_setup_on_many_rows_prints_its_shared_fields_once():
    """2026-10-22: one registered setup on 8 of 10 rows repeated its label,
    detail and tranche rules per row and pushed the summary to 96% of budget.
    Fields every copy shares print once in `setup_shared`; what differs stays."""
    def row(ticker, price, extra=None):
        setup = {"setup_id": "alpha_confirmation", "label": "确认", "detail": "same text",
                 "max_tranches": 1, "entry_price": price, **(extra or {})}
        return {"ticker": ticker, "technical": {"setups": [setup]}}

    packet = {"tickers": {"A": row("A", 10.0), "B": row("B", 20.0, {"label": "other"}),
                          "C": {"ticker": "C", "technical": {"setups": [
                              {"setup_id": "solo", "label": "only one"}]}}}}
    summary = packet_mod.summary_view(packet)

    assert summary["setup_shared"] == {
        "alpha_confirmation": {"detail": "same text", "max_tranches": 1}}
    setups = {r["ticker"]: r["technical"]["setups"] for r in summary["tickers"]}
    assert setups["A"] == [{"setup_id": "alpha_confirmation", "label": "确认", "entry_price": 10.0}]
    assert setups["B"] == [{"setup_id": "alpha_confirmation", "label": "other", "entry_price": 20.0}]
    assert setups["C"] == [{"setup_id": "solo", "label": "only one"}]
    assert packet["tickers"]["A"]["technical"]["setups"][0]["detail"] == "same text", (
        "the stored packet keeps rows whole")


def test_a_book_past_the_summary_budget_folds_instead_of_refusing(monkeypatch):
    """#3109: twice the full summary was met by a higher ceiling (#723, #2816)
    while the summary stayed O(holdings). Past the line it now folds reference
    detail behind the section query that carries it, says so, and still fits;
    the near-budget warning keeps measuring the unfolded book."""
    context = _book_with(12)
    packet = packet_mod.compile_packet(context, brief_context.compute_generation_id(context))
    full = packet_mod.summary_budget_report(packet)["bytes"]
    monkeypatch.setattr(packet_mod, "MAX_SUMMARY_BYTES", full - 1)

    summary = packet_mod.summary_view(packet)
    assert packet_mod._printed_bytes(summary) <= full - 1
    assert summary["folded"]["execution"].endswith("section=execution")
    assert all("execution" not in row for row in summary["tickers"])
    report = packet_mod.read_budget_report(packet)
    assert report["over_budget"] == [] and "summary" in report["near_budget"]
    row = report["reads"][0]
    assert row["full_bytes"] == full and row["folded"] == ["execution"]

    # Nothing left to fold: the read is over, and the tool says what to do.
    monkeypatch.setattr(packet_mod, "MAX_SUMMARY_BYTES", 1000)
    assert "summary" in packet_mod.read_budget_report(packet)["over_budget"]


def test_folded_summary_keeps_registered_trial_units_within_budget():
    row = {"ticker": "03033", "constraints": {
        "lot_size": 200, "max_add_shares": 200, "detail": "x" * 10000}}
    packet = {"tickers": {"03033": row}, "add_alpha_diagnostics": {"candidates": [
        {"ticker": "03033", "tier": "user_experiment", "state": "eligible",
         "allowed": True, "max_add_shares": 200}]}}
    summary = packet_mod.summary_view(packet, budget=4000)
    assert "constraints" in summary["folded"]
    assert summary["preposition_limits"] == {"03033": {"lot_size": 200, "max_add_shares": 200}}
    assert packet_mod._printed_bytes(summary) <= 3600
    # An oversized book still has the same escape route to the full query.
    tiny = packet_mod.summary_view(packet, budget=100)
    assert "preposition_limits" not in tiny
    assert tiny["folded"]["constraints"].endswith("section=constraints")


def test_a_crossed_summary_is_folded_to_ten_percent_headroom(monkeypatch):
    """#3418: stopping one byte under the cap re-refused the read next day."""
    context = _book_with(12)
    packet = packet_mod.compile_packet(context, brief_context.compute_generation_id(context))
    full = packet_mod.summary_budget_report(packet)["bytes"]
    budget = int(full * 0.95)
    monkeypatch.setattr(packet_mod, "MAX_SUMMARY_BYTES", budget)
    summary = packet_mod.summary_view(packet)

    assert packet_mod._printed_bytes(summary) <= int(budget * 0.9)
    assert "execution" in summary["folded"]
    assert packet_mod.read_budget_report(packet)["over_budget"] == []


def test_the_summary_warning_is_wired_to_something_that_runs(capsys):
    """The warning existed and nothing ever asked for it.

    `summary_budget_report` and its warn ratio were written after
    2026-08-17, when the summary crossed its cap silently and
    `decision_packet_summary` — Step 2's 唯一常驻输入 — began refusing. Both
    were then called only from this file: `near_budget`, described one test
    below as "the signal that has to fire while there is still room", had
    nowhere to fire.

    The read budgets are crossed by buying a stock, not by a code change, so
    the check belongs in the one function that runs on every generation.
    """
    context = _book_with(2)
    packet_mod.compile_packet(context, brief_context.compute_generation_id(context))
    assert "`summary` at" not in capsys.readouterr().err, (
        "a small book must not warn, or the signal is noise by the second week")

    # Same code path, a book big enough to be near the line.
    context = _book_with(2)
    packet = packet_mod.compile_packet(
        context, brief_context.compute_generation_id(context))
    near = int(
        packet_mod.summary_budget_report(packet)["bytes"]
        / packet_mod.READ_BUDGET_WARN_RATIO
    ) - 1
    original = packet_mod.MAX_SUMMARY_BYTES
    packet_mod.MAX_SUMMARY_BYTES = near
    try:
        packet_mod.compile_packet(
            context, brief_context.compute_generation_id(context))
        warned = capsys.readouterr().err
    finally:
        packet_mod.MAX_SUMMARY_BYTES = original

    assert "`summary` at" in warned and "before the next holding lands" in warned, warned


def test_a_section_query_keeps_the_tight_cap_the_summary_does_not_use():
    """Two budgets, deliberately: conflating them is what broke production."""
    assert packet_mod.MAX_SUMMARY_BYTES > packet_mod.MAX_QUERY_BYTES

    oversized = {"blob": "x" * (packet_mod.MAX_QUERY_BYTES + 1000)}
    try:
        packet_mod.bounded_payload(oversized)
    except ValueError as exc:
        assert str(packet_mod.MAX_QUERY_BYTES) in str(exc)
    else:
        raise AssertionError("a section query over 24KB must still be refused")

    # The same payload is fine under the summary budget, and the summary budget
    # is itself enforced rather than unbounded.
    packet_mod.bounded_payload(oversized, packet_mod.MAX_SUMMARY_BYTES)
    try:
        packet_mod.bounded_payload(
            {"blob": "x" * (packet_mod.MAX_SUMMARY_BYTES + 1000)},
            packet_mod.MAX_SUMMARY_BYTES,
        )
    except ValueError as exc:
        assert str(packet_mod.MAX_SUMMARY_BYTES) in str(exc)
    else:
        raise AssertionError("the summary budget must be a real ceiling, not a label")


def test_the_budget_report_warns_before_it_refuses():
    """The 2026-08-17 crossing was silent — adding a holding is what moves this,
    and nobody runs the packet tests for a portfolio edit. `near_budget` is the
    signal that has to fire while there is still room."""
    context = _book_with(2)
    packet = packet_mod.compile_packet(context, brief_context.compute_generation_id(context))
    small = packet_mod.summary_budget_report(packet)
    assert not small["near_budget"] and not small["over_budget"]
    assert 0 < small["ratio"] < 1

    # Same shape, near the ceiling: near_budget must lead over_budget.
    assert packet_mod.READ_BUDGET_WARN_RATIO < 1.0


def test_live_items_reach_the_brief_packet_and_a_gap_reads_as_a_gap():
    """The brief reads the same live sources as the intraday slot
    (`clawock live-sources`, docs/architecture/harness.md § Live information
    sources): each name's rows in `information.live`, two cites in the
    resident summary, and per-market source health — a source that did not
    answer is named there, not dropped. Live items inform; they grant no add."""
    context = _context()
    cite = "《Circle 8-K》（SEC全文检索，2026-07-28 提交，今日提交、时刻未知）"
    context["live_information"] = {"us": {
        "as_of": "07-28 08:02 HKT",
        "sources": {"sec_fulltext": {"status": "ok"}, "google_news": {"status": "failed"}},
        "degraded": ["Google新闻（TimeoutError）"],
        "summary": {"LEVX": [{"grade": "primary", "source": "sec_fulltext",
                              "title": "Circle 8-K", "stale": None, "cite": cite}]}}}
    plain = _compiled()
    packet = packet_mod.compile_packet(context, brief_context.compute_generation_id(context))

    row = packet["tickers"]["LEVX"]
    assert row["information"]["live"][0]["cite"] == cite
    assert {k: v for k, v in row["information"].items() if k != "live"} == \
        {k: v for k, v in plain["tickers"]["LEVX"]["information"].items() if k != "live"}
    assert row["constraints"] == plain["tickers"]["LEVX"]["constraints"]
    summary = packet_mod.summary_view(packet)
    assert summary["tickers"][0]["live"] == [cite]
    assert summary["live_information"] == {"us": {
        "as_of": "07-28 08:02 HKT",
        "sources": {"sec_fulltext": "ok", "google_news": "failed"},
        "degraded": ["Google新闻（TimeoutError）"]}}


def _left_context(thesis_state="intact"):
    context = _context()
    # 2.78 ATR under the 20-day high, above MA200: the left ladder fires.
    weak = {"close": 90.0, "prior_20d_high": 100.0, "atr14_pct": 4.0, "ma200": 80.0}
    context["quant_signals"]["rows"]["00100"].update(weak)
    context["quant_signals"]["rows"]["BASE"].update(weak)
    context["thesis_registry"]["theses"]["00100"]["state"] = thesis_state
    return context


def test_left_side_is_observed_and_recorded_never_sized():
    """Observe mode (rollback target): the packet names the ladder and the gate
    that would hold it, and the execution view is byte-for-byte what it is with
    the left side off — no setup, no size, no authority."""
    from clawock.decision import left_side

    def compile_with(context, policy):
        context = copy.deepcopy(context)
        if policy is not None:
            context["left_side_policy"] = policy
        return packet_mod.compile_packet(context, brief_context.compute_generation_id(context))

    live = left_side.load_policy()
    observe_policy = {"left_side": {**live["left_side"], "mode": "observe"}}
    off = {"left_side": {**live["left_side"], "enabled": False}}
    packet = compile_with(_left_context(), observe_policy)
    row = packet["tickers"]["00100"]
    view = row["quant"]["left_side"]
    assert view["mode"] == "observe" and view["gate"] is None
    assert view["authorization"] is None
    assert not any(s.get("setup_id") == "left_scale_in"
                   for s in row["technical"].get("setups") or [])
    baseline = compile_with(_left_context(), off)["tickers"]["00100"]
    assert "left_side" not in baseline["quant"]
    assert row["execution"] == baseline["execution"]
    assert row["technical"] == baseline["technical"]
    # The leveraged product read through BASE is excluded, and says so.
    assert packet["tickers"]["LEVX"]["quant"]["left_side"]["gate"] == "leveraged_excluded"
    broken = compile_with(_left_context("broken"), observe_policy)["tickers"]["00100"]
    assert broken["quant"]["left_side"]["gate"] == "thesis_not_intact"
    recorded = left_side.history_row(packet)
    assert set(recorded["rows"]) == {"00100", "LEVX"}
    assert recorded["generation_id"] == packet["_meta"]["generation_id"]


def test_left_side_authorize_mode_emits_bounded_first_rung_setup():
    """Live `authorize` mode (kcn 2026-12-28): emits a first-rung-only,
    0.25%-book setup inside the exploration cap when every gate passes, and
    still blocks leveraged or broken-thesis names."""
    from clawock.decision import left_side

    def compile_with(context, policy):
        context = copy.deepcopy(context)
        if policy is not None:
            context["left_side_policy"] = policy
        return packet_mod.compile_packet(context, brief_context.compute_generation_id(context))

    live = left_side.load_policy()
    assert live["left_side"]["mode"] == "authorize"
    ctx = _left_context()
    ctx["preposition_policy"] = {"enabled": False}
    packet = compile_with(ctx, live)
    row = packet["tickers"]["00100"]
    view = row["quant"]["left_side"]
    assert view["mode"] == "authorize" and view["gate"] is None
    assert view["authorization"]["max_tranches"] == 1
    assert view["authorization"]["tranche_book_pct"] == 0.0025
    setups = [s for s in row["technical"].get("setups") or []
              if s.get("setup_id") == "left_scale_in"]
    assert len(setups) == 1
    assert setups[0]["max_tranches"] == 1
    assert setups[0]["tranche_book_pct"] == 0.0025
    assert setups[0]["counts_against_exploration_cap"] is True
    assert row["execution"]["sizing_basis"] == "left_side_book_fraction_under_exploration_cap"

    # Leveraged and broken-thesis names still get zero left_scale_in setup.
    lev_row = packet["tickers"]["LEVX"]
    assert lev_row["quant"]["left_side"]["gate"] == "leveraged_excluded"
    assert lev_row["quant"]["left_side"]["authorization"] is None
    assert not any(s.get("setup_id") == "left_scale_in"
                   for s in lev_row["technical"].get("setups") or [])
    broken = compile_with(_left_context("broken"), live)["tickers"]["00100"]
    assert broken["quant"]["left_side"]["gate"] == "thesis_not_intact"
    assert broken["quant"]["left_side"]["authorization"] is None
    assert not any(s.get("setup_id") == "left_scale_in"
                   for s in broken["technical"].get("setups") or [])


# ── #2626: the candidate state machine and the byte-budget alarms had no entry
# of their own; they could only be reached through a whole `compile_packet`.

_SETUP = {"setup_id": "alpha_confirmation", "remaining_tranches": 1, "entry_price": 10.0}
_ALLOWED = {"allowed_actions": ["add_only_on_trigger"], "max_add_shares": 5}


def _candidate_row(tier="validated", *, early=None, setups=(_SETUP,), constraints=_ALLOWED,
                   execution=None, risk=None):
    return {"leg": "US", "quant": {"add_authority": {"tier": tier, "blockers": ["thin"]},
                                    "early_trend": early or {}},
            "technical": {"setups": list(setups)}, "constraints": constraints,
            "execution": execution or {}, "risk": risk}


@pytest.mark.parametrize("row, state", [
    (_candidate_row("none", early={"observed": True}), "candidate_only"),
    (_candidate_row("none", early={"observed": True, "state": "watching"}), "watching"),
    (_candidate_row("none"), "insufficient_evidence"),
    (_candidate_row(setups=()), "waiting_timing"),
    (_candidate_row(setups=({**_SETUP, "remaining_tranches": 0},)), "already_at_target"),
    (_candidate_row(execution={"blockers": ["open_add"]}), "risk_blocked"),
    (_candidate_row(risk={"level": "breach"}), "risk_blocked"),
    (_candidate_row(), "eligible"),
    (_candidate_row(constraints={"allowed_actions": []}), "constraint_blocked"),
])
def test_each_candidate_state_is_reachable_on_its_own(row, state):
    candidates, tiers, blockers = packet_mod._candidate_rows({"ACME": row})
    assert [(c["ticker"], c["state"]) for c in candidates] == [("ACME", state)]
    tier = row["quant"]["add_authority"]["tier"]
    assert tiers[tier] == 1 and blockers == {"thin": 1}
    assert candidates[0]["target_tranche_level"] == (1.0 if tier == "validated" else 0.0)


def test_one_read_over_budget_does_not_take_the_packet_down(capsys, monkeypatch):
    """#2816: on 2026-10-09 a nine-holding packet was 71 bytes over a 96KiB
    ceiling on the whole stored artifact, `compile_packet` raised, and the day
    had no brief — while every read the model would have made was inside its
    own budget. The stored packet is only read whole by harness code; the
    budgets belong to the reads, and one read overrunning refuses that read.
    """
    context = _book_with(30)
    packet = packet_mod.compile_packet(context, brief_context.compute_generation_id(context))
    # The 2026-11-12 folds make a 30-holding summary fit, which is the point of
    # #3418. Force the over-budget branch to keep testing what this case is
    # about: an over-budget read refuses that read, not the packet.
    monkeypatch.setattr(packet_mod, "MAX_SUMMARY_BYTES", 1000)
    report = packet_mod.read_budget_report(packet)

    assert report["packet_bytes"] > 96 * 1024, "the fixture must pass the old ceiling"
    assert report["over_budget"] == ["summary"], report
    assert "`summary` at" in capsys.readouterr().err

    with pytest.raises(ValueError, match="query exceeds"):
        packet_mod.bounded_payload(
            packet_mod.summary_view(packet), packet_mod.MAX_SUMMARY_BYTES)
    row = packet_mod.query_view(packet, "TK07", "constraints")
    assert row["_meta"]["generation_id"] == packet["_meta"]["generation_id"]
    assert packet_mod.bounded_payload(row)
    assert packet_mod.bounded_payload(packet_mod.judgment_template(packet))


def test_the_read_budget_report_names_the_largest_ticker_reads(monkeypatch):
    context = _book_with(3)
    packet = packet_mod.compile_packet(context, brief_context.compute_generation_id(context))
    report = packet_mod.read_budget_report(packet)
    reads = {row["read"].split(":")[0]: row for row in report["reads"]}
    assert set(reads) == {"summary", "judgment_template", "ticker"}
    assert report["near_budget"] == [] and report["over_budget"] == []

    whole_row = next(row for row in report["reads"] if row["read"].count(":") == 1)
    monkeypatch.setattr(packet_mod, "MAX_QUERY_BYTES", whole_row["bytes"] + 10)
    squeezed = packet_mod.read_budget_report(packet)
    assert whole_row["read"] in squeezed["near_budget"]
    assert squeezed["over_budget"] == []



def test_the_health_check_reads_the_budgets_off_the_latest_generation(monkeypatch, tmp_path):
    """The near-budget warning used to live only on preflight's stderr at 08:03.

    It fired on 2026-10-06, 07 and 08 and the 9th had no brief (#2816): a
    signal with no reader. The daily health check measures the latest stored
    generation instead, so a filling read is a standing warning.
    """
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "sc_read_budget", Path(__file__).resolve().parents[1] / "ops" / "system_check.py")
    system_check = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(system_check)
    monkeypatch.setattr(system_check, "WS", tmp_path)

    def verdict():
        result = system_check.Result()
        system_check.check_brief_read_budgets(result)
        return result.checks[-1]

    assert verdict()[1] == system_check.OK and "skipped" in verdict()[2]

    context = _book_with(3)
    packet = packet_mod.compile_packet(context, brief_context.compute_generation_id(context))
    brief_context.write_run_bundle(
        context, tmp_path / "memory" / ".tmp" / "brief-context-2026-10-09.json",
        tool_artifacts={"decision_packet": packet})
    assert verdict()[1] == system_check.OK and "2026-10-09 · " in verdict()[2]

    summary = packet_mod.summary_budget_report(packet)["bytes"]
    monkeypatch.setattr(packet_mod, "MAX_SUMMARY_BYTES", summary + 10)
    name, severity, message = verdict()
    assert severity == system_check.WARNING and "summary near budget" in message


# ── #2831: a forced reduction is an amount, not an action name ───────────────

def _hard_stop_packet(*, holding=10, minimum=10, adaptive=None):
    return {"tickers": {"TEST": {
        "constraints": {"allowed_actions": ["cut"], "forced_action_one_of": ["cut"],
                        "max_sell_shares": holding},
        "risk": [{"kind": "hard_stop", "breach_id": "risk-hs",
                  "adaptive": adaptive or {},
                  "required_reduction": {"kind": "full_leveraged_position",
                                         "minimum_shares": minimum}}],
    }}}


def _cuts(*sizes):
    return {"decisions": [
        {"ticker": "TEST", "action": "cut", "strategy_id": "risk_rebalance",
         "driven_by": "risk_rule", "condition": {"type": "manual"},
         "size": {} if shares is None else {"shares": shares}}
        for shares in sizes
    ]}


@pytest.mark.parametrize("shares", [0, -10, 2.5, None])
def test_a_forced_cut_that_sells_nothing_is_not_a_cut(shares):
    issues = packet_mod.validate_plan_constraints(_cuts(shares), _hard_stop_packet())
    assert any("sell leg requires positive integer size.shares" in issue
               for issue in issues), issues


def test_a_hard_stop_is_answered_by_the_position_not_by_one_share():
    packet = _hard_stop_packet()
    short = packet_mod.validate_plan_constraints(_cuts(1), packet)
    assert short == ["TEST: risk obligation requires cutting the full position "
                     "(10 shares, required_reduction.minimum_shares); plan cuts 1 "
                     "[AUTH_OBLIGATION_SHORTFALL]"]
    assert packet_mod.validate_plan_constraints(_cuts(10), packet) == []
    # Split across conditions, the legs are one reduction.
    assert packet_mod.validate_plan_constraints(_cuts(4, 6), packet) == []
    assert packet_mod.validate_plan_constraints(_cuts(4, 5), packet) != []


def test_a_breach_that_may_stand_or_is_overridden_sets_no_minimum():
    standing = _hard_stop_packet(adaptive={"may_stand": True})
    assert packet_mod.validate_plan_constraints(_cuts(1), standing) == []
    assert packet_mod.validate_plan_constraints(
        _cuts(1), _hard_stop_packet(), exempt_breach_ids={"risk-hs"}) == []
    # A stale minimum cannot ask for more than the book holds.
    assert packet_mod.validate_plan_constraints(
        _cuts(10), _hard_stop_packet(holding=10, minimum=12)) == []


def test_a_cap_breach_stays_a_tranche_decision_and_an_unsized_free_trim_advisory():
    packet = {"tickers": {"CORE": {
        "constraints": {"allowed_actions": ["trim_on_rebound", "cut"],
                        "forced_action_one_of": ["trim_on_rebound", "cut"],
                        "max_sell_shares": 100},
        "risk": [{"kind": "breach", "breach_id": "risk-cap",
                  "required_reduction": {"kind": "market_value",
                                         "minimum_value": 5000}}],
    }, "FREE": {
        "constraints": {"allowed_actions": ["hold_and_watch", "trim_on_rebound"],
                        "forced_action_one_of": [], "max_sell_shares": 50},
        "risk": [],
    }}}
    plan = {"decisions": [
        {"ticker": "CORE", "action": "trim_on_rebound", "size": {"shares": 5}},
        {"ticker": "FREE", "action": "trim_on_rebound", "size": {}},
    ]}
    assert packet_mod.validate_plan_constraints(plan, packet) == []
    plan["decisions"][1]["size"] = {"shares": 0}
    assert packet_mod.validate_plan_constraints(plan, packet) == [
        "decision[1] FREE: sell leg requires positive integer size.shares "
        "[FEAS_SELL_NOT_POSITIVE_INTEGER]"]


# ── #2833: one list says which tiers are add candidates ─────────────────────

def _with_tier(tier):
    packet = copy.deepcopy(_compiled())
    ticker = next(iter(packet["tickers"]))
    quant = packet["tickers"][ticker].setdefault("quant", {})
    quant["add_authority"] = {**(quant.get("add_authority") or {}), "tier": tier}
    quant["early_trend"] = {**(quant.get("early_trend") or {}), "observed": False}
    overlay = _valid_overlay(packet)
    row = next(r for r in overlay["ticker_judgments"] if r["ticker"] == ticker)
    row["disposition"] = "candidate"
    return packet, overlay, ticker


@pytest.mark.parametrize("tier", ["validated", "exploration", "exploration_cold_start"])
def test_every_authorised_tier_may_be_judged_a_candidate(tier):
    """`exploration_cold_start` opened `add_only_on_trigger` upstream and was
    then refused the word "candidate" by a list that predated it."""
    packet, overlay, ticker = _with_tier(tier)
    assert not [issue for issue in packet_mod.validate_judgment_overlay(packet, overlay)
                if "cannot upgrade" in issue]
    projected = next(row for row in packet_mod.compile_pages_projection(
        packet, overlay)["tickers"] if row["ticker"] == ticker)
    assert projected["candidate_disposition"]["effective"] == "candidate"


def test_no_authority_is_a_departure_when_the_judgment_nominates_it():
    packet, overlay, _ = _with_tier("none")
    assert not any("candidate" in issue
                   for issue in packet_mod.validate_judgment_overlay(packet, overlay))
    assert packet_mod.judgment_departures(packet, overlay)


def test_the_system_sizes_the_full_position_cut_the_writer_left_unsized():
    """kcn 2026-10-10: a number the system can write does not go through the
    model. Stated sizes are judged, never rewritten."""
    packet = _hard_stop_packet()
    bound = packet_mod.bind_full_position_cuts(_cuts(None), packet)
    assert bound["decisions"][0]["size"] == {"shares": 10}
    assert packet_mod.validate_plan_constraints(bound, packet) == []
    for stated in (_cuts(0), _cuts(1), _cuts(None, None), _cuts(4, None)):
        assert packet_mod.bind_full_position_cuts(stated, packet) == stated
    standing = _hard_stop_packet(adaptive={"may_stand": True})
    assert packet_mod.bind_full_position_cuts(_cuts(None), standing) == _cuts(None)


def test_a_durable_override_opens_the_hold_the_packet_used_to_refuse():
    """Postflight exempted an overridden hard stop; the packet still allowed
    only `cut`, so the plan could not write the hold kcn had granted."""
    def risk(**over):
        return {"kind": "hard_stop", "breach_id": "risk-hs", "adaptive": {},
                "required_reduction": {"minimum_shares": 10}, **over}

    forced = packet_mod._constraints(10, [risk()], [], {}, {})
    assert forced["allowed_actions"] == ["cut"] and forced["forced_action_one_of"] == ["cut"]
    declined = packet_mod._constraints(10, [risk(override_active=True)], [], {}, {})
    assert declined["forced_action_one_of"] == []
    assert "hold_and_watch" in declined["allowed_actions"]
    assert "add_only_on_trigger" not in declined["allowed_actions"], (
        "declining a cut is not permission to buy more of the breach")

    context = _context()
    context["risk_guardrail"] = {"breach_count": 1, "breaches": [], "hard_stop_watch": [{
        "ticker": "LEVX", "breach_id": "risk-hs", "type": "leveraged_hard_stop",
        "required_reduction": {"minimum_shares": 10}}]}
    assert packet_mod._risk_map(context, {"LEVX"})["LEVX"][0]["override_active"] is False
    context["risk_discipline"] = {"records": [{
        "breach_id": "risk-hs", "status": "overridden",
        "override": {"status": "active", "reason": "holding through the swap",
                     "expires_at": "2099-01-01T00:00:00+08:00"}}]}
    assert packet_mod._risk_map(context, {"LEVX"})["LEVX"][0]["override_active"] is True
    # An override that has lapsed, or carries no reason, forces the cut again.
    context["risk_discipline"]["records"][0]["override"]["expires_at"] = "2020-01-01T00:00:00+08:00"
    assert packet_mod._risk_map(context, {"LEVX"})["LEVX"][0]["override_active"] is False


def test_a_policy_file_without_the_exploration_cap_falls_back_instead_of_crashing():
    context = _context()
    policy = dict(packet_mod._add_alpha_policy(context))
    policy.pop("exploration_max_book_pct", None)
    context["add_alpha_policy"] = policy
    import unittest.mock as mock
    with mock.patch.object(packet_mod, "_add_alpha_policy", return_value=policy):
        packet = packet_mod.compile_packet(
            context, brief_context.compute_generation_id(context))
    assert packet["tickers"]


@pytest.mark.parametrize("override", [False, True])
def test_regime_delever_full_position_is_sized_and_enforced(override):
    packet = _hard_stop_packet()
    risk = packet["tickers"]["TEST"]["risk"][0]
    risk.update(kind="breach", type="regime_delever", override_active=override)
    assert bool(packet_mod.validate_plan_constraints(_cuts(1), packet)) is not override
    bound = packet_mod.bind_full_position_cuts(_cuts(None), packet)
    assert bound["decisions"][0]["size"].get("shares") == (None if override else 10)
    assert packet_mod.validate_plan_constraints(_cuts(10), packet) == []


def test_regime_delever_cannot_evade_the_minimum_by_naming_a_trim():
    packet = _hard_stop_packet()
    row = packet["tickers"]["TEST"]
    row["risk"][0].update(kind="breach", type="regime_delever")
    row["constraints"]["allowed_actions"] = ["cut", "trim_on_rebound"]
    plan = _cuts(1)
    plan["decisions"][0]["action"] = "trim_on_rebound"
    assert any("AUTH_OBLIGATION_SHORTFALL" in issue for issue in
               packet_mod.validate_plan_constraints(plan, packet))


def test_the_health_check_names_a_brief_day_that_has_no_plan(monkeypatch, tmp_path):
    """2026-10-09 had no brief and, after the 09:05 alert, no standing line said so."""
    import importlib.util
    from datetime import date
    spec = importlib.util.spec_from_file_location(
        "sc_brief_coverage", Path(__file__).resolve().parents[1] / "ops" / "system_check.py")
    system_check = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(system_check)
    monkeypatch.setattr(system_check, "WS", tmp_path)

    def verdict(today):
        result = system_check.Result()
        system_check.check_brief_coverage(result, today=today)
        return result.checks[-1]

    sunday = date(2026, 10, 11)
    assert verdict(sunday)[1] == system_check.WARNING and "0/5" in verdict(sunday)[2]
    (tmp_path / "memory").mkdir()
    assert verdict(sunday)[1] == system_check.WARNING and "0/5" in verdict(sunday)[2]
    for day in ("05", "06", "07", "08"):                       # Mon-Thu; Friday the 9th is the gap
        (tmp_path / "memory" / f"2026-10-{day}-plan.json").write_text("{}")
    name, severity, detail = verdict(sunday)
    assert severity == system_check.WARNING
    assert "2026-10-09" in detail and "4/5" in detail and "2026-10-10" not in detail   # the weekend is not owed
    (tmp_path / "memory" / "2026-10-09-plan.json").write_text("{}")
    assert verdict(sunday)[1] == system_check.OK and "5/5" in verdict(sunday)[2]
    # the day itself belongs to the watchdog: Monday morning does not accuse Monday
    assert "2026-10-12" not in verdict(date(2026, 10, 12))[2]


def test_a_rows_facts_carry_the_session_change_beside_the_position_day():
    """#3107: a lot bought in the session makes `today_change_pct` the
    position's day P&L against its fill (#3036); the model needs the session's
    own change to cite under 「上一场收盘」, from the one implementation."""
    context = _context()
    holding = context["portfolio"]["portfolios"]["hk_stocks"]["holdings"][0]
    holding.update({
        "current_price": 19.19, "prev_close": 18.68, "today_change_pct": -4.24,
        "day_session_date": context["date"],
    })
    packet = packet_mod.compile_packet(context, brief_context.compute_generation_id(context))
    facts = packet["tickers"][holding["ticker"]]["facts"]
    assert facts["today_change_pct"] == -4.24
    assert facts["session_change_pct"] == 2.73


def test_ticker_facts_keeps_an_unmeasured_day_change_null():
    """#3396's rule now has a one-row entry point (#3420)."""
    holding = {
        'ticker': 'TST', 'shares': 10, 'cost_basis': 1.5,
        'current_price': 2.0, 'pnl_percent': 33.3,
        'quote_incomplete_prev_close': True, 'today_change_pct': 0.0,
        'day_high': 2.1, 'day_low': 1.9,
    }
    facts = packet_mod._ticker_facts(holding, {}, 'TST', 10)
    assert facts['today_change_pct'] is None
    assert facts['shares'] == 10 and facts['current_price'] == 2.0


def test_ticker_facts_keep_fresh_lot_day_change_without_prior_close():
    holding = {
        'ticker': 'TST', 'shares': 10, 'current_price': 2,
        'day_session_date': '2026-11-20',
        'trades': [{'date': '2026-11-20', 'action': 'buy', 'shares': 10, 'price': 1.6}],
        'quote_incomplete_prev_close': True, 'today_change_pct': 25,
    }
    facts = packet_mod._ticker_facts(holding, {}, 'TST', 10, market='us')
    assert facts['today_change_pct'] == 25
    assert facts['session_change_pct'] is None
