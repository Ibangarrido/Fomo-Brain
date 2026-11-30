"""Offline PAPER ONLY experiment; no ledger writes or network."""
from math import isfinite

def replay(prices, threshold=.30, fee=.01, capital=10.0):
    """Prices are chronological executable bid proxies; None means no quote.
    Initial entry is assumed executable at first price. Fees are proportional.
    Recover initial cash once possible, then skim gains above residual anchor.
    """
    if not prices or not (0 < threshold < 1 and 0 <= fee < 1 and capital > 0):
        raise ValueError("invalid experiment")
    def valid(p):
        return isinstance(p, (int,float)) and not isinstance(p,bool) and isfinite(p) and p > 0
    if not valid(prices[0]):
        raise ValueError("invalid entry")
    units = capital * (1-fee) / prices[0]
    cash, anchor, recovered = 0., 0., False
    events = []
    for i,p in enumerate(prices[1:],1):
        if not valid(p):
            continue
        net = units*p*(1-fee)
        if not recovered and net >= capital*(1+threshold):
            amount = capital
            recovered = True
        elif recovered and anchor > 0 and net >= anchor*(1+threshold):
            amount = net-anchor
        else:
            continue
        units -= amount/(p*(1-fee))
        cash += amount
        anchor = units*p*(1-fee)
        events.append((i,amount))
    residual = units*prices[-1]*(1-fee) if valid(prices[-1]) else None
    return dict(cash=cash, residual=residual, events=events,
                net=None if residual is None else cash+residual-capital)

def compare(prices, fee=.01):
    return {str(t):replay(prices,t,fee) for t in (.20,.30,.50)}

if __name__ == "__main__":
    r = replay([1,1.3,1.69,2.197,.01],.30,0)
    assert abs(r["cash"]-11.8)<1e-8
    assert replay([1, None],.30,0)["net"] is None
    assert replay([1,.01],.30,0)["cash"] == 0
    print("PAPER shadow smoke tests passed")
