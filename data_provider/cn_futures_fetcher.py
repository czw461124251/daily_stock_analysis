"""Mainland futures market recaps and exact-contract quote and history data."""

from __future__ import annotations

import csv
import json
import logging
import math
import re
import time
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import date, datetime, time as clock_time, timedelta
from io import StringIO
from threading import Lock
from zoneinfo import ZoneInfo

import requests

from src.core.trading_calendar import get_trading_dates

logger = logging.getLogger(__name__)

EXCHANGES = {
    "SHFE": "上海期货交易所",
    "INE": "上海国际能源交易中心",
    "DCE": "大连商品交易所",
    "CZCE": "郑州商品交易所",
    "CFFEX": "中国金融期货交易所",
    "GFEX": "广州期货交易所",
}
_EASTMONEY_MARKETS = {"SHFE": 113, "INE": 142, "DCE": 114, "CZCE": 115, "CFFEX": 220, "GFEX": 225}
_EASTMONEY_SOURCE = "东方财富盘后行情快照"
_SHANGHAI = ZoneInfo("Asia/Shanghai")
_CFFEX_CLOSE = clock_time(15, 15)
_REQUEST_TIMEOUT = (2.0, 3.0)
_HEADERS = {"User-Agent": "Mozilla/5.0"}
_CONTRACT = re.compile(r"([A-Z]{1,4})([0-9]{3,4})\Z")
_INE_PRODUCTS = frozenset({"BC", "EC", "LU", "NR", "SC"})
_EXCHANGE_PRODUCTS = {
    "SHFE": "AD AG AL AO AU BR BU CU FU HC NI OP PB RB RU SN SP SS WR ZN".split(),
    "INE": _INE_PRODUCTS,
    "DCE": "A B BB BZ C CS EB EG FB I J JD JM L LG LH M P PG PP RR V Y".split(),
    "CZCE": "AP CF CJ CY FG JR LR MA OI PF PK PL PM PR PX RI RM RS SA SF SH SM SO SR TA UR WH ZC".split(),
    "CFFEX": "IC IF IH IM T TF TL TS".split(),
    "GFEX": "LC LI PD PS PT SI".split(),
}
_EXCHANGE_BY_PRODUCT = {product: exchange for exchange, products in _EXCHANGE_PRODUCTS.items() for product in products}
_EXCHANGE_ALIASES = {"CZC": "CZCE", "ZCE": "CZCE"}
_EASTMONEY_CONTRACT_HEADERS = {**_HEADERS, "Referer": "https://qhweb.eastmoney.com/"}
_SINA_HISTORY_SOURCE = "新浪财经期货日线"
_CACHE_TTL = 300
_cache: dict[tuple[date, bool], tuple[float, dict]] = {}
_cache_lock = Lock()

# These two exchanges' reports contain codes but no product names. Unknown symbols
# stay visible by code so a new listing never depends on this display-name map.
_PRODUCT_NAMES = {
    "BR": "丁二烯橡胶",
    "AP": "苹果", "CF": "棉花", "CJ": "红枣", "CY": "棉纱", "FG": "玻璃",
    "JR": "粳稻", "LR": "晚籼稻", "MA": "甲醇", "OI": "菜籽油", "PF": "短纤",
    "PK": "花生", "PL": "丙烯", "PM": "普麦", "PR": "瓶片", "PX": "对二甲苯",
    "RI": "早籼稻", "RM": "菜籽粕", "RS": "油菜籽", "SA": "纯碱", "SF": "硅铁",
    "SH": "烧碱", "SM": "锰硅", "SR": "白糖", "TA": "PTA", "UR": "尿素",
    "WH": "强麦", "ZC": "动力煤",
    "IF": "沪深300股指", "IH": "上证50股指", "IC": "中证500股指", "IM": "中证1000股指",
    "TS": "2年期国债", "TF": "5年期国债", "T": "10年期国债", "TL": "30年期国债",
}


def _czce_delivery_year(code: str) -> int:
    """Choose the closest delivery year for a native Zhengzhou YMM symbol."""
    year = datetime.now(_SHANGHAI).year
    same_decade = year // 10 * 10 + int(code[-3])
    return min((same_decade - 10, same_decade, same_decade + 10), key=lambda candidate: abs(candidate - year))


def parse_cn_futures_contract(code: str) -> tuple[str, str] | None:
    """Resolve a dated futures contract with optional exchange prefix or suffix."""
    text = (code or "").strip().upper()
    parts = re.split(r"[.:]", text)
    if len(parts) == 1:
        contract, exchange = text, None
    elif len(parts) == 2:
        left, right = parts
        left_exchange = _EXCHANGE_ALIASES.get(left, left)
        right_exchange = _EXCHANGE_ALIASES.get(right, right)
        if left_exchange in EXCHANGES:
            contract, exchange = right, left_exchange
        elif right_exchange in EXCHANGES:
            contract, exchange = left, right_exchange
        else:
            return None
    else:
        return None

    match = _CONTRACT.fullmatch(contract)
    if not match or not 1 <= int(match[2][-2:]) <= 12:
        return None
    product, delivery = match.groups()
    known_exchange = _EXCHANGE_BY_PRODUCT.get(product)
    if exchange is not None and known_exchange is not None and exchange != known_exchange:
        return None
    exchange = exchange or known_exchange
    if exchange is None:
        return None
    if exchange == "CZCE":
        if len(delivery) == 4:
            contract = product + delivery[1:]
            if _czce_delivery_year(contract) % 100 != int(delivery[:2]):
                return None
    elif len(delivery) != 4:
        return None
    return contract, exchange


def _number(value, *, positive: bool = False, signed: bool = False):
    try:
        result = float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return None
    if not math.isfinite(result) or (positive and result <= 0) or (not signed and result < 0):
        return None
    return result


def _row(
    exchange, day, code, *, name=None, price=None, pre_settlement=None, settlement=None,
    volume=None, open_interest=None, open_interest_change=None, turnover=None,
    turnover_scale=10_000, source=None, as_of=None,
):
    code = str(code).strip().upper()
    match = _CONTRACT.fullmatch(code)
    if match is None or not 1 <= int(match[2][-2:]) <= 12:
        return None
    product, delivery_month = match.groups()
    price = _number(price, positive=True)
    pre_settlement = _number(pre_settlement, positive=True)
    amount = _number(turnover)
    return {
        "code": code,
        "name": str(name).strip() if name else _PRODUCT_NAMES.get(product, product) + delivery_month,
        "exchange": exchange,
        "category": "financial" if exchange == "CFFEX" else "commodity",
        "product": product,
        "trading_date": day.isoformat() if day is not None else None,
        "price": price,
        "prev_settlement": pre_settlement,
        "settlement": _number(settlement, positive=True),
        "change_pct": round((price - pre_settlement) / pre_settlement * 100, 4)
        if price is not None and pre_settlement is not None else None,
        "volume": _number(volume),
        "turnover": round(amount * turnover_scale, 2) if amount is not None else None,
        "open_interest": _number(open_interest),
        "open_interest_change": _number(open_interest_change, signed=True),
        "source": source or EXCHANGES[exchange],
        "price_basis": "post_close_snapshot" if source == _EASTMONEY_SOURCE else "close",
        "as_of": as_of,
        "is_main": False,
    }


def _read_report(url, *, data=None, json_body=None):
    if data is not None or json_body is not None:
        response = requests.post(url, data=data, json=json_body, headers=_HEADERS, timeout=_REQUEST_TIMEOUT)
    else:
        response = requests.get(url, headers=_HEADERS, timeout=_REQUEST_TIMEOUT)
    response.raise_for_status()
    return response


def _shanghai_reports(exchange: str, day: date) -> list:
    day_key = day.strftime("%Y%m%d")
    host = "www.shfe.com.cn" if exchange == "SHFE" else "www.ine.cn"
    document = _read_report(f"https://{host}/data/tradedata/future/dailydata/kx{day_key}.dat").json()
    if str(document.get("report_date")) != day_key:
        return []
    rows = []
    for raw in document["o_curinstrument"]:
        month = str(raw.get("DELIVERYMONTH") or "").strip()
        product = str(raw.get("PRODUCTGROUPID") or raw.get("PRODUCTID") or "").split("_")[0].strip().upper()
        # SHFE's site publishes a combined SHFE/INE report. The ordinary futures
        # class excludes trade-at-settlement records such as sc_tas.
        if str(raw.get("PRODUCTCLASS", "1")) != "1" or (exchange == "SHFE" and product in _INE_PRODUCTS):
            continue
        label = str(raw.get("PRODUCTNAME") or "").strip()
        rows.append(_row(
            exchange, day, product + month, name=label + month if label else None,
            price=raw.get("CLOSEPRICE"), pre_settlement=raw.get("PRESETTLEMENTPRICE"),
            settlement=raw.get("SETTLEMENTPRICE"), volume=raw.get("VOLUME"),
            open_interest=raw.get("OPENINTEREST"), open_interest_change=raw.get("OPENINTERESTCHG"),
            turnover=raw.get("TURNOVER"),
        ))
    return rows


def _czce_report(day: date) -> list:
    day_key = day.strftime("%Y%m%d")
    document = _read_report(
        f"https://www.czce.com.cn/cn/DFSStaticFiles/Future/{day.year}/{day_key}/FutureDataDaily.txt"
    ).content
    try:
        lines = document.decode("utf-8-sig").splitlines()
    except UnicodeDecodeError:
        lines = document.decode("gb18030").splitlines()
    if len(lines) < 3 or day.isoformat() not in lines[0]:
        return []
    rows = []
    for source in csv.DictReader(lines[1:], delimiter="|"):
        raw = {str(key).strip(): value for key, value in source.items()}
        code = raw.get("合约代码") or raw.get("品种月份") or raw.get("品种代码")
        rows.append(_row(
            "CZCE", day, code, price=raw.get("今收盘"), pre_settlement=raw.get("昨结算"),
            settlement=raw.get("今结算"), volume=raw.get("成交量(手)"),
            open_interest=raw.get("持仓量") or raw.get("空盘量"),
            open_interest_change=raw.get("增减量"), turnover=raw.get("成交额(万元)"),
        ))
    return rows


def _cffex_report(day: date) -> list:
    response = _read_report(f"http://www.cffex.com.cn/sj/hqsj/rtj/{day:%Y%m}/{day:%d}/{day:%Y%m%d}_1.csv")
    rows = []
    for raw in csv.DictReader(StringIO(response.content.decode("gb18030"))):
        rows.append(_row(
            "CFFEX", day, raw.get("合约代码"), price=raw.get("今收盘"), pre_settlement=raw.get("前结算"),
            settlement=raw.get("今结算"), volume=raw.get("成交量"), open_interest=raw.get("持仓量"),
            open_interest_change=raw.get("持仓变化"), turnover=raw.get("成交金额"),
        ))
    return rows


def _dalian_guangzhou_report(exchange: str, day: date) -> list:
    day_key = day.strftime("%Y%m%d")
    if exchange == "DCE":
        document = _read_report(
            "http://www.dce.com.cn/dcereport/publicweb/dailystat/dayQuotes",
            json_body={"contractId": "", "lang": "zh", "optionSeries": "", "statisticsType": "0",
                       "tradeDate": day_key, "tradeType": "1", "varietyId": "all"},
        ).json()
    else:
        document = _read_report(
            "http://www.gfex.com.cn/u/interfacesWebTiDayQuotes/loadList",
            data={"trade_date": day_key, "trade_type": "0"},
        ).json()
        if day_key not in (document.get("param") or {}).get("trade_date", []):
            return []
    rows = []
    for raw in document["data"]:
        product = str(raw.get("varietyOrder") or "").strip()
        month = str(raw.get("delivMonth") or "").strip()
        code = str(raw.get("contractId") or (product + month)).strip()
        contract = _CONTRACT.fullmatch(code.upper())
        label = str(raw.get("variety") or "").strip()
        rows.append(_row(
            exchange, day, code, name=label + contract[2] if label and contract else None,
            price=raw.get("close"), pre_settlement=raw.get("lastClear"), settlement=raw.get("clearPrice"),
            volume=raw.get("volumn"), open_interest=raw.get("openInterest"),
            open_interest_change=raw.get("diffI"), turnover=raw.get("turnover"),
        ))
    return rows


def _exchange_report(exchange: str, day: date) -> list:
    if exchange in ("SHFE", "INE"):
        return _shanghai_reports(exchange, day)
    if exchange == "CZCE":
        return _czce_report(day)
    if exchange == "CFFEX":
        return _cffex_report(day)
    return _dalian_guangzhou_report(exchange, day)


def _eastmoney_row(exchange, day, raw):
    timestamp = _number(raw.get("utime"), positive=True)
    if timestamp is None:
        return None
    try:
        quote_time = datetime.fromtimestamp(timestamp, tz=_SHANGHAI)
    except (OverflowError, OSError, ValueError):
        return None
    # Night-session calendar dates are not trading dates. Accept only publication
    # in the daytime closing window for the exact requested trading date.
    close_time = _CFFEX_CLOSE if exchange == "CFFEX" else clock_time(15)
    if quote_time.date() != day or not close_time <= quote_time.time() < clock_time(20):
        return None
    return _row(
        exchange, day, raw.get("dm"), name=raw.get("name"), price=raw.get("p"),
        pre_settlement=raw.get("zjsj"), volume=raw.get("vol"),
        open_interest=raw.get("ccl"), open_interest_change=raw.get("rz"),
        turnover=raw.get("cje"), turnover_scale=1, source=_EASTMONEY_SOURCE, as_of=quote_time.isoformat(),
    )


def _eastmoney_report(exchange: str, day: date) -> list:
    page_size = 500
    rows = []
    raw_rows = []
    expected = None
    for page in range(4):
        payload = requests.get(
            f"https://futsseapi.eastmoney.com/list/{_EASTMONEY_MARKETS[exchange]}",
            params={"orderBy": "dm", "sort": "asc", "pageIndex": page,
                    "pageSize": page_size, "_": int(time.time() * 1_000)},
            headers={**_HEADERS, "Referer": "https://qhweb.eastmoney.com/"}, timeout=_REQUEST_TIMEOUT,
        )
        payload.raise_for_status()
        data = payload.json()
        items = data["list"]
        total = int(data["total"])
        if expected is not None and expected != total:
            raise ValueError("Futures snapshot total changed during pagination")
        expected = total
        if not items:
            break
        raw_rows.extend(items)
        if len(raw_rows) >= total:
            break
    if len(raw_rows) != expected:
        raise ValueError("Futures snapshot reports an incomplete exchange list")
    for raw in raw_rows:
        code = str(raw.get("dm") or "").strip().upper()
        match = _CONTRACT.fullmatch(code)
        if not match or not 1 <= int(match[2][-2:]) <= 12:
            continue
        row = _eastmoney_row(exchange, day, raw)
        if row is None:
            # An exchange list may mix the next night session with the current
            # daytime close. A fragment cannot select representative contracts.
            return []
        rows.append(row)
    return rows


def _load_exchange(exchange: str, day: date) -> tuple[list, str | None]:
    for source, fetch in ((EXCHANGES[exchange], _exchange_report), (_EASTMONEY_SOURCE, _eastmoney_report)):
        try:
            rows = {row["code"]: row for row in fetch(exchange, day) if row is not None}
            if any(row["price"] is not None for row in rows.values()):
                return list(rows.values()), source
        except (requests.RequestException, TypeError, ValueError, KeyError, AttributeError) as exc:
            logger.info("Futures %s %s source unavailable (%s)", exchange, day, type(exc).__name__)
    return [], None


def _working_days(newest: date) -> list[date]:
    first = newest - timedelta(days=14)
    sessions = get_trading_dates("cn", first, newest)
    if sessions is not None and len(sessions):
        return [session.date() for session in reversed(sessions[-4:])]
    # When calendar coverage ends, only positive provider evidence identifies a
    # trading date. A weekday by itself never makes a snapshot authoritative.
    return [newest - timedelta(days=offset) for offset in range(7)
            if (newest - timedelta(days=offset)).weekday() < 5][:4]


def _snapshot(day: date, candidates: list[date]) -> dict:
    codes = tuple(EXCHANGES)
    fetched = [([], None) for _ in codes]
    effective = None
    with ThreadPoolExecutor(max_workers=len(codes)) as executor:
        for candidate in candidates:
            fetched = list(executor.map(_load_exchange, codes, [candidate] * len(codes)))
            if any(rows for rows, _ in fetched):
                effective = candidate
                break
    # Remove any future INE listings also published in the combined SHFE file.
    shfe_idx, ine_idx = codes.index("SHFE"), codes.index("INE")
    ine_products = {row["product"] for row in fetched[ine_idx][0]}
    shfe_rows, shfe_source = fetched[shfe_idx]
    fetched[shfe_idx] = ([row for row in shfe_rows if row["product"] not in ine_products], shfe_source)
    coverage = {
        exchange: {"status": "ok" if rows else "unavailable", "source": source if rows else None, "count": len(rows)}
        for exchange, (rows, source) in zip(codes, fetched)
    }
    rows = {(row["exchange"], row["code"]): row for group, _ in fetched for row in group}
    selected = {}
    for row in rows.values():
        if row["price"] is None or not (row["open_interest"] or row["volume"]):
            continue
        key = row["exchange"], row["product"]
        rank = row["open_interest"] or 0, row["volume"] or 0
        if key not in selected or rank > selected[key][0]:
            selected[key] = (rank, row)
    for _, row in selected.values():
        row["is_main"] = True
    all_rows = sorted(rows.values(), key=lambda row: (row["exchange"], row["code"]))
    warnings = []
    if effective is None:
        warnings.append("未取得可核对交易日的国内期货行情。")
    elif effective != candidates[0]:
        warnings.append(f"{candidates[0]:%Y-%m-%d} 日行情暂未可用，展示 {effective:%Y-%m-%d} 已取得的数据。")
    missing = [exchange for exchange, item in coverage.items() if item["status"] == "unavailable"]
    if effective and missing:
        warnings.append("以下交易所缺少同日数据：" + "、".join(EXCHANGES[exchange] for exchange in missing) + "。")
    fallback = [exchange for exchange, item in coverage.items() if item["source"] == _EASTMONEY_SOURCE]
    if fallback:
        warnings.append("以下交易所采用东方财富同日盘后快照：" + "、".join(EXCHANGES[exchange] for exchange in fallback) + "。")
    source = "交易所日行情／东方财富盘后快照" if fallback and len(fallback) < len(codes) - len(missing) else (
        _EASTMONEY_SOURCE if fallback else "交易所日行情" if effective else None
    )
    return {
        "status": "unavailable" if effective is None else "partial" if missing else "ok",
        "rows": all_rows,
        "main_rows": [row for row in all_rows if row["is_main"]],
        "source": source,
        "fetched_at": datetime.now(_SHANGHAI).isoformat(timespec="seconds"),
        "trading_date": effective.isoformat() if effective else None,
        "requested_date": day.isoformat(),
        "coverage": coverage,
        "warnings": warnings,
        "price_basis": "close_or_post_close_snapshot" if fallback else "close",
        "change_basis": "previous_settlement",
    }


def get_cn_futures_snapshot(trading_date: str | None = None, *, refresh: bool = False) -> dict:
    """Get the exact requested session or the latest available completed session."""
    now = datetime.now(_SHANGHAI)
    newest = now.date() - timedelta(days=now.time() < _CFFEX_CLOSE)
    explicit = trading_date is not None
    day = date.fromisoformat(trading_date) if explicit else newest
    cache_key = day, explicit
    stamp = time.monotonic()
    with _cache_lock:
        cached = _cache.get(cache_key)
        if not refresh and cached is not None and stamp - cached[0] < _CACHE_TTL:
            return deepcopy(cached[1])
    candidates = ([day] if explicit else _working_days(day)) if day <= newest else []
    snapshot = _snapshot(candidates[0] if candidates else day, candidates)
    with _cache_lock:
        if len(_cache) >= 16:
            _cache.pop(next(iter(_cache)))
        _cache[cache_key] = time.monotonic(), snapshot
    return deepcopy(snapshot)


def _contract_quote(code: str, exchange: str) -> dict | None:
    market = _EASTMONEY_MARKETS[exchange]
    response = requests.get(
        f"https://futsseapi.eastmoney.com/static/{market}_{code}",
        headers=_EASTMONEY_CONTRACT_HEADERS, timeout=_REQUEST_TIMEOUT,
    )
    response.raise_for_status()
    payload = response.json().get("qt")
    if not payload or str(payload.get("dm") or "").upper() != code:
        return None
    if str(payload.get("sc")) != str(market):
        return None
    price = _number(payload.get("p"), positive=True)
    if price is None:
        return None
    published_at = _number(payload.get("utime"), positive=True)
    quote_time = datetime.fromtimestamp(published_at, tz=_SHANGHAI) if published_at else None
    day = None
    is_post_close = False
    if quote_time and clock_time(9) <= quote_time.time() < clock_time(20):
        day = quote_time.date()
        is_post_close = quote_time.time() >= _contract_close_time(code, exchange)
    row = _row(
        exchange, day, code,
        name=_contract_name(code, payload.get("name")), price=price,
        pre_settlement=payload.get("zjsj"), settlement=payload.get("jjsj") if is_post_close else None,
        volume=payload.get("vol"), open_interest=payload.get("ccl"), open_interest_change=payload.get("rz"),
        turnover=payload.get("cje"), turnover_scale=1,
        source=_EASTMONEY_SOURCE if is_post_close else "东方财富期货行情",
        as_of=quote_time.isoformat() if quote_time else None,
    )
    row.update(
        quote_time=row["as_of"],
        price_basis="post_close_snapshot" if is_post_close else "latest_available",
        open=_number(payload.get("o"), positive=True),
        high=_number(payload.get("h"), positive=True),
        low=_number(payload.get("l"), positive=True),
        prev_close=_number(payload.get("qrspj"), positive=True),
    )
    return row


def _contract_name(code: str, provider_name=None) -> str:
    product, delivery = _CONTRACT.fullmatch(code).groups()
    return _PRODUCT_NAMES[product] + delivery if product in _PRODUCT_NAMES else str(provider_name or code).strip()


def _contract_close_time(code: str, exchange: str) -> clock_time:
    # In the financial futures venue, government bond futures trade longer than stock index futures.
    return _CFFEX_CLOSE if exchange == "CFFEX" and code.startswith("T") else clock_time(15)


def get_cn_futures_contract_quote(code: str) -> dict | None:
    """Fetch the latest provider quote for this exact delivery month."""
    identity = parse_cn_futures_contract(code)
    if identity is None:
        return None
    contract, exchange = identity
    try:
        quote = _contract_quote(contract, exchange)
        if quote is not None:
            return quote
    except (requests.RequestException, TypeError, ValueError, OSError, OverflowError, AttributeError) as exc:
        logger.info("Futures contract %s quote unavailable (%s)", contract, type(exc).__name__)

    # Fallback remains an exact-contract closing price, never an adjacent month.
    now = datetime.now(_SHANGHAI)
    latest_day = now.date() - timedelta(days=now.time() < _CFFEX_CLOSE)
    candidates = _working_days(latest_day)
    if candidates:
        try:
            for row in _exchange_report(exchange, candidates[0]):
                if row and row["code"] == contract and row["price"] is not None:
                    return {**row, "quote_time": None, "open": None, "high": None, "low": None}
        except (requests.RequestException, TypeError, ValueError, KeyError, AttributeError) as exc:
            logger.info("Futures contract %s closing price unavailable (%s)", contract, type(exc).__name__)
    return None


def _history_bar(day, opening, high, low, close, volume, open_interest, *, turnover=None, settlement=None):
    opening, high, low, close = (_number(value, positive=True) for value in (opening, high, low, close))
    if None in (opening, high, low, close) or not low <= min(opening, close) <= max(opening, close) <= high:
        return None
    try:
        bar_date = date.fromisoformat(day).isoformat()
    except (TypeError, ValueError):
        return None
    return {
        "date": bar_date, "open": opening, "high": high, "low": low, "close": close,
        "volume": _number(volume), "open_interest": _number(open_interest),
        "turnover": _number(turnover), "settlement": _number(settlement, positive=True),
    }


def _eastmoney_contract_history(code: str, exchange: str, days: int, completed_day: date) -> tuple[list, str]:
    market = _EASTMONEY_MARKETS[exchange]
    symbol = code if exchange in {"CFFEX", "CZCE"} else code.lower()
    response = requests.get(
        "https://push2his.eastmoney.com/api/qt/stock/kline/get",
        params={"secid": f"{market}.{symbol}", "klt": "101", "fqt": "0", "lmt": days + 1,
                "end": completed_day.strftime("%Y%m%d"), "iscca": "1", "fields1": "f1,f2,f3,f4,f5,f6,f7,f8",
                "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61,f62,f63,f64",
                "ut": "7eea3edcaed734bea9cbfc24409ed989", "forcect": "1"},
        headers=_EASTMONEY_CONTRACT_HEADERS, timeout=_REQUEST_TIMEOUT,
    )
    response.raise_for_status()
    data = response.json().get("data") or {}
    if str(data.get("code") or "").upper() != code or str(data.get("market")) != str(market):
        return [], ""
    rows = []
    for raw in data.get("klines") or []:
        fields = raw.split(",")
        if len(fields) >= 13:
            rows.append(_history_bar(fields[0], fields[1], fields[3], fields[4], fields[2], fields[5], fields[12],
                                     turnover=fields[6]))
    return rows, _contract_name(code, data.get("name"))


def _sina_contract_history(code: str, exchange: str, completed_day: date) -> list:
    symbol = code
    if exchange == "CZCE":
        symbol = code[:-3] + f"{_czce_delivery_year(code) % 100:02d}" + code[-2:]
    response = requests.get(
        "https://stock2.finance.sina.com.cn/futures/api/jsonp.php/var%20futures_history=/InnerFuturesNewService.getDailyKLine",
        params={"symbol": symbol, "type": completed_day.strftime("%Y_%m_%d")},
        headers={**_HEADERS, "Referer": "https://finance.sina.com.cn/"}, timeout=_REQUEST_TIMEOUT,
    )
    response.raise_for_status()
    match = re.search(r"\bvar\s+futures_history\s*=\((.*)\);", response.text, re.DOTALL)
    if match is None:
        return []
    return [
        _history_bar(raw.get("d"), raw.get("o"), raw.get("h"), raw.get("l"), raw.get("c"), raw.get("v"), raw.get("p"),
                     settlement=raw.get("s"))
        for raw in json.loads(match[1]) or []
    ]


def get_cn_futures_contract_history(code: str, days: int = 60) -> dict | None:
    """Fetch completed daily bars for one delivery month, without continuous roll adjustment."""
    identity = parse_cn_futures_contract(code)
    if identity is None:
        return None
    contract, exchange = identity
    days = max(1, min(days, 260))
    now = datetime.now(_SHANGHAI)
    close_time = _contract_close_time(contract, exchange)
    completed_day = now.date() - timedelta(days=now.time() < close_time)
    last_day = completed_day.isoformat()
    providers = (
        ("东方财富期货日线", lambda: _eastmoney_contract_history(contract, exchange, days, completed_day)),
        (_SINA_HISTORY_SOURCE, lambda: (_sina_contract_history(contract, exchange, completed_day), _contract_name(contract))),
    )
    for source, get_history in providers:
        try:
            rows, name = get_history()
            bars = {bar["date"]: bar for bar in rows if bar and bar["date"] <= last_day}
            if bars:
                return {"code": contract, "name": name, "exchange": exchange, "source": source,
                        "rows": [bars[day] for day in sorted(bars)[-days:]]}
        except (requests.RequestException, TypeError, ValueError, KeyError, AttributeError) as exc:
            logger.info("Futures contract %s daily history unavailable (%s)", contract, type(exc).__name__)
    return None
