"""Conservative partial bridge: explicit-unit creation receipts, no inferred SOL."""
from decimal import Decimal, localcontext
import base64, hashlib, struct
from pathlib import Path
import csv, json
from joint_638 import freeze, HERE

def reserve_price(quote_raw,quote_mint,quote_decimals,token_raw,token_decimals):
    if not isinstance(quote_mint,str) or not quote_mint or quote_mint=="unknown":raise ValueError("quote identity unknown")
    if any(type(x) is not int or not 0<x<2**64 for x in (quote_raw,token_raw)):raise ValueError("invalid raw units")
    if any(type(x) is not int or not 0<=x<=18 for x in (quote_decimals,token_decimals)):raise ValueError("unknown decimals")
    with localcontext() as c:
        c.prec=70
        return (Decimal(quote_raw)/Decimal(10)**quote_decimals)/(Decimal(token_raw)/Decimal(10)**token_decimals)

def creation_receipt(event, decimals, token_decimals):
    # Current analyzer supplies explicit mint and raw reserve fields only on exact schema.
    if event.get("kind")!="create" or event.get("schema_tail")!="exact_current_layout" or event.get("quote_asset_status") not in ("native_sol_consistent","other_quote_mint"):
        raise ValueError("ambiguous create event")
    if event.get("source")!="solana_finalized_logs" or not event.get("signature") or not event.get("mint"):raise ValueError("missing source provenance")
    q=event["quote_mint"];price=reserve_price(event["virtual_quote_reserves"],q,decimals[q],event["virtual_token_reserves"],token_decimals)
    return {"mint":event["mint"],"quote_mint":q,"price":str(price),"signature":event["signature"],"source":event["source"],"indicative":True,"entry_authorized":False}

def historical_curve_fixture(encoded,quote_mint,quote_decimals,token_decimals):
    """Decode only legacy fixture layout. The zero discriminator is NOT live chain proof."""
    raw=base64.b64decode(encoded,validate=True)
    if len(raw)!=81 or raw[:8]!=bytes(8) or raw[48] not in (0,1):raise ValueError("not exact historical fixture")
    token,quote,real_token,real_quote,supply=struct.unpack_from("<QQQQQ",raw,8)
    price=reserve_price(quote,quote_mint,quote_decimals,token,token_decimals)
    return {"price":str(price),"quote_mint":quote_mint,"complete":bool(raw[48]),"fixture_only":True,"market_cap":str(price*Decimal(supply)/Decimal(10)**token_decimals)}

NEXT={4:"ambiguous legacy SOL creation remains blocked; explicit current creation receipt",12:"historical binary fixture decoder only; no tracker",15:"exact explicit raw units only; no PumpDev adapter",21:"no combined enrichment-cycle implementation",31:"source provenance retained; no independent baseline merge",38:"exact 6/8-decimal curve fixture calculations; no RPC tracking",42:"no RPC batch quarantine implementation"}
PARTIAL_TESTS={
 4:["test_creation_explicit","test_missing_quote_fails_closed"],
 12:["test_curve_original_binary_layout"],
 15:["test_raw_units_6_8_9","test_invalid_decimals_and_bool"],
 31:["test_creation_explicit"],
 38:["test_curve_non_sol_precision"],
}
def trace(historical, prior_trace=None, current_log=None):
    freeze(); old=json.loads(Path(historical).read_text())
    rows=list(csv.DictReader((HERE.parent/"brain_634/historical/historical_mapping.csv").open()))
    if len(rows)!=42 or len(old["cases"])!=42 or [r["id_original_completo"] for r in rows]!=[x["id"] for x in old["cases"]]:raise ValueError("original IDs mismatch")
    prior=json.loads(Path(prior_trace).read_text())["cases"] if prior_trace else [None]*42
    log=Path(current_log).read_text() if current_log else ""
    if prior_trace and [p["original_id"] for p in prior]!=[o["id"] for o in old["cases"]]:raise ValueError("prior IDs mismatch")
    cases=[]
    for r,o,p in zip(rows,old["cases"],prior):
        n=int(r["n"]); names=PARTIAL_TESTS.get(n,[])
        verified=[name for name in names if any(line.startswith(name+" (") and line.endswith("... ok") for line in log.splitlines()) and log.rstrip().endswith("OK")]
        if current_log and len(verified)!=len(names):raise ValueError("partial test evidence missing")
        cases.append({"n":n,"id":r["id_original_completo"],"historical":o["rc2_original"],
                      "current_accredited":False,"prior_partial_reference":p.get("current_evidence") if p else None,
                      "new_partial_tests_passed":verified,"work":NEXT.get(n,r["limite"])})
    return {"denominator":42,"historical_pass":old["original_pass"],"current_accredited":0,
            "prior_partial_references":sum(bool(r["prior_partial_reference"]) for r in cases),
            "new_partial_ids":sum(bool(r["new_partial_tests_passed"]) for r in cases),"cases":cases}
if __name__=="__main__":
    import sys
    print(json.dumps(trace(*sys.argv[1:]),indent=2,ensure_ascii=False))
