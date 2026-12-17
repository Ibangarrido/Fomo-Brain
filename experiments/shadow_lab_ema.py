"""Offline EMA challenger. PAPER ONLY. No network or execution."""
import math

def regime(closes):
    """Contiguous, closed, equally spaced candles only; None resets warmup."""
    fast = slow = None
    count = 0
    out = []
    for p in closes:
        if type(p) not in (int, float) or not math.isfinite(p) or p <= 0:
            fast = slow = None
            count = 0
            out.append(None)
            continue
        fast = p if fast is None else fast + 0.2 * (p-fast)
        slow = p if slow is None else slow + (2/22) * (p-slow)
        count += 1
        out.append(None if count < 105 else ("bull" if fast > slow else "bear" if fast < slow else "flat"))
    return out

def bearish_crosses(closes):
    states = regime(closes)
    return [i for i in range(1,len(states)) if states[i-1] in ("bull","flat") and states[i]=="bear"]

def paired_report(rows):
    """One row per champion operation, net EUR after costs; unknown stays unknown."""
    seen=set()
    deltas=[]
    total=0
    for row in rows:
        key=row["id"]
        if key in seen:
            raise ValueError("duplicate operation")
        seen.add(key)
        total+=1
        a,b=row.get("champion_net"),row.get("challenger_net")
        if row.get("champion_verified") is True and row.get("challenger_verified") is True and all(type(v) in (int,float) and math.isfinite(v) for v in (a,b)):
            deltas.append(b-a)
    return {"total":total,"paired":len(deltas),"unknown":total-len(deltas),"mean_delta_eur":sum(deltas)/len(deltas) if deltas else None,"promotion_allowed":False}
