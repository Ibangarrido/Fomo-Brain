"""Read-only PAPER loss audit. Flags are hypotheses, never causal proof."""
import math
from collections import Counter

def num(x):
    return isinstance(x,(int,float)) and not isinstance(x,bool) and math.isfinite(x)

def audit(row):
    pnl=row.get("pnl_eur")
    if not num(pnl) or pnl>=0:
        return None
    flags=[]
    missing=[]
    for field in ("quote_gap_seconds","quote_jump_pct","exit_liquidity_usd","quote_age_at_poll_seconds"):
        x=row.get(field)
        if not num(x) or (field!="quote_jump_pct" and x<0):
            missing.append(field)
    if row.get("exit_reason")=="user_authorized_paper_write_off":
        flags.append("ACCOUNTING_WRITE_OFF")
    if "quote_gap_seconds" not in missing and row["quote_gap_seconds"]>60:
        flags.append("MONITORING_GAP")
    if "quote_jump_pct" not in missing and row["quote_jump_pct"]<=-15:
        flags.append("OBSERVED_PRICE_JUMP")
    if "exit_liquidity_usd" not in missing and row["exit_liquidity_usd"]<5000:
        flags.append("LOW_EXIT_LIQUIDITY")
    if "quote_age_at_poll_seconds" not in missing and row["quote_age_at_poll_seconds"]>60:
        flags.append("STALE_QUOTE")
    if row.get("execution_verified") is not True:
        flags.append("UNVERIFIED_EXECUTION")
    if not flags:
        flags.append("CAUSE_UNDETERMINED")
    return {"pnl_eur":pnl,"flags":flags,"missing":missing,"causal_proof":False}

def summarize(rows):
    audited=[a for r in rows if (a:=audit(r)) is not None]
    return {"loss_rows":len(audited),"net_losses_eur":sum(a["pnl_eur"] for a in audited),
            "flags":dict(Counter(f for a in audited for f in a["flags"])),
            "missing_fields":dict(Counter(f for a in audited for f in a["missing"])),
            "note":"Flags overlap; counts are not independent causes or trade recommendations."}
