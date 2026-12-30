"""Fail-closed diagnostics for synthetic or externally supplied quote evidence.
No network orders, wallet, fills, ledger, or entry authorization.
"""
from decimal import Decimal, InvalidOperation

def integer(x): return type(x) is int and x>0
def assess(position, quote, now, max_age=120, stop_bps=1500):
    # All monetary amounts in same raw SOL/USDC denomination, fees included once.
    # A provider quote is an estimate, never execution proof.
    result=dict(entry_authorized=False,execution_verified=False,net_quote_raw=None,
                realized_raw=None,stop_state="UNKNOWN",reasons=[])
    if not isinstance(position,dict) or not isinstance(quote,dict):
        result["reasons"].append("missing_evidence");return result
    if not all(integer(position.get(k)) for k in ("quantity_raw","cost_raw")):
        result["reasons"].append("invalid_position");return result
    mark=quote.get("indicative_out_raw")
    if type(mark) is int and mark>=0 and mark*10000<=position["cost_raw"]*(10000-stop_bps):
        result["stop_state"]="STOP_INDICATIVE_PENDING"
    try:
        age=Decimal(str(now))-Decimal(str(quote.get("observed_at")))
        fresh=age.is_finite() and 0<=age<=max_age
    except (InvalidOperation,TypeError,ValueError):fresh=False
    checks={
        "stale_or_future":fresh,
        "stream_gap":quote.get("continuous_observation") is True,
        "identity":bool(position.get("mint")) and bool(position.get("quote_mint")) and quote.get("mint")==position.get("mint") and quote.get("quote_mint")==position.get("quote_mint"),
        "exact_size":integer(quote.get("input_raw")) and quote.get("input_raw")==position["quantity_raw"],
        "route_missing":quote.get("route_available") is True,
        "liquidity_unknown":quote.get("liquidity_verified") is True,
        "out_unknown":integer(quote.get("minimum_out_raw")),
        "cost_unknown":type(quote.get("cost_raw")) is int and quote["cost_raw"]>=0,
        "provider_unverified":quote.get("provider_evidence_verified") is True,
    }
    result["reasons"]=[k for k,v in checks.items() if not v]
    if result["reasons"]:return result
    net=max(0,quote["minimum_out_raw"]-quote["cost_raw"])
    result["net_quote_raw"]=net
    result["stop_state"]="STOP_QUOTE_PENDING" if net*10000<=position["cost_raw"]*(10000-stop_bps) else ("STOP_INDICATIVE_PENDING" if result["stop_state"]=="STOP_INDICATIVE_PENDING" else "NO_STOP_QUOTE_ONLY")
    return result

def security_status(rpc_result, status):
    # Largest accounts are not unique holders; unknown must not become safe.
    return {"status":"UNKNOWN", "rpc_status":status,
            "account_sample_available":status==200 and isinstance(rpc_result,dict) and bool(rpc_result.get("value")),
            "holders_verified":False,"authorities_verified":False,"entry_authorized":False}
