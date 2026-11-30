import json
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from src.repositories.analysis_repo import AnalysisRepository
from src.services.cn_futures_analysis_service import (
    FUTURES_CONTRACT_REPORT_TYPE,
    analyze_cn_futures_contract,
    build_saved_cn_futures_analysis_result,
)
from src.storage import DatabaseManager


QUOTE = {
    "code": "BR2701", "exchange": "SHFE", "name": "丁二烯橡胶2701", "price": 15440,
    "change_pct": 1.1133, "prev_settlement": 15270, "trading_date": "2026-11-30",
    "quote_time": "2026-11-30T15:19:07+08:00", "price_basis": "post_close_snapshot",
    "source": "东方财富盘后行情快照", "volume": 179025, "open_interest": 49521,
}
HISTORY = {
    "code": "BR2701", "exchange": "SHFE", "name": "丁二烯橡胶2701", "source": "新浪财经期货日线",
    "rows": [
        {"date": (date(2026, 11, 30) - timedelta(days=days)).isoformat(), "open": 15355,
         "high": 15580, "low": 15200, "close": 15440 - days * 10, "volume": 179025}
        for days in range(22)
    ],
}


class CnFuturesAnalysisServiceTest(TestCase):
    def test_normal_result_and_sqlite_history_use_identical_futures_payload(self):
        with TemporaryDirectory() as temp_dir:
            DatabaseManager.reset_instance()
            self.addCleanup(DatabaseManager.reset_instance)
            db = DatabaseManager(db_url=f"sqlite:///{Path(temp_dir) / 'futures.db'}")
            repo = AnalysisRepository(db)
            with (
                patch("data_provider.cn_futures_fetcher.get_cn_futures_contract_quote", return_value=QUOTE),
                patch("data_provider.cn_futures_fetcher.get_cn_futures_contract_history", return_value=HISTORY),
            ):
                response = analyze_cn_futures_contract(
                    "BR2701", query_id="futures-1", trace_id="trace-1", repository=repo, report_language="zh",
                )
            stored = repo.get_by_query_id("futures-1")
            recovered = build_saved_cn_futures_analysis_result(stored)

            self.assertIsNotNone(recovered)
            self.assertEqual(stored.report_type, FUTURES_CONTRACT_REPORT_TYPE)
            self.assertEqual(stored.code, "SHFE.BR2701")
            self.assertIsNone(stored.sentiment_score)
            self.assertIsNone(stored.news_content)
            self.assertEqual(recovered["trace_id"], "trace-1")
            self.assertEqual(recovered["report"]["meta"]["id"], stored.id)
            self.assertEqual(recovered["report"]["meta"]["current_price"], 15440)
            self.assertEqual(recovered["report"]["details"]["futures_analysis"],
                             response["report"]["details"]["futures_analysis"])
            futures = recovered["report"]["details"]["futures_analysis"]
            self.assertEqual(futures["quote"]["code"], "BR2701")
            self.assertEqual(futures["technical"]["ma20"], 15345)
            self.assertEqual(futures["technical"]["latest_bar_date"], "2026-11-30")
            raw = json.loads(stored.raw_result)
            self.assertIn("盘后快照", raw["raw_response"])
            self.assertNotIn("sentiment_score", raw)
            self.assertIsNone(recovered["report"]["strategy"])

    def test_history_only_does_not_fill_current_quote(self):
        repo = Mock()
        repo.save.return_value = 123
        with (
            patch("data_provider.cn_futures_fetcher.get_cn_futures_contract_quote", return_value=None),
            patch("data_provider.cn_futures_fetcher.get_cn_futures_contract_history", return_value=HISTORY),
        ):
            response = analyze_cn_futures_contract("BR2701", query_id="futures-2", repository=repo,
                                                   report_language="en")

        self.assertIsNone(response["report"]["meta"]["current_price"])
        self.assertIsNone(response["report"]["meta"]["change_pct"])
        futures = response["report"]["details"]["futures_analysis"]
        self.assertIsNone(futures["quote"])
        self.assertEqual(futures["limitations"], ["A quote for this contract is currently unavailable."])
        self.assertIn("closed at 15440 on 2026-11-30", response["report"]["summary"]["analysis_summary"])

    def test_missing_market_evidence_does_not_persist_or_notify(self):
        repo = Mock()
        with (
            patch("data_provider.cn_futures_fetcher.get_cn_futures_contract_quote", return_value=None),
            patch("data_provider.cn_futures_fetcher.get_cn_futures_contract_history", return_value=None),
            patch("src.services.cn_futures_analysis_service._send_report") as notify,
        ):
            with self.assertRaisesRegex(ValueError, "暂时均不可用"):
                analyze_cn_futures_contract("BR2701", query_id="futures-3", repository=repo,
                                            report_language="zh", send_notification=True)
        repo.save.assert_not_called()
        notify.assert_not_called()
