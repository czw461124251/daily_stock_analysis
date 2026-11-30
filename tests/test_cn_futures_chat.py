"""Contract chat only shows verified, same-contract market data."""

from datetime import date, timedelta
from unittest.mock import patch

from src.agent.cn_futures_chat import extract_cn_futures_contract_spans, run_cn_futures_chat


def _quote(code="BR2701"):
    return {
        "code": code, "exchange": "SHFE", "name": "丁二烯橡胶2701", "price": 12400.0,
        "change_pct": 0.0, "prev_settlement": 12400.0, "trading_date": "2026-11-30",
        "quote_time": "2026-11-30T14:15:46+08:00", "price_basis": "latest_available",
        "source": "东方财富期货行情", "volume": 200, "open_interest": 450, "open_interest_change": -5,
    }


def _history(code="BR2701"):
    day = date(2026, 11, 27)
    return {
        "code": code, "exchange": "SHFE", "source": "东方财富期货日线",
        "rows": [
            {"date": (day - timedelta(days=offset)).isoformat(), "open": 12200, "high": 12500,
             "low": 12100, "close": 12400 - offset * 10, "volume": 350}
            for offset in range(22)
        ],
    }


def test_futures_chat_spans_preserve_exact_contract_and_offsets():
    text = "对比 shfe.br2701、BR2705.SHFE 和 SR701。"
    spans = extract_cn_futures_contract_spans(text)
    assert [(text[start:end], code) for start, end, code in spans] == [
        ("shfe.br2701", "BR2701"), ("BR2705.SHFE", "BR2705"), ("SR701", "SR701"),
    ]
    assert not extract_cn_futures_contract_spans("BR2713 BR2701A XYZ2701 BR2701.DCE SH600519 AAPL")


def test_futures_chat_fetches_both_tools_before_grounded_analysis():
    events = []
    with (
        patch("data_provider.cn_futures_fetcher.get_cn_futures_contract_quote", return_value=_quote()) as quote,
        patch("data_provider.cn_futures_fetcher.get_cn_futures_contract_history", return_value=_history()) as history,
    ):
        result = run_cn_futures_chat("BR2701", message="看 BR2701 趋势和支撑", progress_callback=events.append)

    quote.assert_called_once_with(code="BR2701")
    history.assert_called_once_with(code="BR2701", days=60)
    assert result.stock_code == "BR2701" and result.tool_calls == result.total_steps == 2
    assert all(call["success"] for call in result.tool_calls_log)
    assert events[0]["type"] == "stage_start" and events[-1]["status"] == "success"
    assert {e["tool"] for e in events if e["type"] == "tool_done" and e["success"]} == {
        "get_cn_futures_contract_quote", "get_cn_futures_contract_history",
    }
    assert "2026-11-30T14:15:46+08:00" in result.content
    assert "数据源最新报价" in result.content and "+0.00%" in result.content
    assert "日收盘均线" in result.content and "近 20 个有完整高低价的交易日" in result.content
    assert "报价与最新日线的交易日不同" in result.content


def test_futures_chat_quote_intent_and_partial_data_are_explicit():
    with (
        patch("data_provider.cn_futures_fetcher.get_cn_futures_contract_quote", return_value=_quote()),
        patch("data_provider.cn_futures_fetcher.get_cn_futures_contract_history", return_value=_history()),
    ):
        quick = run_cn_futures_chat("BR2701", message="BR2701 实时报价")

    assert "最近一根为 2026-11-27" in quick.content
    assert "日收盘均线" not in quick.content

    with (
        patch("data_provider.cn_futures_fetcher.get_cn_futures_contract_quote", return_value=_quote("BR2705")),
        patch("data_provider.cn_futures_fetcher.get_cn_futures_contract_history", side_effect=TimeoutError),
    ):
        unavailable = run_cn_futures_chat("BR2701", message="看 BR2701")

    assert all(not call["success"] for call in unavailable.tool_calls_log)
    assert "该合约的有效报价和日线" in unavailable.content
    assert "12,400" not in unavailable.content and "BR2705" not in unavailable.content


def test_futures_chat_preserves_venue_for_an_explicit_qualified_code():
    code = "SHFE.XYZ2701"
    assert extract_cn_futures_contract_spans(code) == [(0, len(code), code)]
    with (
        patch("data_provider.cn_futures_fetcher.get_cn_futures_contract_quote", return_value=_quote("XYZ2701")) as quote,
        patch("data_provider.cn_futures_fetcher.get_cn_futures_contract_history", return_value=None) as history,
    ):
        result = run_cn_futures_chat(code)

    quote.assert_called_once_with(code=code)
    history.assert_called_once_with(code=code, days=60)
    assert result.stock_code == "XYZ2701"
    assert [call["success"] for call in result.tool_calls_log] == [True, False]
    assert "该合约的日线暂不可用" in result.content
