"""PAPER ONLY: creator history risk indicators, no orders or attribution of fraud."""
from math import isfinite

def valid(x):
    return isinstance(x,(int,float)) and not isinstance(x,bool) and isfinite(x)

def evaluate(candidate, history):
    creator=candidate.get("creator")
    cutoff=candidate.get("timestamp")
    empty=dict(prior_tokens=0,observed_tokens=0,extreme_drops=0,liquidity_drops=0,risk="unknown")
    if not creator or candidate.get("creator_verified") is not True or not valid(cutoff) or not candidate.get("mint"):
        return empty
    tokens={}
    for r in history:
        t=r.get("observed_at")
        launch=r.get("launch_at")
        mint=r.get("mint")
        if r.get("creator")!=creator or r.get("creator_verified") is not True or r.get("chain")!=candidate.get("chain"):
            continue
        if not mint or mint==candidate["mint"] or not valid(t) or not valid(launch) or not launch<=t<cutoff:
            continue
        flags=tokens.setdefault(mint,[False,False,False])
        p,q=r.get("reference_price"),r.get("price")
        l,m=r.get("reference_liquidity"),r.get("liquidity")
        if r.get("quote_verified") is True and valid(p) and valid(q) and p>0 and q>=0:
            flags[0]=True
            flags[1]|=q/p<=.1
        if r.get("liquidity_verified") is True and valid(l) and valid(m) and l>0 and m>=0:
            flags[2]|=m/l<=.1
    n=len(tokens)
    observed=sum(f[0] for f in tokens.values())
    drops=sum(f[1] for f in tokens.values())
    liquidity=sum(f[2] for f in tokens.values())
    risk="elevated" if drops or liquidity else ("no_observed_extreme_drop" if observed>=3 and observed==n else "unknown")
    return dict(prior_tokens=n,observed_tokens=observed,extreme_drops=drops,liquidity_drops=liquidity,risk=risk)

if __name__=="__main__":
    c=dict(creator="test",creator_verified=True,mint="new",chain="solana",timestamp=100)
    r=dict(c,mint="old",launch_at=1,observed_at=50,reference_price=1,price=.01,quote_verified=True,reference_liquidity=10000,liquidity=500,liquidity_verified=True)
    assert evaluate(c,[r,r])["extreme_drops"]==1
    assert evaluate(c,[r])["liquidity_drops"]==1
    assert evaluate(c,[dict(r,observed_at=101)])["risk"]=="unknown"
    assert evaluate(c,[dict(r,quote_verified=False,liquidity_verified=False)])["risk"]=="unknown"
    assert evaluate(dict(c,creator_verified=False),[r])["risk"]=="unknown"
    assert evaluate(c,[dict(r,mint="new")])["prior_tokens"]==0
    print("creator memory smoke tests passed")
