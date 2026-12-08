"""Offline PAPER research; no orders, network or active ledger changes."""
import math
from statistics import median
from collections import defaultdict

def valid(x):
    return isinstance(x,(int,float)) and not isinstance(x,bool) and math.isfinite(x)

FEATURES=("cap","liquidity","volume1h","buy_ratio")

def analogues(current, history, limit=60):
    """Use only completed observations available before decision time."""
    if not all(valid(current.get(k)) and current[k]>0 for k in FEATURES):
        return {"status":"MISSING_FEATURES","count":0}
    best={}
    for r in history:
        if r.get("verified") is not True or not r.get("contract") or r["contract"]==current.get("contract"):
            continue
        if not (r["entry_ts"]<r["exit_ts"]<=current["ts"]):
            continue
        if not all(valid(r.get(k)) and r[k]>0 for k in FEATURES) or not valid(r.get("net_return")):
            continue
        d=sum(abs(math.log(r[k]/current[k])) for k in FEATURES)
        if r["contract"] not in best or d<best[r["contract"]][0]:
            best[r["contract"]]=(d,r["net_return"])
    values=[v for d,v in sorted(best.values())[:limit]]
    return {"status":"DESCRIPTIVE" if len(values)>=30 else "INSUFFICIENT_EVIDENCE",
            "count":len(values),"median_net_return":median(values) if values else None,
            "positive_fraction":sum(v>0 for v in values)/len(values) if values else None}

def confirmed(first, second, min_gap=30, max_gap=480):
    return (bool(first.get("contract")) and first.get("contract")==second.get("contract")
            and bool(first.get("pool")) and first.get("pool")==second.get("pool")
            and first.get("verified") is True and second.get("verified") is True
            and min_gap<=second["ts"]-first["ts"]<=max_gap
            and all(valid(x.get(k)) and x[k]>0 for x in (first,second) for k in ("price","liquidity","volume1h"))
            and second["price"]>first["price"] and second["volume1h"]>first["volume1h"]
            and second["liquidity"]>=first["liquidity"]*0.9)

def replay(quotes, target, stop, cost=10, fee=0.01):
    """Observed quotes only; no assumed fills at stop threshold."""
    if len(quotes)<2 or any(q.get("verified") is not True or not valid(q.get("price")) or q["price"]<=0 for q in quotes):
        return None
    identity=(quotes[0].get("contract"),quotes[0].get("pool"))
    if not all(identity) or any((q.get("contract"),q.get("pool"))!=identity or not valid(q.get("ts")) for q in quotes):
        return None
    if not all(valid(x) for x in (target,stop,cost,fee)) or target<=0 or not 0<stop<1 or cost<=0 or not 0<=fee<1:
        return None
    if any(b["ts"]<=a["ts"] for a,b in zip(quotes,quotes[1:])):
        return None
    entry=quotes[0]["price"]
    for q in quotes[1:]:
        move=q["price"]/entry-1
        if move>=target or move<=-stop:
            return {"net_eur":cost*((1-fee)**2*q["price"]/entry-1),"exit_ts":q["ts"],"reason":"target" if move>=target else "stop","execution_verified":False}
    return None

def compare_exits(quotes):
    return [{"target":t,"stop":s,"result":replay(quotes,t,s)} for t in (.20,.25,.40,.60) for s in (.10,.15,.20)]

def recurring(events, now):
    groups=defaultdict(set)
    for e in events:
        name=" ".join(str(e.get("name","")).casefold().split())
        if name and e.get("contract") and 0<=now-e["ts"]<=15*86400:
            groups[name].add(e["contract"])
    return {k:sorted(v) for k,v in groups.items() if len(v)>1}


def realized_metrics(closed):
    """Experimental closed-trade P&L only; never count deposits or unrealized marks."""
    seen={}
    excluded=0
    for row in closed:
        if row.get("kind")!="closed_trade" or row.get("paper_only") is not True or not row.get("trade_id") or not valid(row.get("net_eur")):
            excluded+=1
            continue
        key=row["trade_id"]
        value=row["net_eur"]
        if key in seen and seen[key]!=value:
            raise ValueError("Conflicting closed trade P&L")
        seen[key]=value
    wins=sum(v for v in seen.values() if v>0)
    losses=-sum(v for v in seen.values() if v<0)
    return dict(closed=len(seen),excluded=excluded,net_eur=wins-losses,
                gross_profit=wins,gross_loss=losses,
                profit_factor=wins/losses if losses else None,
                status="DESCRIPTIVE" if seen else "INSUFFICIENT_EVIDENCE",
                execution_verified=False)
