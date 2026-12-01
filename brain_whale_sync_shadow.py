"""PAPER ONLY: offline wallet coincidence research, never executes trades."""
from math import isfinite

def evaluate(events, mint, cutoff, window=900):
    if not mint or not isfinite(cutoff) or window<=0:
        raise ValueError("invalid query")
    wallets={}
    seen=set()
    for r in sorted(events,key=lambda x:x["timestamp"]):
        t=r["timestamp"]
        if not isfinite(t) or not cutoff-window<=t<=cutoff:
            continue
        if r.get("mint")!=mint or r.get("chain")!="solana":
            continue
        if r.get("wallet_verified") is not True or r.get("transaction_verified") is not True:
            continue
        wallet,tx=r.get("wallet"),r.get("tx")
        amount=r.get("amount_tokens")
        side=r.get("side")
        if not wallet or not tx or side not in ("buy","sell") or not isinstance(amount,(int,float)) or isinstance(amount,bool) or not isfinite(amount) or amount<=0:
            continue
        key=(wallet,tx)
        if key in seen:
            continue
        seen.add(key)
        w=wallets.setdefault(wallet,dict(buys=0,sells=0,net=0.0))
        w["buys"]+=int(side=="buy")
        w["sells"]+=int(side=="sell")
        w["net"]+=amount if side=="buy" else -amount
    buyers=[w for w in wallets.values() if w["buys"] and w["net"]>0]
    return dict(distinct_net_buyers=len(buyers),
                repeat_buyers=sum(w["buys"]>1 for w in buyers),
                coincidence=len(buyers)>=3,
                independence_verified=False, safety_verified=False)

if __name__=="__main__":
    a=dict(timestamp=100,mint="test",chain="solana",wallet="a",tx="1",amount_tokens=10,side="buy",wallet_verified=True,transaction_verified=True)
    b=dict(a,wallet="b",tx="2")
    c=dict(a,wallet="c",tx="3")
    assert evaluate([a,a,b,c],"test",200)["coincidence"]
    assert evaluate([a,a,b],"test",200)["distinct_net_buyers"]==2
    assert not evaluate([a,b,dict(c,timestamp=201)],"test",200)["coincidence"]
    assert not evaluate([a,b,dict(c,wallet_verified=False)],"test",200)["coincidence"]
    assert not evaluate([a,b,c,dict(c,tx="4",timestamp=150,side="sell")],"test",200)["coincidence"]
    assert not evaluate([a,b,c],"test",200)["independence_verified"]
    print("whale sync smoke tests passed")
