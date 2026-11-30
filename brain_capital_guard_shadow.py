"""PAPER ONLY: offline risk replay, no orders or ledger mutation."""
from math import isfinite

def replay(quotes, stop=.20, trailing=.15, activation=.20, fee=.01, capital=10):
    if not all(isfinite(x) for x in (stop,trailing,activation,fee,capital)) or not (0<stop<1 and 0<trailing<1 and activation>=0 and 0<=fee<1 and capital>0):
        raise ValueError("invalid parameters")
    def valid(q):
        return isinstance(q,(int,float)) and not isinstance(q,bool) and isfinite(q) and q>0
    if not quotes or not valid(quotes[0]):
        raise ValueError("invalid entry")
    units=capital*(1-fee)/quotes[0]
    peak=capital
    missing=0
    for i,q in enumerate(quotes[1:],1):
        if not valid(q):
            missing+=1
            continue
        net=units*q*(1-fee)
        peak=max(peak,net)
        reason=None
        if net<=capital*(1-stop):
            reason="stop"
        elif peak>=capital*(1+activation) and net<=peak*(1-trailing):
            reason="trailing"
        if reason:
            return dict(reason=reason,index=i,cash=net,pnl=net-capital,missing=missing,peak=peak)
    value=units*quotes[-1]*(1-fee) if valid(quotes[-1]) else None
    return dict(reason="open",cash=0,value=value,pnl=None,missing=missing,peak=peak)

if __name__=="__main__":
    assert replay([1,.01],fee=0)["cash"]==.1
    assert replay([1,None],fee=0)["value"] is None
    assert replay([1,1.5,1.2],fee=0)["reason"]=="trailing"
    assert replay([1,None,.7],fee=0)["missing"]==1
    print("capital guard smoke tests passed")
