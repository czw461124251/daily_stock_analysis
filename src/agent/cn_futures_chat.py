"""Read quote and daily bars for an explicit mainland futures contract."""

import concurrent.futures
import json
import logging
import re
import time
from dataclasses import dataclass
from datetime import date
from math import isfinite
from statistics import mean
from typing import Any, Callable

from data_provider import cn_futures_fetcher
from src.agent.stream_events import stream_event
from src.report_language import normalize_report_language

logger = logging.getLogger(__name__)

_CODE_TOKEN = re.compile(
    r"(?<![A-Z0-9_.])(?:[A-Z]{2,6}[.:])?[A-Z]{1,4}[0-9]{3,4}(?:[.:][A-Z]{2,6})?(?![A-Z0-9_])",
    re.ASCII | re.IGNORECASE,
)
_QUICK_QUOTE = re.compile(r"实时|最新价|现价|报价|价格多少|涨跌幅|latest price|real.?time|\bquote\b|실시간|현재가", re.IGNORECASE)
_TECHNICAL = re.compile(
    r"走势|趋势|技术|均线|支撑|压力|风控|日线|历史|[kK]线|回调|trend|technical|support|resistance|daily bar|일봉|추세|이동평균",
    re.IGNORECASE,
)
_TRADING_CONTEXT = re.compile(
    r"买|卖|开仓|平仓|持有|开多|开空|做多|做空|多空|\b(buy|sell|short|long)\b|매수|매도",
    re.IGNORECASE,
)
_MARKET_FOLLOW_UP = re.compile(
    r"分析|再看|继续看|怎么看|怎么样|行情|成交|持仓|收盘|结算|涨跌|价格|风险|现在呢|刚才呢"
    r"|\b(price|market|settlement|volume|open interest|analy[sz]e)\b|거래량|미결제약정",
    re.IGNORECASE,
)
_DECLINED_LOOKUP = re.compile(
    r"^\s*(?:(?:先|暂时)\s*)?(?:不要|别|不用|无需|不必)(?:再)?(?:分析|查询|看|查|比较|对比)",
)
_TOOL_QUOTE = "get_cn_futures_contract_quote"
_TOOL_HISTORY = "get_cn_futures_contract_history"
_STAGE = "cn_futures_data"
_HISTORY_DAYS = 60
_COPY = {
    "title": ("期货合约行情", "Futures contract", "선물 계약 시세"),
    "exchange": ("交易所", "Exchange", "거래소"),
    "quote": ("报价快照", "Quote snapshot", "시세 스냅샷"),
    "quote_source": ("报价来源", "Quote source", "시세 출처"),
    "history": ("日线走势", "Daily bars", "일봉 추이"),
    "history_source": ("日线来源", "Daily-bar source", "일봉 출처"),
    "data_time": ("报价时间", "Quote time", "시세 시각"),
    "trade_date": ("行情交易日", "Trade date", "거래일"),
    "latest_price": ("价格", "Price", "가격"),
    "quote_basis": ("价格口径", "Price basis", "가격 기준"),
    "latest_available": ("数据源最新报价", "Latest available provider quote", "출처의 최근 시세"),
    "close": ("收盘价", "Close", "종가"),
    "post_close_snapshot": ("盘后快照", "Post-close snapshot", "장 마감 후 스냅샷"),
    "previous_settlement": ("上一交易日结算价", "Previous settlement", "직전 거래일 결제 가격"),
    "settlement": ("结算价", "Settlement", "결제 가격"),
    "change": ("较上一交易日结算价", "Change vs previous settlement", "직전 거래일 결제 가격 대비"),
    "date": ("日期", "Date", "날짜"),
    "open": ("开盘", "Open", "시가"),
    "high": ("最高", "High", "고가"),
    "low": ("最低", "Low", "저가"),
    "volume": ("成交量（手）", "Volume (contracts)", "거래량(계약)"),
    "oi": ("持仓量（手）", "Open interest (contracts)", "미결제약정(계약)"),
    "oi_change": ("持仓变化（手）", "Open interest change (contracts)", "미결제약정 증감(계약)"),
    "no_quote": (
        "该合约的报价暂不可用。",
        "A quote for this contract is currently unavailable.",
        "이 계약의 시세를 현재 확인할 수 없습니다.",
    ),
    "no_history": (
        "该合约的日线暂不可用。",
        "Daily bars for this contract are currently unavailable.",
        "이 계약의 일봉을 현재 확인할 수 없습니다.",
    ),
    "snapshot_unavailable": (
        "本轮未取得该合约的有效报价和日线，暂无法判断价格和趋势。",
        "Neither a verified quote nor daily bars were available for this contract, so the price and trend are undetermined.",
        "유효한 시세와 일봉을 모두 확인하지 못해 가격과 추세를 판단하기 어렵습니다.",
    ),
    "unknown": ("来源未提供", "Unavailable from source", "출처에서 제공하지 않음"),
    "latest_bar": (
        "取得 {count} 根日线，最近一根为 {date}，收盘 {close}。",
        "Retrieved {count} daily bars. The latest closed at {close} on {date}.",
        "일봉 {count}개를 확인했습니다. 가장 최근 거래일은 {date}이며 종가는 {close}입니다.",
    ),
    "moving_average": (
        "{period} 日收盘均线 {average}，最近收盘较均线 {change}。",
        "The {period}-session closing average was {average}. The latest close was {change} relative to that average.",
        "{period}일 종가 이동평균은 {average}이며 최근 종가는 이동평균 대비 {change}입니다.",
    ),
    "date_separation": (
        "报价与最新日线的交易日不同，表格按原始日期分别展示。",
        "The quote and latest daily bar refer to different trading dates and are shown with their original dates.",
        "시세와 최신 일봉의 거래일이 달라 각각 출처의 원래 날짜로 표시합니다.",
    ),
    "observed_range": (
        "近 {period} 个有完整高低价的交易日，最低 {low}、最高 {high}。可留意随后日线是否收出这个区间，"
        "再核对成交量与持仓变化是否同步。",
        "Across the latest {period} sessions with both highs and lows, the range was {low} to {high}. "
        "If a later session closes outside that range, check volume and changes in open interest for context.",
        "최근 고가와 저가가 확인된 {period}거래일의 범위는 {low}~{high}입니다. "
        "이 범위를 벗어나 마감하면 거래량과 미결제약정의 변화를 함께 확인할 수 있습니다.",
    ),
    "decision_context": (
        "均线和区间只描述既有走势。判断能否开仓还要结合保证金、合约流动性和你能承受的波动。",
        "Moving averages and observed ranges describe past trading. An entry decision also depends on margin, "
        "contract liquidity and the amount of fluctuation you can absorb.",
        "이동평균과 관측 범위는 과거 거래를 요약합니다. 진입 판단에는 증거금, 계약 유동성, 감내할 수 있는 변동폭도 필요합니다.",
    ),
}


@dataclass(frozen=True)
class CnFuturesChatResult:
    content: str
    stock_code: str
    stock_name: str | None
    tool_calls_log: list[dict[str, Any]]
    success: bool = True
    error: str | None = None
    backend: str = _STAGE
    quote: dict | None = None
    history: dict | None = None
    technical: dict | None = None

    @property
    def tool_calls(self) -> int:
        return len(self.tool_calls_log)

    @property
    def total_steps(self) -> int:
        return self.tool_calls


def extract_cn_futures_contract_spans(text: str) -> list[tuple[int, int, str]]:
    """Find known contract codes in already-normalized text, preserving offsets."""
    spans = []
    for match in _CODE_TOKEN.finditer(text):
        identity = cn_futures_fetcher.parse_cn_futures_contract(match.group())
        if identity:
            code, exchange = identity
            if cn_futures_fetcher.parse_cn_futures_contract(code) != identity:
                code = f"{exchange}.{code}"
            spans.append((match.start(), match.end(), code))
    return spans


def is_futures_market_follow_up(message: str) -> bool:
    return not _DECLINED_LOOKUP.match(message) and any(
        pattern.search(message)
        for pattern in (_QUICK_QUOTE, _TECHNICAL, _TRADING_CONTEXT, _MARKET_FOLLOW_UP)
    )


def _number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if isfinite(number) else None


def _format_number(value: Any, *, signed: bool = False, percentage: bool = False) -> str:
    number = _number(value)
    if number is None:
        return "—"
    if percentage:
        return f"{number:+.2f}%"
    return format(number, "+,.4f" if signed else ",.4f").rstrip("0").rstrip(".")


def _text(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    return " ".join(value.split()) or None


def _date(value: Any) -> str | None:
    if isinstance(value, str):
        try:
            return date.fromisoformat(value).isoformat()
        except ValueError:
            return None
    return None


def _same_contract(result: Any, identity: tuple[str, str]) -> bool:
    if not isinstance(result, dict) or result.get("error") or result.get("exchange") != identity[1]:
        return False
    code = _text(result.get("code"))
    return code is not None and _matches_contract_code(code, identity)


def _matches_contract_code(code: str, identity: tuple[str, str]) -> bool:
    resolved = cn_futures_fetcher.parse_cn_futures_contract(code)
    if resolved is None and code.upper() == identity[0]:
        resolved = cn_futures_fetcher.parse_cn_futures_contract(f"{identity[1]}.{code}")
    return resolved == identity


def _quote_data(result: Any, identity: tuple[str, str]) -> dict | None:
    if _same_contract(result, identity) and _number(result.get("price")) is not None:
        return result
    return None


def _history_data(result: Any, identity: tuple[str, str]) -> dict | None:
    if not _same_contract(result, identity) or not isinstance(result.get("rows"), (list, tuple)):
        return None
    valid_rows = {}
    for row in result["rows"]:
        if not isinstance(row, dict):
            continue
        trade_date = _date(row.get("date"))
        close = _number(row.get("close"))
        if row.get("code") and not _matches_contract_code(str(row["code"]), identity):
            continue
        if trade_date is not None and close is not None:
            valid_rows[trade_date] = dict(row, date=trade_date, close=close)
    if not valid_rows:
        return None
    return dict(result, rows=[valid_rows[day] for day in sorted(valid_rows)[-_HISTORY_DAYS:]])


def _run_tool(tool, handler, validate, *, identity, arguments, step, on_progress) -> tuple[dict | None, dict]:
    started_at = time.monotonic()
    on_progress(stream_event("tool_start", step=step, tool=tool))
    try:
        result = validate(handler(**arguments), identity)
    except Exception as exc:
        logger.warning("[FuturesChat] tool=%s code=%s failed: %s", tool, identity[0], type(exc).__name__)
        result = None
    duration = round(time.monotonic() - started_at, 2)
    success = result is not None
    on_progress(stream_event("tool_done", step=step, tool=tool, success=success, duration=duration))
    return result, {
        "step": step,
        "tool": tool,
        "arguments": arguments,
        "success": success,
        "duration": duration,
        "result_length": len(json.dumps(result, ensure_ascii=False, default=str)) if success else 0,
        "cached": bool(result and result.get("cache_hit") is True),
    }


def _summarize_technical(history: dict | None) -> dict:
    rows = history["rows"] if history else []
    ranges = [(_number(row.get("low")), _number(row.get("high"))) for row in rows[-20:]]
    ranges = [(low, high) for low, high in ranges if low is not None and high is not None and low <= high]
    return {
        **{f"ma{period}": mean(row["close"] for row in rows[-period:]) if len(rows) >= period else None
           for period in (5, 10, 20)},
        "range_low": min((low for low, _ in ranges), default=None),
        "range_high": max((high for _, high in ranges), default=None),
        "range_sessions": len(ranges),
        "latest_bar_date": rows[-1]["date"] if rows else None,
    }


def _render_answer(
    code: str, exchange: str, name: str | None, quote: dict | None, history: dict | None, language: str, message: str,
    technical_summary: dict,
) -> str:
    language_index = ("zh", "en", "ko").index(normalize_report_language(language))
    text = {key: names[language_index] for key, names in _COPY.items()}
    title = f"{name} · {code}" if name and name.upper() != code and code not in name.upper() else name or code
    lines = [f"## {title} · {text['title']}", "", f"**{text['exchange']}** · {exchange}"]
    if not quote and not history:
        lines.extend(["", text["snapshot_unavailable"]])
        return "\n".join(lines)

    def fact(label: str, value: str) -> str:
        return f"- **{text[label]}** · {value}"

    lines.extend(["", f"### {text['quote']}", ""])
    if quote:
        source = _text(quote.get("source")) or text["unknown"]
        basis = text.get(_text(quote.get("price_basis")), text["unknown"])
        lines.extend([
            fact("latest_price", _format_number(quote["price"])),
            fact("quote_basis", basis),
            fact("change", _format_number(quote.get("change_pct"), percentage=True)),
            fact("previous_settlement", _format_number(quote.get("prev_settlement"))),
            fact("trade_date", _date(quote.get("trading_date")) or text["unknown"]),
            fact("data_time", _text(quote.get("quote_time")) or text["unknown"]),
            fact("quote_source", source),
            fact("volume", _format_number(quote.get("volume"))),
            fact("oi", _format_number(quote.get("open_interest"))),
            fact("oi_change", _format_number(quote.get("open_interest_change"), signed=True)),
        ])
        if _number(quote.get("settlement")) is not None:
            lines.append(fact("settlement", _format_number(quote["settlement"])))
        for field in ("open", "high", "low"):
            if _number(quote.get(field)) is not None:
                lines.append(fact(field, _format_number(quote[field])))
    else:
        lines.append(text["no_quote"])

    lines.extend(["", f"### {text['history']}", ""])
    if not history:
        lines.append(text["no_history"])
        return "\n".join(lines)

    rows = history["rows"]
    latest = rows[-1]
    lines.extend([
        fact("history_source", _text(history.get("source")) or text["unknown"]),
        "", text["latest_bar"].format(count=len(rows), date=latest["date"], close=_format_number(latest["close"])),
    ])
    technical = bool(_TECHNICAL.search(message))
    trading_context = bool(_TRADING_CONTEXT.search(message))
    if quote_date := (_date(quote.get("trading_date")) if quote else None):
        if quote_date != latest["date"]:
            lines.extend(["", text["date_separation"]])
    if _QUICK_QUOTE.search(message) and not (technical or trading_context):
        return "\n".join(lines)

    for period in (5, 20):
        average = technical_summary[f"ma{period}"]
        if average is not None:
            change = (latest["close"] / average - 1) * 100 if average else None
            lines.append(text["moving_average"].format(
                period=period, average=_format_number(average), change=_format_number(change, percentage=True),
            ))
    if (technical or trading_context) and technical_summary["range_sessions"] >= 5:
        lines.extend(["", text["observed_range"].format(
            period=technical_summary["range_sessions"],
            low=_format_number(technical_summary["range_low"]),
            high=_format_number(technical_summary["range_high"]),
        )])
    if trading_context:
        lines.extend(["", text["decision_context"]])

    table_keys = ("date", "open", "high", "low", "close", "volume")
    lines.extend(["", f"| {' | '.join(text[key] for key in table_keys)} |", "| --- | ---: | ---: | ---: | ---: | ---: |"])
    for row in reversed(rows[-5:]):
        values = [_format_number(row.get(key)) for key in table_keys[1:]]
        lines.append(f"| {row['date']} | {' | '.join(values)} |")
    return "\n".join(lines)


def run_cn_futures_chat(
    code: str, *, message: str = "", language: str = "zh", progress_callback: Callable | None = None,
) -> CnFuturesChatResult:
    """Execute both exact-contract reads independently of model tool selection."""
    identity = cn_futures_fetcher.parse_cn_futures_contract(code)
    if identity is None:
        raise ValueError("Invalid mainland futures contract code")
    canonical_code, exchange = identity
    provider_code = canonical_code if cn_futures_fetcher.parse_cn_futures_contract(canonical_code) == identity else code

    def on_progress(event: dict):
        if progress_callback is not None:
            progress_callback(event)

    on_progress(stream_event("stage_start", stage=_STAGE))
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
        quote_task = executor.submit(
            _run_tool, _TOOL_QUOTE, cn_futures_fetcher.get_cn_futures_contract_quote, _quote_data,
            identity=identity, arguments={"code": provider_code}, step=1, on_progress=on_progress,
        )
        history_task = executor.submit(
            _run_tool, _TOOL_HISTORY, cn_futures_fetcher.get_cn_futures_contract_history, _history_data,
            identity=identity, arguments={"code": provider_code, "days": _HISTORY_DAYS}, step=2, on_progress=on_progress,
        )
        quote, quote_trace = quote_task.result()
        history, history_trace = history_task.result()
    name = _text((quote or {}).get("name")) or _text((history or {}).get("name"))
    technical = _summarize_technical(history)
    content = _render_answer(canonical_code, exchange, name, quote, history, language, message, technical)
    status = "success" if quote is not None and history is not None else "partial" if quote or history else "failed"
    on_progress(stream_event("stage_done", stage=_STAGE, status=status))
    return CnFuturesChatResult(
        content, canonical_code, name, [quote_trace, history_trace], quote=quote, history=history, technical=technical,
    )
