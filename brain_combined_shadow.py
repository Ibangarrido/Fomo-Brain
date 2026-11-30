"""PAPER ONLY. Combined exit experiment on chronological bid proxies."""
from math import isfinite, isclose

def replay(prices, threshold=.30, stop=.20, trailing=.15, fee=.01, capital=10):
    def valid(x):
        return isinstance(x,(int,float)) and not isinstance(x,bool) and isfinite(x) and x>0
    if not prices or not valid(prices[0]) or not valid(capital) or not (0<threshold<1 and 0<stop<1 and 0<trailing<1 and 0<=fee<1):
        raise ValueError("invalid input")
    units=capital*(1-fee)/prices[0]
    cash=0.
    peak=capital
    anchor=None
    events=[]
    for i,p in enumerate(prices[1:],1):
        if not valid(p):
            continue
        residual=units*p*(1-fee)
        equity=cash+residual
        peak=max(peak,equity)
        if equity<=capital*(1-stop) or (peak>=capital*(1+threshold) and equity<=peak*(1-trailing)):
            cash+=residual
            events.append((i,"guard",residual))
            return dict(cash=cash,residual=0.,net=cash-capital,events=events)
        target=capital*(1+threshold) if anchor is None else anchor*(1+threshold)
        if residual>=target or isclose(residual,target,rel_tol=1e-12):
            amount=capital if anchor is None else residual-anchor
            units-=amount/(p*(1-fee))
            cash+=amount
            anchor=units*p*(1-fee)
            events.append((i,"profit",amount))
    residual=units*prices[-1]*(1-fee) if valid(prices[-1]) else None
    return dict(cash=cash,residual=residual,net=None if residual is None else cash+residual-capital,events=events)

if __name__=="__main__":
    assert abs(replay([1,.01],fee=0)["cash"]-.1)<1e-9
    assert replay([1,None],fee=0)["net"] is None
    assert replay([1,1.3,.01],fee=0)["cash"]>=10
    assert replay([1,1.3],fee=.01)["cash"]==0
    print("combined smoke tests passed")
