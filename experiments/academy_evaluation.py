"""Offline PAPER-only evaluation. No network, orders or active ledger writes."""
import json
import math
import os
from pathlib import Path
from experiments.academy_memory_v1 import classify

def save_memory(path, records):
    path = Path(path)
    if path.name != "academy_experimental_memory.json":
        raise ValueError("Dedicated experimental memory required")
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(records, allow_nan=False), encoding="utf-8")
    os.replace(tmp, path)

def audit(history, accepted, outcome_pct):
    pattern = classify(history)
    return {"pattern": pattern, "accepted": accepted,
            "outcome_pct": outcome_pct,
            "missed_opportunity": not accepted and outcome_pct > 0,
            "losing_entry": accepted and outcome_pct < 0}

def whale_signal(net_flow, verified):
    if not verified or net_flow is None or not math.isfinite(net_flow):
        return "unknown"
    return "accumulation" if net_flow > 0 else "distribution" if net_flow < 0 else "neutral"

def exit_replay(prices, initial=10.0):
    """Illustrative partial exit replay; excludes fees and execution feasibility."""
    if not prices or any(not math.isfinite(p) or p <= 0 for p in prices):
        raise ValueError("Invalid price history")
    units = initial / prices[0]
    cash = 0.0
    for target, fraction in ((1.2, .25), (1.3, .25), (2., .5)):
        # Each target is independently evaluated on the observed path.
        hit = next((p for p in prices if p >= prices[0]*target), None)
        if hit is not None:
            sold = initial / prices[0] * fraction
            units -= sold
            cash += sold * hit
    return {"realized_cash": cash, "remaining_mark": units*prices[-1],
            "indicative_pnl": cash+units*prices[-1]-initial,
            "execution_verified": False}

def compare(rows):
    """Paired out-of-sample observations only, same contract and horizon."""
    seen = set()
    differences = []
    for r in rows:
        key = (r["contract"], r["horizon"])
        if key in seen or not r.get("out_of_sample"):
            continue
        a,b = r["baseline_pnl"],r["candidate_pnl"]
        if not all(math.isfinite(x) for x in (a,b)):
            continue
        seen.add(key)
        differences.append(b-a)
    return {"pairs":len(differences),"net_difference":sum(differences),
            "improved_pairs":sum(x>0 for x in differences),
            "promotion_authorized":False}
