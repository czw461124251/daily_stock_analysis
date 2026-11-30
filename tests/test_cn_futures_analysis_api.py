"""Exact futures identities remain typed across homepage analysis requests and queue retries."""

import json
import unittest
from datetime import datetime
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException

from api.v1.endpoints.analysis import get_analysis_status, trigger_analysis
from api.v1.schemas.analysis import AnalyzeRequest
from src.services.task_queue import AnalysisTaskQueue


def _result(stock_code, *, query_id, trace_id=None, **_kwargs):
    return {
        "query_id": query_id,
        "trace_id": trace_id or query_id,
        "stock_code": stock_code,
        "stock_name": "丁二烯橡胶2701",
        "created_at": "2026-11-30T15:20:00+08:00",
        "report": {
            "meta": {"id": 12, "asset_type": "futures", "report_type": "futures_contract"},
            "summary": {"analysis_summary": "已获取合约行情"},
            "details": {"futures_analysis": {"contract_code": "BR2701"}},
        },
    }


class FuturesAnalysisApiTests(unittest.TestCase):
    @patch("src.services.analysis_service.AnalysisService")
    @patch("src.services.cn_futures_analysis_service.analyze_cn_futures_contract", side_effect=_result)
    def test_sync_analysis_resolves_exact_futures_without_equity_service(self, analyze, stock_service):
        result = trigger_analysis(AnalyzeRequest(stock_code=" ＢＲ２７０１ ", notify=False))

        self.assertEqual(result.stock_code, "SHFE.BR2701")
        self.assertEqual(result.report["meta"], {"id": 12, "asset_type": "futures", "report_type": "futures_contract"})
        self.assertEqual(analyze.call_args.args, ("SHFE.BR2701",))
        self.assertFalse(analyze.call_args.kwargs["send_notification"])
        stock_service.assert_not_called()

        with self.assertRaises(HTTPException) as invalid:
            trigger_analysis(AnalyzeRequest(stock_code="BR2701.DCE", notify=False))
        self.assertEqual(invalid.exception.status_code, 400)
        self.assertEqual(analyze.call_count, 1)

    def test_queue_deduplicates_aliases_exposes_asset_and_retries_after_completion(self):
        queue = object.__new__(AnalysisTaskQueue)
        queue.__init__(max_workers=1)
        worker_started, release_worker = Event(), Event()

        def analyze(*args, **kwargs):
            worker_started.set()
            if not release_worker.wait(timeout=5):
                raise TimeoutError
            return _result(*args, **kwargs)

        with (
            patch("api.v1.endpoints.analysis.get_task_queue", return_value=queue),
            patch("src.services.cn_futures_analysis_service.analyze_cn_futures_contract", side_effect=analyze) as worker,
        ):
            try:
                first = trigger_analysis(AnalyzeRequest(stock_code="BR2701", async_mode=True, notify=False))
                self.assertEqual(first.status_code, 202)
                accepted = json.loads(first.body)
                task_id = accepted["task_id"]
                self.assertEqual(accepted["asset_type"], "futures")
                self.assertTrue(worker_started.wait(timeout=5))
                active = queue.get_task(task_id)
                self.assertEqual(active.stock_code, "SHFE.BR2701")
                self.assertEqual(active.report_type, "futures_contract")
                self.assertEqual(active.to_dict()["asset_type"], "futures")

                duplicate = trigger_analysis(AnalyzeRequest(stock_code="BR2701.SHFE", async_mode=True, notify=False))
                self.assertEqual(duplicate.status_code, 409)
                self.assertEqual(json.loads(duplicate.body)["existing_task_id"], task_id)

                release_worker.set()
                queue._futures[task_id].result(timeout=5)
                status = get_analysis_status(task_id)
                self.assertEqual(status.asset_type, "futures")
                self.assertEqual(status.result.query_id, task_id)
                self.assertEqual(status.result.report["meta"]["id"], 12)
                self.assertNotIn("action", status.result.report["summary"])

                retry = trigger_analysis(AnalyzeRequest(stock_code="shfe.br2701", async_mode=True, notify=False))
                self.assertEqual(retry.status_code, 202)
                self.assertNotEqual(json.loads(retry.body)["task_id"], task_id)
            finally:
                release_worker.set()
                queue.executor.shutdown(wait=True)
            self.assertEqual(worker.call_count, 2)

    @patch("src.storage.DatabaseManager.get_instance")
    @patch("api.v1.endpoints.analysis.get_task_queue")
    @patch("src.services.cn_futures_analysis_service.build_saved_cn_futures_analysis_result")
    def test_status_uses_saved_futures_report_when_task_left_queue(self, hydrate, get_queue, get_db):
        get_queue.return_value.get_task.return_value = None
        record = SimpleNamespace(code="SHFE.BR2701", report_type="futures_contract", raw_result="{}",
                                 name="丁二烯橡胶2701", created_at=datetime(2026, 11, 30))
        get_db.return_value.get_analysis_history.return_value = [record]
        hydrate.return_value = _result(record.code, query_id="evicted-task")

        status = get_analysis_status("evicted-task")

        hydrate.assert_called_once_with(record)
        self.assertEqual(status.asset_type, "futures")
        self.assertEqual(status.result.report["meta"]["id"], 12)
