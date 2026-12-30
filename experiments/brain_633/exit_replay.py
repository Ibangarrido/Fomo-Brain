"""Read-only replay of archived #422 decisions; indicative prices are not fills."""
import argparse, collections, hashlib, json, math, zipfile
from pathlib import Path
from muse_audit import CRITERIA

def num(x):return type(x) in (int,float) and math.isfinite(x)
def replay(path):
    digest=hashlib.sha256(path.read_bytes()).hexdigest()
    with zipfile.ZipFile(path) as z:
        state=json.loads(z.read("brain_clean_v1_paper2_state.json"))
    closed=state["closed"]
    if len(closed)!=105:raise ValueError("expected exact cohort of 105 closed")
    rows=[]
    for i,r in enumerate(closed):
        entry=r.get("entry_price"); et=r.get("entry_quote_ts"); xt=r.get("exit_quote_ts")
        if not (num(entry) and entry>0 and num(et) and num(xt) and et<=xt):
            rows.append(dict(index=i,state="CENSORED_INVALID",execution_verified=False));continue
        # Exact archived quotes only; no interpolation and no quotes outside trade interval.
        observations=[(et,entry,r.get("entry_liquidity_usd")),(xt,r.get("exit_price"),r.get("exit_liquidity_usd"))]
        pt=r.get("previous_quote_ts")
        if num(pt) and et<=pt<=xt:observations.append((pt,r.get("previous_quote_price"),None))
        for h in state.get("history",{}).get(r["key"],[]):
            t=h.get("ts")
            if num(t) and et<=t<=xt:observations.append((t,h.get("price"),h.get("liquidity")))
        obs=sorted({(t,p,l if num(l) else None) for t,p,l in observations if num(p) and p>=0},key=lambda x:(x[0],x[1],x[2] is None))
        threshold=entry*(1-CRITERIA["stop_bps"]/10000)
        first=next((x for x in obs if x[1]<=threshold),None)
        audit=r.get("shadow_exit_audit") or {}
        # A low-liquidity flag is not an executable price or proof of stop breach.
        low=audit.get("first_low_liquidity_ts"); recovery=audit.get("first_liquidity_recovery_ts")
        rows.append(dict(index=i,symbol=r["symbol"],key=r["key"],historical_exit_reason=r["exit_reason"],
            recorded_gap_s=r.get("quote_gap_seconds"),observations=len(obs),
            max_observed_gap_s=max((b[0]-a[0] for a,b in zip(obs,obs[1:])),default=None),
            first_sampled_stop_ts=first[0] if first else None,first_sampled_stop_price=first[1] if first else None,
            first_sampled_stop_liquidity=first[2] if first else None,
            first_low_liquidity_ts=low,first_liquidity_recovery_ts=recovery,
            low_liquidity_interval_s=recovery-low if num(low) and num(recovery) and recovery>=low else None,
            state="STOP_INDICATIVE_PENDING" if first else "NO_OBSERVED_STOP_NOT_PROOF",
            exact_size_quote_verified=False,execution_verified=False,realized_counterfactual_eur=None))
    return dict(source_sha256=digest,cohort=len(closed),states=dict(collections.Counter(r["state"] for r in rows)),
        historical_reasons=dict(collections.Counter(r["exit_reason"] for r in closed)),verified_exits=0,
        entries_authorized=False,rows=rows)

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("archive",type=Path);p.add_argument("--out",type=Path,required=True);a=p.parse_args()
    with a.out.open("x") as f:json.dump(replay(a.archive),f,indent=2)
