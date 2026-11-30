"""Analyze and persist an exact mainland futures contract for the report workflow."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable

from data_provider.cn_futures_fetcher import parse_cn_futures_contract
from src.agent.cn_futures_chat import run_cn_futures_chat
from src.analyzer import AnalysisResult
from src.config import get_config
from src.core.stock_execution_context import raise_if_stock_cancelled
from src.enums import ReportType
from src.report_language import normalize_report_language
from src.repositories.analysis_repo import AnalysisRepository
from src.utils.data_processing import parse_json_field

logger = logging.getLogger(__name__)

FUTURES_CONTRACT_REPORT_TYPE = "futures_contract"
_COPY = {
    "zh": {
        "fetch": "正在获取期货合约报价和日线",
        "save": "正在保存期货合约分析",
        "empty": "该期货合约的报价和日线暂时均不可用。",
        "no_quote": "暂未取得该合约的报价。",
        "no_history": "暂未取得该合约的日线，无法计算均线和近期区间。",
        "undated_quote": "数据源未确认报价对应的交易日。",
        "different_dates": "报价与最近一根日线的交易日不同。",
        "quote_summary": "{name} {code} 的{basis}为 {price}。",
        "history_summary": "{name} {code} 最近一根日线收于 {close}，交易日为 {day}。",
        "post_close_snapshot": "盘后快照价格", "close": "收盘价", "latest_available": "数据源最新报价",
    },
    "en": {
        "fetch": "Fetching futures quote and daily bars",
        "save": "Saving futures contract analysis",
        "empty": "Neither a quote nor daily bars are currently available for this futures contract.",
        "no_quote": "A quote for this contract is currently unavailable.",
        "no_history": "Daily bars are unavailable, so moving averages and recent ranges cannot be calculated.",
        "undated_quote": "The provider did not confirm the quote trade date.",
        "different_dates": "The quote and the latest daily bar are from different trade dates.",
        "quote_summary": "{name} {code} had a {basis} of {price}.",
        "history_summary": "The latest daily bar for {name} {code} closed at {close} on {day}.",
        "post_close_snapshot": "post-close snapshot price", "close": "closing price",
        "latest_available": "latest available provider quote",
    },
    "ko": {
        "fetch": "선물 계약 시세와 일봉 조회 중",
        "save": "선물 계약 분석 저장 중",
        "empty": "현재 이 선물 계약의 시세와 일봉을 모두 확인할 수 없습니다.",
        "no_quote": "현재 이 계약의 시세를 확인할 수 없습니다.",
        "no_history": "일봉이 없어 이동평균과 최근 범위를 계산할 수 없습니다.",
        "undated_quote": "출처에서 시세의 거래일을 확인하지 못했습니다.",
        "different_dates": "시세와 최신 일봉의 거래일이 다릅니다.",
        "quote_summary": "{name} {code}의 {basis}는 {price}입니다.",
        "history_summary": "{name} {code}의 최신 일봉은 {day}에 {close}로 마감했습니다.",
        "post_close_snapshot": "장 마감 후 스냅샷 가격", "close": "종가", "latest_available": "출처의 최신 시세",
    },
}


@dataclass
class _FuturesAnalysisResult(AnalysisResult):
    futures_analysis: dict = field(default_factory=dict)
    trace_id: str | None = None

    def to_dict(self) -> dict:
        return {
            "asset_type": "futures",
            "code": self.code,
            "name": self.name,
            "trace_id": self.trace_id,
            "report_language": self.report_language,
            "analysis_summary": self.analysis_summary,
            "current_price": self.current_price,
            "change_pct": self.change_pct,
            "report_markdown": self.raw_response,
            "futures_analysis": self.futures_analysis,
        }


def _build_result(
    *, query_id: str, record_id: int, created_at: str | None, summary: str, raw: dict, snapshot: dict, futures: dict,
) -> dict:
    quote = futures.get("quote") or {}
    trace_id = snapshot.get("trace_id") or raw.get("trace_id") or query_id
    markdown = futures.get("markdown") or raw.get("report_markdown") or raw.get("raw_response")
    return {
        "query_id": query_id,
        "trace_id": trace_id,
        "stock_code": futures["code"],
        "stock_name": futures.get("name"),
        "created_at": created_at,
        "report": {
            "meta": {
                "id": record_id,
                "query_id": query_id,
                "trace_id": trace_id,
                "stock_code": futures["code"],
                "stock_name": futures.get("name"),
                "asset_type": "futures",
                "report_type": FUTURES_CONTRACT_REPORT_TYPE,
                "report_language": normalize_report_language(raw.get("report_language")),
                "created_at": created_at,
                "current_price": quote.get("price"),
                "change_pct": quote.get("change_pct"),
            },
            "summary": {"analysis_summary": summary},
            "strategy": None,
            "details": {
                "futures_analysis": futures,
                "report_markdown": markdown,
                "raw_result": raw,
                "context_snapshot": snapshot,
            },
        },
    }


def build_saved_cn_futures_analysis_result(record: Any) -> dict | None:
    """Restore the same report envelope from history after the job leaves memory."""
    if getattr(record, "report_type", None) != FUTURES_CONTRACT_REPORT_TYPE:
        return None
    raw = parse_json_field(record.raw_result)
    snapshot = parse_json_field(record.context_snapshot)
    if not isinstance(raw, dict) or not isinstance(snapshot, dict):
        return None
    futures = snapshot.get("futures_analysis")
    if not isinstance(futures, dict) or futures.get("code") != record.code:
        return None
    return _build_result(
        query_id=record.query_id, record_id=record.id,
        created_at=record.created_at.astimezone().isoformat() if record.created_at else snapshot.get("created_at"),
        summary=record.analysis_summary, raw=raw, snapshot=snapshot, futures=futures,
    )


def _send_report(markdown: str, code: str) -> None:
    from src.notification import NotificationService

    try:
        notifier = NotificationService()
        if notifier.is_available() and not notifier.send(
            markdown,
            email_stock_codes=[code],
            route_type="report",
            severity="info",
            dedup_key=f"report:single:{code}:{FUTURES_CONTRACT_REPORT_TYPE}",
            cooldown_key=f"report:single:{code}:{FUTURES_CONTRACT_REPORT_TYPE}",
        ):
            logger.warning("Futures contract %s notification was unsuccessful", code)
    except Exception:
        logger.warning("Futures contract %s notification failed", code, exc_info=True)


def analyze_cn_futures_contract(
    stock_code: str,
    *,
    query_id: str,
    report_type: str = "detailed",
    report_language: str | None = None,
    trace_id: str | None = None,
    send_notification: bool = False,
    progress_callback: Callable[[int, str], None] | None = None,
    repository: AnalysisRepository | None = None,
) -> dict:
    """Analyze observable quote and daily-bar facts, then persist one report."""
    identity = parse_cn_futures_contract(stock_code)
    if identity is None:
        raise ValueError("Invalid mainland futures contract code")
    code, exchange = identity
    canonical_code = f"{exchange}.{code}"
    language = normalize_report_language(report_language, default="")
    if not language:
        language = normalize_report_language(get_config().report_language)
    copy = _COPY[language]
    if progress_callback:
        progress_callback(10, copy["fetch"])
    raise_if_stock_cancelled()
    market = run_cn_futures_chat(stock_code, language=language, message="期货走势、区间与开仓风险")
    raise_if_stock_cancelled()
    quote, history = market.quote, market.history
    if quote is None and history is None:
        raise ValueError(copy["empty"])

    name = market.stock_name or code
    summary_name = "" if name == code else name
    limitations = []
    quote_date = quote.get("trading_date") if quote else None
    if quote is None:
        limitations.append(copy["no_quote"])
    elif quote_date is None:
        limitations.append(copy["undated_quote"])
    if history is None:
        limitations.append(copy["no_history"])
    else:
        latest = history["rows"][-1]
        if quote_date and latest["date"] != quote_date:
            limitations.append(copy["different_dates"])
    if quote is not None:
        basis = copy.get(quote.get("price_basis"), copy["latest_available"])
        summary = copy["quote_summary"].format(name=summary_name, code=code, basis=basis, price=f"{quote['price']:g}")
    else:
        summary = copy["history_summary"].format(name=summary_name, code=code, close=f"{latest['close']:g}", day=latest["date"])
    if not summary_name:
        summary = " ".join(summary.split())
    markdown = market.content
    futures = {
        "code": canonical_code,
        "contract_code": code,
        "name": name,
        "product": code.rstrip("0123456789"),
        "exchange": exchange,
        "quote": quote,
        "history": history,
        "technical": market.technical,
        "limitations": limitations,
        "markdown": markdown,
    }
    trace_id = trace_id or query_id
    created_at = datetime.now().astimezone().isoformat()
    snapshot = {
        "asset_type": "futures",
        "trace_id": trace_id,
        "created_at": created_at,
        "requested_report_type": ReportType.from_str(report_type).value,
        "futures_analysis": futures,
    }
    result = _FuturesAnalysisResult(
        code=canonical_code, name=name, sentiment_score=None, trend_prediction="", operation_advice="", report_language=language,
        analysis_summary=summary, current_price=quote.get("price") if quote else None,
        change_pct=quote.get("change_pct") if quote else None, raw_response=markdown,
        query_id=query_id, trace_id=trace_id, futures_analysis=futures,
        data_sources=" / ".join(dict.fromkeys(data["source"] for data in (quote, history) if data and data.get("source"))),
    )
    if progress_callback:
        progress_callback(75, copy["save"])
    raise_if_stock_cancelled()
    repo = repository if repository is not None else AnalysisRepository()
    record_id = repo.save(result=result, query_id=query_id, report_type=FUTURES_CONTRACT_REPORT_TYPE,
                          news_content=None, context_snapshot=snapshot)
    if not record_id:
        raise_if_stock_cancelled()
        raise RuntimeError("Futures contract analysis could not be saved")
    if send_notification:
        raise_if_stock_cancelled()
        _send_report(markdown, canonical_code)
    return _build_result(
        query_id=query_id, record_id=record_id, created_at=created_at, summary=summary,
        raw={**result.to_dict(), "raw_response": markdown, "data_sources": result.data_sources},
        snapshot=snapshot, futures=futures,
    )
