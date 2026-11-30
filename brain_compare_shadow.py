"""PAPER ONLY paired exit experiments, not a portfolio backtest."""
from brain_reset_shadow import replay as profit
from brain_capital_guard_shadow import replay as guard

def compare(paths, fee=.01, capital=10):
    results={}
    for prices in paths:
        variants={}
        for threshold in (.20,.30,.50):
            variants[f"profit_{threshold}"]=profit(prices,threshold,fee,capital)["net"]
        g=guard(prices,fee=fee,capital=capital)
        variants["guard"]=g["pnl"] if g["reason"]!="open" else (None if g["value"] is None else g["value"]-capital)
        # Compare only matched, valued paths. Missing paths remain counted.
        complete=all(v is not None for v in variants.values())
        for name,value in variants.items():
            r=results.setdefault(name,dict(matched=0,excluded=0,net=0.,wins=0,losses=0.))
            if not complete:
                r["excluded"]+=1
                continue
            r["matched"]+=1
            r["net"]+=value
            r["wins"]+=int(value>0)
            r["losses"]+=max(0,-value)
    return results

if __name__=="__main__":
    r=compare([[1,1.5,2,.01],[1,None]],fee=0)
    assert all(v["matched"]==1 and v["excluded"]==1 for v in r.values())
    assert r["profit_0.2"]["net"]>0
    print("paired comparison smoke tests passed")
