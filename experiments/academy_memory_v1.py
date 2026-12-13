"""Independent PAPER-only memory experiment. No execution or ledger access."""
from dataclasses import dataclass
from math import isfinite

@dataclass(frozen=True)
class Observation:
    contract: str
    timestamp: float
    cap: float
    liquidity: float
    buys: float
    sells: float

def classify(history):
    """Use only observations available at decision time."""
    if len(history) < 4:
        return "insufficient_history"
    h = sorted(history, key=lambda x: x.timestamp)
    if len({x.contract for x in h}) != 1 or len({x.timestamp for x in h}) != len(h):
        return "invalid_history"
    if any(not all(isfinite(v) and v >= 0 for v in (x.timestamp,x.cap,x.liquidity,x.buys,x.sells)) or x.cap <= 0 for x in h):
        return "invalid_history"
    peak = max(x.cap for x in h[:-1])
    last = h[-1]
    if last.cap < peak * .8 and last.cap > h[-2].cap:
        return "late_rebound"
    if last.liquidity < max(x.liquidity for x in h[:-1]) * .7:
        return "liquidity_deterioration"
    if last.buys <= last.sells:
        return "weak_buy_pressure"
    if all(a.cap < b.cap for a,b in zip(h[-4:],h[-3:])):
        return "rising_candidate"
    return "unconfirmed"

def summarize(records):
    """One completed experiment per contract and pattern; no automatic rule changes."""
    groups = {}
    seen = set()
    for r in sorted(records, key=lambda x: x["decision_ts"]):
        if r["outcome_ts"] <= r["decision_ts"]:
            continue
        key = (r["contract"], r["pattern"], r["horizon_minutes"])
        if key in seen or not isfinite(r["return_pct"]):
            continue
        seen.add(key)
        groups.setdefault((r["pattern"],r["horizon_minutes"]), []).append(r["return_pct"])
    return {k: {"contracts":len(v),"mean_return_pct":sum(v)/len(v),
                "loss_rate":sum(x<0 for x in v)/len(v),
                "status":"hypothesis_only"} for k,v in groups.items()}
