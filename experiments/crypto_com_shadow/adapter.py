"""Public market-data contracts for Crypto.com Exchange v1. OFFLINE ONLY.
No sockets, HTTP client, credentials, execution, funding or position management.
All inputs are synthetic/replayed, regardless of caller-supplied contents.
"""
from decimal import Decimal, InvalidOperation
import hashlib
import json
import re
from urllib.parse import urlencode

REST = "https://api.crypto.com/exchange/v1/"
MARKET_WS = "wss://stream.crypto.com/exchange/v1/market"
MAX_BODY = 2 * 1024 * 1024
MAX_AGE_MS = 120_000  # Candidate comparison; not a change to the inherited freeze.
CANDIDATES = {"SOL_EUR": ("SOL", "EUR", "CCY_PAIR"),
              "BTC_USD": ("BTC", "USD", "CCY_PAIR"),
              "BTCUSD-PERP": ("BTC", "USD", "PERPETUAL_SWAP")}
METHODS = {"public/get-instruments", "public/get-tickers", "public/get-trades",
           "public/get-book", "public/get-candlestick", "public/get-valuations"}
VALUATIONS = {"index_price", "mark_price", "funding_rate", "estimated_funding_rate", "funding_hist"}

def integer(v):
    if type(v) is not int or v < 0:
        raise ValueError("invalid integer")
    return v

def order_count(v):
    if isinstance(v, str) and v.isascii() and v.isdecimal() and len(v) <= 16:
        v = int(v)
    return integer(v)

def number(v, *, signed=False, positive=False):
    if isinstance(v, bool) or not isinstance(v, (str, int, Decimal)) or len(str(v)) > 64:
        raise ValueError("invalid decimal")
    try:
        x = Decimal(v)
    except InvalidOperation as e:
        raise ValueError("invalid decimal") from e
    if not x.is_finite() or not -30 <= x.adjusted() <= 20 or (not signed and x < 0) or (positive and x <= 0):
        raise ValueError("invalid decimal")
    return x

def optional(row, key, **kwargs):
    return None if row.get(key) is None else str(number(row[key], **kwargs))

def unique(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise ValueError("duplicate JSON key")
        out[k] = v
    return out

def reject_constant(_):
    raise ValueError("nonfinite JSON")

def decode(body):
    if type(body) is not bytes or not 0 < len(body) <= MAX_BODY:
        raise ValueError("missing/oversized payload")
    obj = json.loads(body, object_pairs_hook=unique, parse_float=Decimal, parse_constant=reject_constant)
    if not isinstance(obj, dict) or type(obj.get("code")) is not int or obj["code"] != 0:
        raise ValueError("API error or malformed envelope")
    return obj

def rows(result):
    data = result["data"]
    if not isinstance(data, list) or not all(isinstance(x, dict) for x in data):
        raise ValueError("invalid data array")
    return data

def rest_result(body, method, status=200):
    if status != 200 or method not in METHODS:
        raise ValueError("non-200 or disallowed method")
    obj = decode(body)
    if obj.get("method") != method or not isinstance(obj.get("result"), dict):
        raise ValueError("method mismatch")
    return obj["result"]

def catalogue(body):
    data = rows(rest_result(body, "public/get-instruments"))
    found = {}
    for row in data:
        s = row["symbol"]
        if not isinstance(s, str) or s in found:
            raise ValueError("ambiguous instrument")
        found[s] = row
    return found

def resolve(catalog, symbol):
    """Do not assume OTC availability implies API order-book availability."""
    if symbol not in CANDIDATES or symbol not in catalog:
        raise ValueError("candidate not listed")
    row = catalog[symbol]
    if (row.get("base_ccy"), row.get("quote_ccy"), row.get("inst_type")) != CANDIDATES[symbol] or row.get("tradable") is not True:
        raise ValueError("instrument identity or status mismatch")
    return row

def request_plan(method, catalog=None, symbol=None, valuation=None):
    """Returns an inert request description, never executes it."""
    if method not in METHODS:
        raise ValueError("method not allowed")
    params = {}
    if method == "public/get-instruments":
        if symbol is not None or valuation is not None:
            raise ValueError("unexpected parameters")
    else:
        resolve(catalog or {}, symbol)
        if valuation is not None and method != "public/get-valuations":
            raise ValueError("unexpected valuation")
        params = {"instrument_name": symbol}
        if method == "public/get-book":
            params["depth"] = 10
        if method == "public/get-trades":
            params["count"] = 10
        if method == "public/get-candlestick":
            params.update(timeframe="1m", count=25)
        if method == "public/get-valuations":
            if symbol != "BTCUSD-PERP" or valuation not in VALUATIONS - {"index_price"}:
                raise ValueError("unsupported valuation")
            params.update(valuation_type=valuation, count=10)
    return {"method": "GET", "url": REST + method + ("?" + urlencode(params) if params else ""),
            "live_authorized": False, "origin": "FIXTURE_ONLY"}

def ws_plan(catalog, symbol, request_id, now_ms):
    resolve(catalog, symbol)
    return {"endpoint": MARKET_WS, "live_authorized": False,
            "message": {"id": integer(request_id), "nonce": integer(now_ms), "method": "subscribe",
                        "params": {"channels": ["ticker."+symbol, "trade."+symbol, "candlestick.1m."+symbol]}}}

def normalize(result, kind, symbol, catalog, received_ms):
    meta = resolve(catalog, symbol)
    integer(received_ms)
    if result.get("instrument_name", symbol) != symbol:
        raise ValueError("wrong instrument")
    out = []
    for row in rows(result):
        if row.get("i", symbol) != symbol or (kind in ("ticker","trade") and row.get("i") != symbol):
            raise ValueError("wrong instrument")
        record = {"symbol": symbol, "base": meta["base_ccy"], "quote": meta["quote_ccy"],
                  "instrument_type": meta["inst_type"], "kind": kind, "origin": "FIXTURE_ONLY"}
        if kind == "book":
            # REST snapshot has no documented trade timestamp; cannot validate a quote's age.
            for side in ("bids", "asks"):
                levels = row[side]
                if not isinstance(levels, list) or not 1 <= len(levels) <= 10:
                    raise ValueError("invalid book levels")
                record[side] = [[str(number(p, positive=True)), str(number(q, positive=True)), order_count(n)]
                                for p, q, n in levels]
            bids = [Decimal(r[0]) for r in record["bids"]]
            asks = [Decimal(r[0]) for r in record["asks"]]
            if bids != sorted(set(bids), reverse=True) or asks != sorted(set(asks)) or bids[0] >= asks[0]:
                raise ValueError("invalid/crossed book")
            record.update(event_ms=None, age_ms=None, fresh=False)
        else:
            t = integer(row["t"])
            if not 0 < t <= received_ms:
                raise ValueError("future or absent timestamp")
            record.update(event_ms=t, age_ms=received_ms-t, fresh=received_ms-t<=MAX_AGE_MS)
            if kind == "trade":
                if not isinstance(row["d"], str) or not re.fullmatch(r"[0-9]{1,64}", row["d"]) or row["s"].upper() not in ("BUY", "SELL"):
                    raise ValueError("invalid trade identity")
                record.update(trade_id=row["d"], side=row["s"].upper(),
                              price=str(number(row["p"],positive=True)), quantity=str(number(row["q"],positive=True)))
            elif kind == "ticker":
                record.update(last=optional(row,"a",positive=True), bid=optional(row,"b",positive=True),
                              ask=optional(row,"k",positive=True), volume_24h=optional(row,"v"),
                              volume_value_24h=optional(row,"vv"), volume_value_currency="USD_AS_DOCUMENTED",
                              open_interest=optional(row,"oi"))
                if record["bid"] and record["ask"] and Decimal(record["bid"]) > Decimal(record["ask"]):
                    raise ValueError("crossed ticker")
            elif kind == "candle":
                o,h,l,c = [number(row[k],positive=True) for k in ("o","h","l","c")]
                if not l <= min(o,c) <= max(o,c) <= h:
                    raise ValueError("invalid OHLC")
                record.update(open=str(o), high=str(h), low=str(l), close=str(c), volume=str(number(row["v"])), interval=result["interval"])
            elif kind.startswith("valuation:"):
                record["value"] = str(number(row["v"], signed=kind != "valuation:mark_price", positive=kind == "valuation:mark_price"))
            else:
                raise ValueError("unknown kind")
        out.append(record)
    return out

def parse_rest(body, method, symbol, catalog, received_ms, *, status=200, valuation=None):
    if method == "public/get-instruments":
        raise ValueError("use catalogue")
    request_plan(method,catalog,symbol,valuation)
    result = rest_result(body, method, status)
    kind = {"public/get-trades":"trade","public/get-tickers":"ticker","public/get-book":"book",
            "public/get-candlestick":"candle","public/get-valuations":"valuation:"+str(valuation)}[method]
    if kind in ("book","candle") or kind.startswith("valuation:"):
        if result.get("instrument_name") != symbol:
            raise ValueError("missing exact instrument")
    if kind == "candle" and result.get("interval") not in ("1m","M1"):
        raise ValueError("unexpected interval")
    return normalize(result,kind,symbol,catalog,received_ms)

def parse_ws(body, catalog, symbol, received_ms):
    obj = decode(body)
    if obj.get("method") == "public/heartbeat":
        return {"heartbeat_reply":{"id":integer(obj["id"]),"method":"public/respond-heartbeat"},
                "records":[]}
    if obj.get("method") != "subscribe":
        raise ValueError("unexpected WS method")
    result = obj.get("result",{})
    channel = result.get("channel")
    expected = {"ticker":"ticker."+symbol,"trade":"trade."+symbol,"candlestick":"candlestick.1m."+symbol}
    if channel not in expected or result.get("subscription") != expected[channel] or result.get("instrument_name") != symbol:
        raise ValueError("unapproved WS subscription")
    if channel == "candlestick" and result.get("interval") not in ("1m","M1"):
        raise ValueError("unexpected interval")
    return {"heartbeat_reply":None,"records":normalize(result, "candle" if channel=="candlestick" else channel,
                                                       symbol,catalog,received_ms)}

def candidate_eur(body, catalog, target_ms, started_ms, received_ms, status=200):
    """At most one supplied fixture receipt; independent comparison only, not a fallback."""
    receipt = {"source":"crypto.com_exchange_fixture", "symbol":"SOL_EUR", "status":"CENSORED",
               "target_ms":target_ms,"started_ms":started_ms,"received_ms":received_ms,
               "body_sha256":hashlib.sha256(body).hexdigest() if isinstance(body,bytes) else None,
               "price_eur_per_sol":None, "realized_eur":None,"net_eur":None,
               "execution_verified":False,"real_routes":0,"live_authorized":False}
    try:
        if not 0 < integer(target_ms) <= integer(started_ms) <= integer(received_ms) <= target_ms+MAX_AGE_MS:
            raise ValueError("receipt window")
        records = parse_rest(body,"public/get-trades","SOL_EUR",catalog,received_ms,status=status)
        if not 1 <= len(records) <= 10:
            raise ValueError("unexpected trade count")
        by_id = {}
        for r in records:
            identity = (r["event_ms"], Decimal(r["price"]), Decimal(r["quantity"]), r["side"])
            if r["trade_id"] in by_id and by_id[r["trade_id"]] != identity:
                raise ValueError("conflicting duplicate trade")
            by_id[r["trade_id"]] = identity
        eligible = [(t,p) for t,p,q,s in by_id.values() if 0 <= target_ms-t <= MAX_AGE_MS]
        if not eligible:
            raise ValueError("no eligible trade")
        latest = max(t for t,p in eligible)
        prices = {p for t,p in eligible if t == latest}
        if len(prices)!=1:
            raise ValueError("ambiguous latest trade")
        receipt.update(status="FIXTURE_EUR_CANDIDATE",price_eur_per_sol=str(prices.pop()),
                       trade_ms=latest,age_ms=target_ms-latest)
    except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError) as exc:
        receipt["reason"] = str(exc)[:160]
    return receipt
