"""PAPER ONLY. Pure candidate reevaluation; never places orders."""
from math import isfinite

def evaluate(previous, current, min_liquidity=5000, min_volume=5000, max_price_ratio=1.25):
    """Both observations must refer to the same mint and chronological seconds.
    Safety flags must be explicitly verified by the upstream data provider.
    """
    def number(x):
        return isinstance(x,(int,float)) and not isinstance(x,bool) and isfinite(x)
    if not previous.get("mint") or previous.get("mint") != current.get("mint"):
        return "identity_unverified"
    if previous.get("reason") not in {"age","market_cap","volume","confirmation","buy_pressure"}:
        return "not_eligible"
    for row in (previous,current):
        if not all(number(row.get(k)) for k in ("timestamp","price","liquidity","volume_1h","buy_ratio")):
            return "invalid_data"
        if row["price"]<=0 or row["liquidity"]<0 or row["volume_1h"]<0 or not 0<=row["buy_ratio"]<=1:
            return "invalid_data"
    if max_price_ratio not in (1.25, 1.50, 1.75):
        raise ValueError("unsupported experimental threshold")
    elapsed=current["timestamp"]-previous["timestamp"]
    if not 60<=elapsed<=14400:
        return "outside_window"
    if current.get("safety_verified") is not True or current.get("exit_executable") is not True:
        return "safety_unverified"
    if current["liquidity"]<max(min_liquidity,previous["liquidity"]*.9):
        return "liquidity_risk"
    if current["volume_1h"]<max(min_volume,previous["volume_1h"]*1.2):
        return "volume_unconfirmed"
    if current["buy_ratio"]<.60 or current["buy_ratio"]<=previous["buy_ratio"]:
        return "pressure_unconfirmed"
    if not 1.02<=current["price"]/previous["price"]<=max_price_ratio:
        return "price_unconfirmed"
    return "shadow_candidate"

if __name__=="__main__":
    p=dict(mint="synthetic",reason="volume",timestamp=100,price=1,liquidity=6000,volume_1h=4000,buy_ratio=.5)
    c=dict(p,timestamp=220,price=1.1,volume_1h=6000,buy_ratio=.65,safety_verified=True,exit_executable=True)
    assert evaluate(p,c)=="shadow_candidate"
    assert evaluate(p,dict(c,liquidity=1))=="liquidity_risk"
    assert evaluate(p,dict(c,timestamp=90))=="outside_window"
    assert evaluate(p,dict(c,exit_executable=False))=="safety_unverified"
    assert evaluate(p,dict(c,price=3))=="price_unconfirmed"
    assert evaluate(p,dict(c,price=1.4))=="price_unconfirmed"
    assert evaluate(p,dict(c,price=1.4),max_price_ratio=1.50)=="shadow_candidate"
    assert evaluate(p,dict(c,price=1.6),max_price_ratio=1.75)=="shadow_candidate"
    assert evaluate(p,dict(c,price=1.6,exit_executable=False),max_price_ratio=1.75)=="safety_unverified"
    print("second chance smoke tests passed")
