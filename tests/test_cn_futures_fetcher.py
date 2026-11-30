from datetime import date, datetime
from unittest import TestCase
from unittest.mock import Mock, patch

import requests

from data_provider import cn_futures_fetcher as futures


SESSION = date(2026, 11, 30)
PREVIOUS_SESSION = date(2026, 11, 27)


class ChinaFuturesFetcherTest(TestCase):
    def test_normalization_preserves_missing_and_zero_values(self):
        row = futures._row(
            "CZCE", SESSION, " sr701 ", price="5,212.0", pre_settlement="5205",
            volume=0, open_interest="0", open_interest_change="-15", turnover="22.5",
        )

        self.assertEqual(row["code"], "SR701")
        self.assertEqual(row["name"], "白糖701")
        self.assertEqual(row["price"], 5212)
        self.assertEqual(row["change_pct"], 0.1345)
        self.assertEqual(row["volume"], 0)
        self.assertEqual(row["open_interest"], 0)
        self.assertEqual(row["turnover"], 225_000)
        self.assertEqual(row["open_interest_change"], -15)
        self.assertIsNone(row["settlement"])
        for code in ("SR0", "SR0000", "SR2613", "SR2612-C-4000", "小计"):
            self.assertIsNone(futures._row("CZCE", SESSION, code))

    def test_eastmoney_requires_exact_daytime_session(self):
        quote = {"dm": "m2701", "name": "豆粕2701", "p": 3197, "zjsj": 3159,
                 "vol": 763056, "ccl": 1648033, "rz": -29739, "cje": 24343256576}
        quote["utime"] = datetime(2026, 11, 30, 15, 4, tzinfo=futures._SHANGHAI).timestamp()
        row = futures._eastmoney_row("DCE", SESSION, quote)

        self.assertEqual(row["trading_date"], "2026-11-30")
        self.assertEqual(row["as_of"], "2026-11-30T15:04:00+08:00")
        self.assertEqual(row["turnover"], 24343256576)
        self.assertEqual(row["price_basis"], "post_close_snapshot")
        self.assertIsNone(futures._eastmoney_row("DCE", PREVIOUS_SESSION, quote))
        quote["utime"] = datetime(2026, 11, 30, 21, 4, tzinfo=futures._SHANGHAI).timestamp()
        self.assertIsNone(futures._eastmoney_row("DCE", SESSION, quote))

    @patch.object(futures, "_read_report")
    def test_shanghai_aggregate_report_excludes_ine_and_trade_at_settlement(self, read):
        combined_rows = [
            {"PRODUCTGROUPID": "rb", "DELIVERYMONTH": "2701", "PRODUCTCLASS": "1", "CLOSEPRICE": 3010},
            {"PRODUCTGROUPID": "sc", "DELIVERYMONTH": "2701", "PRODUCTCLASS": "1", "CLOSEPRICE": 598.1},
            {"PRODUCTGROUPID": "sc_tas", "DELIVERYMONTH": "2701", "PRODUCTCLASS": "6", "CLOSEPRICE": 0},
        ]
        read.side_effect = [
            Mock(json=lambda: {"report_date": "20261130", "o_curinstrument": combined_rows}),
            Mock(json=lambda: {"report_date": "20261130", "o_curinstrument": combined_rows[1:]}),
        ]
        shfe_rows = futures._shanghai_reports("SHFE", SESSION)
        self.assertEqual([row["code"] for row in shfe_rows], ["RB2701"])
        ine_rows = futures._shanghai_reports("INE", SESSION)
        self.assertEqual([(row["code"], row["price"]) for row in ine_rows], [("SC2701", 598.1)])

    def test_exchange_fallback_isolated_and_mains_rank_by_open_interest(self):
        def official(exchange, day):
            if exchange == "DCE":
                raise requests.HTTPError("unavailable")
            if exchange != "CFFEX":
                return []
            return [futures._row(exchange, day, code, price=4000, volume=volume, open_interest=interest)
                    for code, volume, interest in [("IF2612", 90, 20), ("IF2701", 40, 40), ("IF2702", 50, 40)]]

        def fallback(exchange, day):
            if exchange != "DCE":
                return []
            return [futures._row(exchange, day, "M2701", price=3000, open_interest=100,
                                 source=futures._EASTMONEY_SOURCE)]

        with patch.object(futures, "_exchange_report", side_effect=official), \
                patch.object(futures, "_eastmoney_report", side_effect=fallback):
            snapshot = futures._snapshot(SESSION, [SESSION, PREVIOUS_SESSION])

        self.assertEqual(snapshot["trading_date"], "2026-11-30")
        self.assertEqual(snapshot["status"], "partial")
        self.assertEqual({row["code"] for row in snapshot["main_rows"]}, {"IF2702", "M2701"})
        self.assertEqual({row["trading_date"] for row in snapshot["rows"]}, {"2026-11-30"})
        self.assertEqual(snapshot["coverage"]["DCE"]["source"], futures._EASTMONEY_SOURCE)
        self.assertEqual(snapshot["coverage"]["GFEX"]["status"], "unavailable")
