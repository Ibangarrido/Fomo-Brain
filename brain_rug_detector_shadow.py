"""PAPER ONLY: experimental risk flags, not proof of fraud."""
from math import isfinite

def valid(x):
    return isinstance(x,(int,float)) and not isinstance(x,bool) and isfinite(x)

def evaluate(rows, cutoff, mint):
    if not valid(cutoff) or not mint:
        raise ValueError("invalid query")
    data={}
    for r in rows:
        t=r.get("timestamp")
        if r.get("mint")!=mint or not valid(t) or not cutoff-900<=t<=cutoff:
            continue
        if t in data and data[t]!=r:
            return dict(status="blocked_unknown",flags=["conflicting_observations"])
        data[t]=r
    rows=[data[t] for t in sorted(data)]
    if not rows:
        return dict(status="blocked_unknown",flags=["missing_observations"])
    flags=[]
    last=rows[-1]
    if last.get("exit_executable") is False:
        flags.append("exit_unavailable")
    h=last.get("top10_share")
    if last.get("holders_verified") is True and valid(h) and .5<h<=1:
        flags.append("holder_concentration")
    verified=[r for r in rows if r.get("quote_verified") is True and r.get("liquidity_verified") is True and valid(r.get("price")) and valid(r.get("liquidity")) and r["price"]>=0 and r["liquidity"]>=0]
    if len(verified)>=2 and verified[-1] is last:
        p=max(r["price"] for r in verified[:-1])
        l=max(r["liquidity"] for r in verified[:-1])
        if p>0 and last["price"]<=p*.1:
            flags.append("extreme_price_drop")
        if l>0 and last["liquidity"]<=l*.7:
            flags.append("liquidity_drop")
    if len(verified)>=5 and verified[-1] is last:
        a=verified[-5:]
        if a[0]["price"]>0 and a[0]["liquidity"]>0 and all(y["price"]>x["price"] for x,y in zip(a,a[1:])) and a[-1]["price"]>=1.5*a[0]["price"] and a[-1]["liquidity"]<=1.05*a[0]["liquidity"]:
            flags.append("unsupported_staircase")
    complete=(len(verified)>=5 and verified[-1] is last and cutoff-last["timestamp"]<=60 and last.get("exit_executable") is True and last.get("holders_verified") is True and valid(h) and 0<=h<=1 and last["price"]>0 and last["liquidity"]>0)
    return dict(status="blocked_risk" if flags else ("no_flags_observed" if complete else "blocked_unknown"),flags=flags)

if __name__=="__main__":
    r=dict(mint="test",timestamp=100,price=1,liquidity=10000,quote_verified=True,liquidity_verified=True,exit_executable=True,holders_verified=True,top10_share=.2)
    assert evaluate([r,dict(r,timestamp=110,price=.01,liquidity=100)],110,"test")["status"]=="blocked_risk"
    assert evaluate([dict(r,exit_executable=False)],100,"test")["status"]=="blocked_risk"
    assert evaluate([r],100,"test")["status"]=="blocked_unknown"
    assert evaluate([r,dict(r,timestamp=110,price=.01)],100,"test")["status"]=="blocked_unknown"
    assert "holder_concentration" in evaluate([dict(r,top10_share=.6)],100,"test")["flags"]
    assert "unsupported_staircase" in evaluate([dict(r,timestamp=100+i,price=1+i*.2) for i in range(5)],104,"test")["flags"]
    print("rug detector smoke tests passed")
