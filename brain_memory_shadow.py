"""Offline PAPER ONLY decision memory; no persistence or trading."""
from math import isfinite

def summarize(rows, cutoff, horizon=1200, tolerance=60):
    """Use only outcomes observed by cutoff, once per mint and decision time."""
    if horizon <= 0 or tolerance < 0:
        raise ValueError("invalid horizon")
    seen=set()
    groups={}
    for r in sorted(rows,key=lambda r:r["observed_at"]):
        t,o=r["decision_at"],r["observed_at"]
        if not (t+horizon<=o<=cutoff and o<=t+horizon+tolerance):
            continue
        key=(r["mint"],t)
        if key in seen:
            continue
        p,q=r["entry_quote"],r["outcome_quote"]
        if not all(isinstance(x,(int,float)) and not isinstance(x,bool) and isfinite(x) and x>0 for x in (p,q)):
            continue
        seen.add(key)
        g=groups.setdefault(r["reason"],{"count":0,"up25":0,"down30":0,"sum_return":0.0})
        change=q/p-1
        g["count"]+=1
        g["up25"]+=int(change>=.25)
        g["down30"]+=int(change<=-.30)
        g["sum_return"]+=change
    return groups

def multi_horizon(rows, cutoff):
    """Report separate windows; never substitute a late quote for an earlier one."""
    rows=list(rows)
    return {minutes:summarize(rows,cutoff,minutes*60,tolerance)
            for minutes,tolerance in ((5,60),(20,120),(60,300),(240,900))}

if __name__=="__main__":
    r=dict(mint="test",decision_at=0,observed_at=1200,entry_quote=1,outcome_quote=1.5,reason="volume")
    assert summarize([r,r],1200)["volume"]["count"]==1
    assert summarize([r],1199)=={}
    assert summarize([dict(r,outcome_quote=None)],1200)=={}
    assert multi_horizon([r],1200)[20]["volume"]["count"]==1
    assert multi_horizon([r],1200)[5]=={}
    assert multi_horizon([dict(r,observed_at=1300)],1300)[20]["volume"]["count"]==1
    assert multi_horizon([dict(r,observed_at=1300)],1299)[20]=={}
    print("memory smoke tests passed")
