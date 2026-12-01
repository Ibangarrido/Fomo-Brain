"""PAPER ONLY: staged allocation simulation, no orders or ledger writes."""
from math import isfinite

def simulate(rows):
    spent=units=0.0
    initial=None
    last=-float("inf")
    fills=[]
    for row in rows:
        t=row.get("timestamp")
        p=row.get("price")
        if not all(isinstance(x,(int,float)) and not isinstance(x,bool) and isfinite(x) for x in (t,p)) or p<=0:
            continue
        if t<=last:
            raise ValueError("observations must be strictly chronological")
        last=t
        if len(fills)==3:
            break
        if not all(row.get(k) is True for k in ("safety_verified","exit_executable","liquidity_confirmed","volume_confirmed")):
            continue
        if initial is None and row.get("candidate_validated") is not True:
            continue
        stage=len(fills)
        if stage and (p<initial*(1.2 if stage==1 else 1.4) or p<=fills[-1]["price"]):
            continue
        amount=(3,3,4)[stage]
        if initial is None:
            initial=p
        spent+=amount
        units+=amount/p
        fills.append(dict(timestamp=t,price=p,amount=amount))
    return dict(spent=spent,units=units,fills=fills,unallocated=10-spent)

if __name__=="__main__":
    r=dict(timestamp=1,price=1,safety_verified=True,exit_executable=True,liquidity_confirmed=True,volume_confirmed=True,candidate_validated=True)
    assert simulate([r,dict(r,timestamp=2,price=.01)])["spent"]==3
    assert simulate([r,dict(r,timestamp=2,price=1.2),dict(r,timestamp=3,price=1.4)])["spent"]==10
    assert simulate([r,dict(r,timestamp=2,price=1.5,exit_executable=False)])["spent"]==3
    assert simulate([dict(r,candidate_validated=False)])["spent"]==0
    print("smart entry smoke tests passed")
