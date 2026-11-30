"""Build the mainland futures recap from a normalized exchange snapshot."""

from dataclasses import dataclass
from datetime import date, datetime
import json
import logging
from math import isfinite
from statistics import mean
from typing import Any

from src.report_language import normalize_report_language


REGION = "cn_futures"
logger = logging.getLogger(__name__)
_EXCHANGES = {
    "SHFE": ("上期所", "Shanghai Futures Exchange", "상하이선물거래소"),
    "INE": ("上海国际能源交易中心", "Shanghai International Energy Exchange", "상하이국제에너지거래소"),
    "DCE": ("大商所", "Dalian Commodity Exchange", "다롄상품거래소"),
    "CZCE": ("郑商所", "Zhengzhou Commodity Exchange", "정저우상품거래소"),
    "GFEX": ("广期所", "Guangzhou Futures Exchange", "광저우선물거래소"),
    "CFFEX": ("中金所", "China Financial Futures Exchange", "중국금융선물거래소"),
}
_CATEGORIES = {
    "commodity": ("商品期货", "Commodity futures", "상품선물"),
    "financial": ("金融期货", "Financial futures", "금융선물"),
}
_TEXT = {
    "title": ("国内期货复盘", "China Futures Review", "중국 선물 시황 리뷰"),
    "overview": ("盘面概览", "Market overview", "시장 개요"),
    "categories": ("类别分布", "Futures by category", "유형별 선물"),
    "exchanges": ("交易所覆盖", "Exchange coverage", "거래소별 데이터"),
    "movers": ("领涨与领跌", "Gainers and losers", "상승·하락 상위"),
    "participation": ("成交与持仓", "Volume and open interest", "거래량과 미결제약정"),
    "analysis": ("AI 盘面解读", "AI market commentary", "AI 시황 해설"),
    "analysis_observations": ("盘面观察", "Observations", "시장 관찰"),
    "analysis_watch": ("下一交易日观察", "Next-session watch", "다음 거래일 관찰"),
    "products": ("全部品种代表合约", "Representative contracts by product", "상품별 대표 계약"),
    "risks": ("风险与数据说明", "Risks and data notes", "위험 및 데이터 안내"),
    "date": ("行情交易日", "Quote trading date", "시세 거래일"),
    "requested": ("目标交易日", "Requested trading date", "요청 거래일"),
    "fetched": ("采集时间", "Retrieved at", "수집 시각"),
    "source": ("数据来源", "Source", "데이터 출처"),
    "quote_time": ("报价时间", "Quote time", "시세 시각"),
    "basis": ("价格口径", "Price basis", "가격 기준"),
    "close": ("收盘价", "Close", "종가"),
    "latest": ("最新价", "Latest quote", "최근 시세"),
    "post_close_snapshot": ("盘后快照", "Post-close snapshot", "장 마감 후 스냅샷"),
    "close_or_post_close_snapshot": ("收盘价或盘后快照", "Close or post-close snapshot", "종가 또는 장 마감 후 스냅샷"),
    "settlement": ("结算价", "Settlement", "결제 가격"),
    "prev_settlement": ("与上一交易日结算价比较", "Compared with previous settlement", "직전 거래일 결제 가격 대비"),
    "coverage": ("覆盖范围", "Coverage", "데이터 범위"),
    "coverage_line": (
        "当日覆盖 {exchange_count}/{expected} 家交易所、{contract_count} 个合约、{product_count} 个品种。"
        "快照共 {all_contracts} 个合约、{all_products} 个品种",
        "{exchange_count}/{expected} exchanges, {contract_count} contracts and {product_count} products on the trade date. "
        "The full snapshot contains {all_contracts} contracts and {all_products} products",
        "해당 거래일 거래소 {exchange_count}/{expected}곳, 계약 {contract_count}개, 상품 {product_count}개. "
        "스냅샷 전체 계약 {all_contracts}개, 상품 {all_products}개",
    ),
    "breadth_line": (
        "{compared} 个可比品种中，上涨 {up}、下跌 {down}、持平 {flat}，等权平均涨跌幅 {avg}",
        "Among {compared} comparable products, {up} rose, {down} fell and {flat} were flat. The equal-weight mean was {avg}",
        "비교 가능한 상품 {compared}개 중 상승 {up}개, 하락 {down}개, 보합 {flat}개. 동일 가중 평균 {avg}",
    ),
    "breadth_unavailable": (
        "缺少带明确交易日和涨跌幅的代表合约，暂无可比的涨跌统计。",
        "No representative contracts have both a confirmed trade date and a price change for comparison.",
        "거래일과 등락률이 모두 확인된 대표 계약이 없어 등락 통계를 산출할 수 없습니다.",
    ),
    "category_comparison": (
        "商品期货代表合约等权平均 {commodity}，金融期货 {financial}，金融与商品的平均涨跌幅相差 {gap} 个百分点。",
        "The equal-weight mean was {commodity} for commodity futures and {financial} for financial futures, "
        "a difference of {gap} percentage points.",
        "상품선물의 동일 가중 평균은 {commodity}, 금융선물은 {financial}로 차이는 {gap}%p입니다.",
    ),
    "up": ("上涨", "Up", "상승"),
    "down": ("下跌", "Down", "하락"),
    "flat": ("持平", "Flat", "보합"),
    "average": ("平均涨跌幅", "Mean change", "평균 등락률"),
    "group": ("分组", "Group", "그룹"),
    "product": ("品种", "Product", "상품"),
    "product_count": ("品种数", "Products", "상품 수"),
    "contract_count": ("合约数", "Contracts", "계약 수"),
    "contract": ("合约", "Contract", "계약"),
    "exchange": ("交易所", "Exchange", "거래소"),
    "category": ("类别", "Category", "유형"),
    "price": ("价格", "Price", "가격"),
    "change": ("涨跌幅", "Change", "등락률"),
    "volume": ("成交量（手）", "Volume (contracts)", "거래량(계약)"),
    "open_interest": ("持仓量（手）", "Open interest (contracts)", "미결제약정(계약)"),
    "open_interest_change": ("持仓变化（手）", "Open interest change (contracts)", "미결제약정 증감(계약)"),
    "volume_leaders": ("成交量前列合约", "Most active contracts by volume", "거래량 상위 계약"),
    "oi_leaders": ("持仓变化幅度前列合约", "Largest open-interest changes", "미결제약정 증감폭 상위 계약"),
    "gain_leaders": ("涨幅前列品种", "Top gaining products", "상승률 상위 상품"),
    "loss_leaders": ("跌幅前列品种", "Top declining products", "하락률 상위 상품"),
    "participation_line": (
        "同日合约中，成交量覆盖 {volume}/{all}，持仓量覆盖 {oi}/{all}，持仓变化覆盖 {oi_change}/{all}。",
        "Same-day contract coverage was {volume}/{all} for volume, {oi}/{all} for open interest and "
        "{oi_change}/{all} for changes in open interest.",
        "동일 거래일 계약 중 거래량은 {volume}/{all}, 미결제약정은 {oi}/{all}, 증감은 {oi_change}/{all}을 확인했습니다.",
    ),
    "paired_line": (
        "有价格涨跌幅和持仓变化的 {total} 个代表合约中，价格上涨且增仓 {up_add} 个，"
        "价格下跌且增仓 {down_add} 个，价格上涨且减仓 {up_reduce} 个，价格下跌且减仓 {down_reduce} 个。",
        "Of {total} representative contracts with both price and open-interest changes, {up_add} rose with higher open "
        "interest, {down_add} fell with higher open interest, {up_reduce} rose with lower open interest and {down_reduce} "
        "fell with lower open interest.",
        "등락률과 미결제약정 증감이 모두 있는 대표 계약 {total}개 중 가격 상승·약정 증가 {up_add}개, "
        "가격 하락·약정 증가 {down_add}개, 가격 상승·약정 감소 {up_reduce}개, 가격 하락·약정 감소 {down_reduce}개입니다.",
    ),
    "product_method": (
        "每个交易所的每个品种只计一次，优先标记的主力合约，其次按持仓量、成交量选代表。涨跌排名只使用同一已确认交易日的行情。",
        "Each exchange/product counts once. Prefer the flagged main contract, then open interest, then volume. "
        "Rankings use quotes from the same confirmed trade date.",
        "거래소·상품별로 한 번만 집계합니다. 주력 계약을 우선하고 미결제약정, 거래량 순으로 대표 계약을 정합니다. "
        "순위는 동일한 거래일로 확인된 시세만 사용합니다.",
    ),
    "no_rows": ("暂无可用数据。", "No data available.", "사용 가능한 데이터가 없습니다."),
    "missing": ("当日暂无覆盖", "No same-day coverage", "당일 데이터 없음"),
    "missing_change": ("缺涨跌幅", "Missing change", "등락률 누락"),
    "unknown_date": ("交易日未确认", "Trade date unconfirmed", "거래일 미확인"),
    "different_date": (
        "已确认的行情交易日与目标交易日不同。以下统计按实际行情交易日展示。",
        "The confirmed quote trade date differs from the requested date. Statistics use the actual quote trade date.",
        "확인된 시세 거래일이 요청 거래일과 다릅니다. 통계는 실제 시세 거래일 기준으로 표시합니다.",
    ),
    "mixed_dates": (
        "部分合约为其他交易日或交易日未确认，品种表保留其记录及日期。",
        "Some contracts are from other trade dates or are undated. Their records and dates remain in the products table.",
        "일부 계약은 다른 거래일 또는 거래일 미확인 상태입니다. 상품 표에 해당 기록과 날짜를 표시합니다.",
    ),
    "snapshot_only": (
        "持仓增减反映未平仓合约数量变化。资金净流入或哪一方主动交易需要另行验证。"
        "不同品种每手规模不同，成交手数反映合约数量。",
        "Changes in open interest measure the number of outstanding contracts. Net flows and which side initiated a trade "
        "require separate data. Contract counts measure activity across products with different contract sizes.",
        "미결제약정 증감은 정산되지 않은 계약 수의 변화입니다. 자금 순유입과 매매의 주도 방향에는 별도의 데이터가 필요합니다. "
        "상품마다 계약 단위가 다르며 거래량은 거래된 계약 수를 나타냅니다.",
    ),
    "market_risk": (
        "关注合约换月、保证金和涨跌停变化。夜盘归属以数据源确认的交易日为准。",
        "Check contract rolls, margin and price-limit changes. Night-session trade dates follow the data source.",
        "계약 롤오버, 증거금과 가격제한폭 변경에 유의하세요. 야간장 거래일은 데이터 출처의 기준을 따릅니다.",
    ),
    "up_move": ("上涨品种较多", "More products rose than fell", "상승 상품 우세"),
    "down_move": ("下跌品种较多", "More products fell than rose", "하락 상품 우세"),
    "balanced": ("品种涨跌分布均衡", "Balanced product breadth", "상품 등락 균형"),
    "unavailable": ("行情不足", "Insufficient data", "데이터 부족"),
}


@dataclass(frozen=True)
class CnFuturesReviewResult:
    report: str
    structured_payload: dict[str, Any]
    market_light_snapshot: None = None


def _number(value: Any, *, nonnegative: bool = False) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        result = float(str(value).strip().replace(",", "").removesuffix("%"))
    except (ValueError, TypeError, OverflowError):
        return None
    if not isfinite(result) or (nonnegative and result < 0):
        return None
    return result


def _text(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    return " ".join(value.split()) or None


def _trade_date(value: Any) -> str | None:
    try:
        return date.fromisoformat(str(value)).isoformat()
    except (ValueError, TypeError):
        return None


def _timestamp(value: Any) -> str | None:
    return value.isoformat() if isinstance(value, datetime) else _text(value)


def _contract(row: Any, snapshot_source: str | None) -> dict[str, Any] | None:
    if not isinstance(row, dict):
        return None
    exchange = str(row.get("exchange") or "").strip().upper()
    code = str(row.get("code") or "").strip().upper()
    product = str(row.get("product") or "").strip().upper()
    if not (exchange in _EXCHANGES and code and product):
        return None
    category = _text(row.get("category"))
    if category not in _CATEGORIES:
        category = "financial" if exchange == "CFFEX" else "commodity"
    return {
        "code": code,
        "name": _text(row.get("name")) or code,
        "exchange": exchange,
        "category": category,
        "product": product,
        "price": _number(row.get("price")),
        "change_pct": _number(row.get("change_pct")),
        "volume": _number(row.get("volume"), nonnegative=True),
        "turnover": _number(row.get("turnover"), nonnegative=True),
        "open_interest": _number(row.get("open_interest"), nonnegative=True),
        "open_interest_change": _number(row.get("open_interest_change")),
        "settlement": _number(row.get("settlement")),
        "prev_settlement": _number(row.get("prev_settlement")),
        "trading_date": _trade_date(row.get("trading_date")),
        "quote_time": _timestamp(row.get("quote_time") or row.get("as_of")),
        "price_basis": _text(row.get("price_basis")),
        "source": _text(row.get("source")) or snapshot_source,
        "is_main": row.get("is_main") is True,
    }


def _contract_quality(row: dict[str, Any]) -> tuple:
    return (
        row["trading_date"] or "",
        row["price"] is not None,
        row["change_pct"] is not None,
        row["is_main"],
        row["quote_time"] or "",
    )


def _prefer_representative(row: dict[str, Any]) -> tuple:
    return (
        row["is_main"],
        row["open_interest"] if row["open_interest"] is not None else -1,
        row["volume"] if row["volume"] is not None else -1,
    )


def _product_rows(contracts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    products: dict[tuple[str, str], dict[str, Any]] = {}
    for row in contracts:
        key = (row["exchange"], row["product"])
        rank = (row["trading_date"] or "", *_prefer_representative(row))
        current = products.get(key)
        if current is None or rank > (current["trading_date"] or "", *_prefer_representative(current)):
            products[key] = row
    return list(products.values())


def _breadth(products: list[dict[str, Any]]) -> dict[str, Any]:
    changes = [row["change_pct"] for row in products if row["change_pct"] is not None]
    return {
        "up_count": sum(change > 0 for change in changes),
        "down_count": sum(change < 0 for change in changes),
        "flat_count": sum(change == 0 for change in changes),
        "missing_count": len(products) - len(changes),
        "average_change_pct": mean(changes) if changes else None,
    }


def _groups(
    labels: dict[str, tuple[str, str, str]],
    language_index: int,
    dimension: str,
    products: list[dict[str, Any]],
    contracts: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    groups = []
    for key, label in labels.items():
        group_products = [row for row in products if row[dimension] == key]
        groups.append({
            "key": key,
            "label": label[language_index],
            "product_count": len(group_products),
            "contract_count": sum(row[dimension] == key for row in contracts),
            **_breadth(group_products),
        })
    return groups


def _leaders(products: list[dict[str, Any]], contracts: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    movers = [row for row in products if row["change_pct"] is not None]
    volume = [row for row in contracts if row["volume"] is not None and row["volume"] > 0]
    oi_changes = [row for row in contracts if row["open_interest_change"]]
    return {
        "gainers": sorted((row for row in movers if row["change_pct"] > 0), key=lambda row: -row["change_pct"])[:5],
        "losers": sorted((row for row in movers if row["change_pct"] < 0), key=lambda row: row["change_pct"])[:5],
        "volume": sorted(volume, key=lambda row: -row["volume"])[:5],
        "open_interest_change": sorted(oi_changes, key=lambda row: -abs(row["open_interest_change"]))[:5],
    }


def _participation(products: list[dict[str, Any]]) -> dict[str, int]:
    pairs = [
        (row["change_pct"], row["open_interest_change"])
        for row in products
        if row["change_pct"] is not None and row["open_interest_change"] is not None
    ]
    return {
        "total": len(pairs),
        "up_add": sum(price > 0 and oi > 0 for price, oi in pairs),
        "down_add": sum(price < 0 and oi > 0 for price, oi in pairs),
        "up_reduce": sum(price > 0 and oi < 0 for price, oi in pairs),
        "down_reduce": sum(price < 0 and oi < 0 for price, oi in pairs),
    }


def _exchange_sources(raw: Any) -> dict[str, dict[str, Any]]:
    if not isinstance(raw, dict):
        return {}
    return {
        code: {
            "status": _text(data.get("status")),
            "source": _text(data.get("source")),
            "count": _number(data.get("count"), nonnegative=True),
            "trading_date": _trade_date(data.get("trading_date")),
        }
        for code, data in raw.items() if code in _EXCHANGES and isinstance(data, dict)
    }


def _format_number(value: float | None, *, signed: bool = False) -> str:
    if value is None:
        return "—"
    specification = "+,.2f" if signed else ",.2f"
    return format(value, specification).rstrip("0").rstrip(".")


def _format_pct(value: float | None) -> str:
    return f"{value:+.2f}%" if value is not None else "—"


def _markdown_table(headers: list[str], rows: list[list[Any]]) -> str:
    def markdown_row(values: list[Any]) -> str:
        escaped = [str(value).replace("\\", "\\\\").replace("|", "\\|") for value in values]
        return f"| {' | '.join(escaped)} |"

    return "\n".join([markdown_row(headers), markdown_row(["---"] * len(headers)), *map(markdown_row, rows)])


def _quote_table(rows: list[dict[str, Any]], text: dict[str, str], *, all_products: bool = False) -> str:
    if not rows:
        return text["no_rows"]
    columns = ["product", "contract", "exchange", "price", "change", "volume", "open_interest", "open_interest_change"]
    if all_products:
        columns += ["date", "quote_time", "source"]
    values = []
    for row in rows:
        contract = row["code"] if row["code"] == row["name"] else f"{row['code']} {row['name']}"
        values.append([
            row["product"], contract, row["exchange"],
            _format_number(row["price"]), _format_pct(row["change_pct"]),
            _format_number(row["volume"]), _format_number(row["open_interest"]),
            _format_number(row["open_interest_change"], signed=True),
        ])
        if all_products:
            values[-1] += [row["trading_date"] or "—", row["quote_time"] or "—", row["source"] or "—"]
    return _markdown_table([text[column] for column in columns], values)


def _group_table(groups: list[dict[str, Any]], text: dict[str, str], sources: dict | None = None) -> str:
    columns = ["group", "product_count", "contract_count", "up", "down", "flat", "missing_change", "average"]
    values = []
    for group in groups:
        values.append([
            f"{group['label']} ({group['key']})" if sources is not None else group["label"],
            group["product_count"], group["contract_count"], group["up_count"], group["down_count"],
            group["flat_count"], group["missing_count"], _format_pct(group["average_change_pct"]),
        ])
        if sources is not None:
            values[-1].append(sources.get(group["key"], {}).get("source") or "—")
    if sources is not None:
        columns.append("source")
    return _markdown_table([text[key] for key in columns], values)


def _render_report(title: str, sections: list[dict[str, str]]) -> str:
    parts = [f"## {title}"]
    for section in sections:
        if section["key"] != "overview":
            parts.append(f"### {section['title']}")
        parts.append(section["markdown"])
    return "\n\n".join(parts)


def build_cn_futures_review(
    snapshot: dict[str, Any], *, language: str = "zh", analyzer: Any = None,
) -> CnFuturesReviewResult:
    """Rank like-for-like trade-date data while retaining every returned contract for inspection."""
    normalized_language = normalize_report_language(language)
    language_index = ("zh", "en", "ko").index(normalized_language)
    text = {key: values[language_index] for key, values in _TEXT.items()}
    source = _text(snapshot.get("source"))
    unique: dict[tuple[str, str], dict[str, Any]] = {}
    for raw in snapshot.get("rows") or []:
        row = _contract(raw, source)
        if row is None:
            continue
        key = (row["exchange"], row["code"])
        current = unique.get(key)
        if current is None or _contract_quality(row) > _contract_quality(current):
            unique[key] = row
    contracts = sorted(unique.values(), key=lambda row: (row["exchange"], row["product"], row["code"]))
    products = _product_rows(contracts)
    trading_dates = sorted({row["trading_date"] for row in contracts if row["trading_date"]})
    requested_date = _trade_date(snapshot.get("requested_date"))
    snapshot_date = _trade_date(snapshot.get("trading_date"))
    trading_date = snapshot_date if snapshot_date in trading_dates else (trading_dates[-1] if trading_dates else None)
    same_day = [row for row in contracts if trading_date and row["trading_date"] == trading_date]
    same_day_products = _product_rows(same_day)
    breadth = _breadth(same_day_products)
    comparable = len(same_day_products) - breadth["missing_count"]
    covered_exchanges = [code for code in _EXCHANGES if any(row["exchange"] == code for row in same_day)]
    missing_exchanges = [code for code in _EXCHANGES if code not in covered_exchanges]
    missing_products = {
        row["product"] for row in products if not trading_date or row["trading_date"] != trading_date
    } | {
        row["product"] for row in same_day_products if row["change_pct"] is None
    }
    missing_products.update(str(product) for product in snapshot.get("missing_products") or [] if product)
    counts = {
        "quoted_contract_count": sum(row["price"] is not None for row in same_day),
        "volume_contract_count": sum(row["volume"] is not None for row in same_day),
        "open_interest_contract_count": sum(row["open_interest"] is not None for row in same_day),
        "open_interest_change_contract_count": sum(row["open_interest_change"] is not None for row in same_day),
    }
    coverage = {
        "expected_exchanges": list(_EXCHANGES),
        "covered_exchanges": covered_exchanges,
        "missing_exchanges": missing_exchanges,
        "missing_products": sorted(missing_products),
        "contract_count": len(contracts),
        "product_count": len(products),
        "same_day_contract_count": len(same_day),
        "same_day_product_count": len(same_day_products),
        "comparable_product_count": comparable,
        **counts,
    }
    different_date = bool(requested_date and trading_date and requested_date != trading_date)
    mixed_dates = len(same_day) < len(contracts)
    warnings = [_text(warning) for warning in snapshot.get("warnings") or []]
    warnings = [warning for warning in warnings if warning]
    if not contracts:
        status = "unavailable"
    elif (not comparable or missing_exchanges or missing_products or different_date or mixed_dates or warnings
          or any(count < len(same_day) for count in counts.values())):
        status = "partial"
    else:
        status = "available"
    futures = {
        "status": status,
        "source": source,
        "fetched_at": _timestamp(snapshot.get("fetched_at")),
        "requested_date": requested_date,
        "trading_date": trading_date,
        "trading_dates": trading_dates,
        "price_basis": _text(snapshot.get("price_basis")),
        "change_basis": _text(snapshot.get("change_basis")),
        "warnings": warnings,
        "exchange_sources": _exchange_sources(snapshot.get("coverage")),
        "coverage": coverage,
        "breadth": breadth,
        "categories": _groups(_CATEGORIES, language_index, "category", same_day_products, same_day),
        "exchanges": _groups(_EXCHANGES, language_index, "exchange", same_day_products, same_day),
        "products": products,
        "contracts": contracts,
        "leaders": _leaders(same_day_products, same_day),
        "participation": _participation(same_day_products),
    }
    sections, conclusion, market_status = _sections(futures, text, different_date=different_date, mixed_dates=mixed_dates)
    comparable_exchanges = {row["exchange"] for row in same_day_products if row["change_pct"] is not None}
    unpriced_active_products = any(
        row["change_pct"] is None and (row["is_main"] or row["volume"] or row["open_interest"])
        for row in same_day_products
    )
    if comparable_exchanges == _EXCHANGES.keys() and not (different_date or mixed_dates or unpriced_active_products):
        commentary = _generate_commentary(futures, analyzer, normalized_language)
        if commentary:
            sections.insert(-1, {
                "key": "analysis",
                "title": text["analysis"],
                "markdown": "\n\n".join(
                    f"**{text['analysis_' + key]}** · {commentary[key]}" for key in ("observations", "watch")
                ),
            })
    report = _render_report(text["title"], sections)
    return CnFuturesReviewResult(report=report, structured_payload={
        "version": 1,
        "kind": "market_review",
        "region": REGION,
        "language": normalized_language,
        "title": text["title"],
        "date": trading_date,
        "sections": sections,
        "summary": {"market_status": market_status, "core_conclusion": conclusion},
        "futures": futures,
        "markdown_report": report,
    })


def _generate_commentary(futures: dict, analyzer: Any, language: str) -> dict[str, str] | None:
    generate = getattr(analyzer, "generate_text", None)
    if not callable(generate):
        return None
    leader_fields = ("code", "product", "exchange", "change_pct", "volume", "open_interest_change")
    market_data = {
        "trade_date": futures["trading_date"],
        "price_basis": futures["price_basis"],
        "change_basis": futures["change_basis"],
        "coverage": futures["coverage"],
        "breadth": futures["breadth"],
        "categories": futures["categories"],
        "exchanges": futures["exchanges"],
        "participation": futures["participation"],
        "leaders": {
            key: [{field: row[field] for field in leader_fields} for row in rows[:3]]
            for key, rows in futures["leaders"].items()
        },
    }
    language_name = {"zh": "Simplified Chinese", "en": "English", "ko": "Korean"}[language]
    prompt = (
        f"Write a short mainland China futures market recap in {language_name}, using only the single-session data below. "
        "Describe how product breadth and price changes compare across commodity and financial futures, and discuss "
        "volume or open interest only where the fields are available. Provide one conditional next-session observation "
        "about momentum, participation or contract roll. Open interest is not capital flow or evidence of who "
        "initiated a trade. Do not invent news, historical trends, cash flows, levels or returns. Do not give order or "
        "position-size instructions. Return only a JSON object with two nonempty plain-text strings, observations "
        "and watch. Keep each string under 300 characters.\n\n"
        + json.dumps(market_data, ensure_ascii=False)
    )
    try:
        response = generate(prompt, max_tokens=500, temperature=0.2)
        if not isinstance(response, str) or len(response) > 4000:
            return None
        response = response.strip().removeprefix("```json").removesuffix("```").strip()
        parsed = json.loads(response)
        if not isinstance(parsed, dict):
            return None
        observations, watch = _text(parsed.get("observations")), _text(parsed.get("watch"))
        if observations and watch and max(len(observations), len(watch)) <= 300:
            return {"observations": observations, "watch": watch}
    except Exception as exc:
        logger.info("[FuturesReview] Commentary unavailable: %s", type(exc).__name__)
    return None


def _sections(
    futures: dict, text: dict[str, str], *, different_date: bool, mixed_dates: bool,
) -> tuple[list[dict[str, str]], str, str]:
    coverage, breadth = futures["coverage"], futures["breadth"]
    comparable, up, down = coverage["comparable_product_count"], breadth["up_count"], breadth["down_count"]
    if comparable:
        conclusion = text["breadth_line"].format(
            compared=comparable, up=up, down=down, flat=breadth["flat_count"],
            avg=_format_pct(breadth["average_change_pct"]),
        )
        market_status = text["up_move" if up > down else "down_move" if up < down else "balanced"]
    else:
        conclusion, market_status = text["breadth_unavailable"], text["unavailable"]

    def fact(key: str, value: str | None) -> str:
        return f"- **{text[key]}** · {value or '—'}"

    basis = text.get(futures["price_basis"] or "")
    if futures["change_basis"] == "previous_settlement":
        basis = f"{basis} · {text['prev_settlement']}" if basis else text["prev_settlement"]
    overview = [
        f"> {conclusion}", "",
        fact("source", futures["source"]),
        fact("date", futures["trading_date"] or text["unknown_date"]),
        fact("requested", futures["requested_date"]),
        fact("fetched", futures["fetched_at"]),
        fact("basis", basis),
        fact("coverage", text["coverage_line"].format(
            exchange_count=len(coverage["covered_exchanges"]), expected=len(coverage["expected_exchanges"]),
            contract_count=coverage["same_day_contract_count"], product_count=coverage["same_day_product_count"],
            all_contracts=coverage["contract_count"], all_products=coverage["product_count"],
        )),
        "", text["product_method"],
    ]
    averages = {group["key"]: group["average_change_pct"] for group in futures["categories"]}
    commodity, financial = averages["commodity"], averages["financial"]
    if commodity is not None and financial is not None:
        overview.extend(["", text["category_comparison"].format(
            commodity=_format_pct(commodity), financial=_format_pct(financial), gap=f"{abs(financial - commodity):.2f}",
        )])
    movers = futures["leaders"]
    participation = [text["participation_line"].format(
        volume=coverage["volume_contract_count"], oi=coverage["open_interest_contract_count"],
        oi_change=coverage["open_interest_change_contract_count"], all=coverage["same_day_contract_count"],
    )]
    if futures["participation"]["total"]:
        participation.append(text["paired_line"].format(**futures["participation"]))
    participation += [
        f"**{text['volume_leaders']}**", _quote_table(movers["volume"], text),
        f"**{text['oi_leaders']}**", _quote_table(movers["open_interest_change"], text),
    ]
    risks = [text["snapshot_only"], text["market_risk"]]
    if coverage["missing_exchanges"]:
        risks.append(f"**{text['missing']}** · {', '.join(coverage['missing_exchanges'])}")
    if different_date:
        risks.append(text["different_date"])
    if mixed_dates:
        risks.append(text["mixed_dates"])
    risks.extend(futures["warnings"])
    parts = [
        ("overview", "overview", "\n".join(overview)),
        ("futures_categories", "categories", _group_table(futures["categories"], text)),
        ("futures_exchanges", "exchanges", _group_table(futures["exchanges"], text, futures["exchange_sources"])),
        ("futures_movers", "movers", "\n\n".join([
            f"**{text['gain_leaders']}**", _quote_table(movers["gainers"], text),
            f"**{text['loss_leaders']}**", _quote_table(movers["losers"], text),
        ])),
        ("futures_participation", "participation", "\n\n".join(participation)),
        ("futures_risks", "risks", "\n".join(f"- {item}" for item in risks)),
        ("futures_products", "products", _quote_table(futures["products"], text, all_products=True)),
    ]
    return [{"key": key, "title": text[title], "markdown": markdown} for key, title, markdown in parts], conclusion, market_status
