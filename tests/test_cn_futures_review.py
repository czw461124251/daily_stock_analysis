"""Regression coverage for the futures market recap and its report contract."""

import json
from unittest.mock import Mock

from src.core.cn_futures_review import build_cn_futures_review


def _row(exchange, product, code, change, *, day="2026-11-30", **fields):
    return {
        "exchange": exchange,
        "product": product,
        "code": code,
        "trading_date": day,
        "price": 100,
        "change_pct": change,
        **fields,
    }


def test_futures_review_counts_products_once_without_mixing_trade_dates():
    rows = [
        _row("SHFE", "CU", "CU2612", -9.5, day="2026-11-27", volume=650),
        _row("SHFE", "CU", "CU2612", 2, is_main=True, volume=400, open_interest=300, open_interest_change=40),
        _row("SHFE", "CU", "CU2701", 3, volume=800, open_interest=200, open_interest_change=-60),
        _row("SHFE", "AL", "AL2612", -1, volume=100, open_interest=100, open_interest_change=30),
        _row("CFFEX", "IF", "IF2612", 0, volume=250, open_interest=100, open_interest_change=0),
        _row("INE", "SC", "SC2612", 30, day="2026-11-27", volume=999),
        _row("DCE", "M", "M2701", -20, day=None, volume=1000),
        _row("CZCE", "SR", "SR701", None, volume=None),
    ]
    result = build_cn_futures_review({
        "rows": rows, "source": "交易所日行情", "trading_date": "2026-11-30", "requested_date": "2026-11-30",
        "fetched_at": "2026-11-30T16:30:00+08:00", "price_basis": "close", "change_basis": "previous_settlement",
        "coverage": {"SHFE": {"status": "ok", "source": "上海期货交易所", "count": 3}},
    })

    payload = result.structured_payload
    futures = payload["futures"]
    assert payload["region"] == "cn_futures"
    assert futures["status"] == "partial"
    assert futures["trading_dates"] == ["2026-11-27", "2026-11-30"]
    assert futures["coverage"]["contract_count"] == 7
    assert futures["coverage"]["product_count"] == 6
    assert futures["coverage"]["same_day_contract_count"] == 5
    assert futures["coverage"]["same_day_product_count"] == 4
    assert futures["coverage"]["comparable_product_count"] == 3
    assert futures["coverage"]["covered_exchanges"] == ["SHFE", "CZCE", "CFFEX"]
    assert futures["coverage"]["missing_products"] == ["M", "SC", "SR"]
    assert futures["breadth"] == {
        "up_count": 1, "down_count": 1, "flat_count": 1, "missing_count": 1, "average_change_pct": 1 / 3,
    }
    assert futures["leaders"]["gainers"][0]["code"] == "CU2612"
    assert futures["leaders"]["volume"][0]["code"] == "CU2701"
    assert futures["leaders"]["open_interest_change"][0]["open_interest_change"] == -60
    assert futures["participation"] == {"total": 3, "up_add": 1, "down_add": 1, "up_reduce": 0, "down_reduce": 0}
    assert "SC2612" in result.report and "M2701" in result.report
    assert "2026-11-30T16:30:00+08:00" in result.report
    assert "部分合约为其他交易日" in result.report
    assert result.market_light_snapshot is None
    json.dumps(payload, allow_nan=False)


def test_futures_review_distinguishes_missing_historical_and_undated_data():
    analyzer = Mock()
    unavailable = build_cn_futures_review({}, language="en", analyzer=analyzer)
    detail = unavailable.structured_payload["futures"]
    assert detail["status"] == "unavailable"
    assert len(detail["coverage"]["missing_exchanges"]) == 6
    assert detail["breadth"]["average_change_pct"] is None
    assert unavailable.structured_payload["date"] is None
    assert "No representative contracts" in unavailable.report

    partial = build_cn_futures_review({
        "rows": [
            _row("GFEX", "SI", "SI2612", float("inf"), day="2026-11-27", volume=float("nan")),
            _row("DCE", "A", "A2612", -50, day=None),
        ],
        "requested_date": "2026-11-30",
        "trading_date": "2026-11-27",
    }, analyzer=analyzer)
    detail = partial.structured_payload["futures"]
    assert detail["status"] == "partial"
    assert detail["breadth"]["average_change_pct"] is None
    assert detail["leaders"]["losers"] == []
    assert "已确认的行情交易日与目标交易日不同" in partial.report
    analyzer.generate_text.assert_not_called()
    json.dumps(partial.structured_payload, allow_nan=False)


def test_futures_commentary_uses_comparable_data_and_falls_back_on_model_error():
    product_by_exchange = {"SHFE": "CU", "INE": "SC", "DCE": "M", "CZCE": "SR", "GFEX": "SI", "CFFEX": "IF"}
    snapshot = {"rows": [
        _row(exchange, product, f"{product}2612", 1, volume=100, open_interest=100, open_interest_change=5)
        for exchange, product in product_by_exchange.items()
    ]}
    analyzer = Mock()
    analyzer.generate_text.return_value = json.dumps({
        "observations": "上涨覆盖商品期货和金融期货。", "watch": "下一交易日观察换月以及持仓变化。",
    })
    result = build_cn_futures_review(snapshot, analyzer=analyzer)
    assert result.structured_payload["futures"]["status"] == "available"
    assert "AI 盘面解读" in result.report
    assert "下一交易日观察换月" in result.report
    assert '"trade_date": "2026-11-30"' in analyzer.generate_text.call_args.args[0]

    analyzer.generate_text.side_effect = TimeoutError
    fallback = build_cn_futures_review(snapshot, analyzer=analyzer)
    assert "AI 盘面解读" not in fallback.report
    assert "上涨 6、下跌 0、持平 0" in fallback.report

    analyzer.generate_text.reset_mock(side_effect=True)
    snapshot["rows"].append(_row("CZCE", "JR", "JR701", None, price=None, volume=0, open_interest=0))
    result = build_cn_futures_review(snapshot, analyzer=analyzer)
    assert result.structured_payload["futures"]["status"] == "partial"
    assert result.structured_payload["futures"]["coverage"]["comparable_product_count"] == 6
    assert "JR701" in result.report and "AI 盘面解读" in result.report

    analyzer.generate_text.reset_mock()
    snapshot["rows"][-1]["open_interest"] = 10
    result = build_cn_futures_review(snapshot, analyzer=analyzer)
    assert "JR701" in result.report and "AI 盘面解读" not in result.report
    analyzer.generate_text.assert_not_called()
