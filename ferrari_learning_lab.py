"""Offline candidate evaluation. No automatic changes to active strategies."""
import math
from collections import defaultdict

def evaluate(rows, cutoff, min_contracts=30):
    """Rows are paired, net EUR outcomes at equal exposure and horizon.
    Candidate must be frozen before cutoff; caller must verify provenance.
    Repeated contracts are averaged, not counted as independent evidence.
    """
    groups=defaultdict(list)
    for r in rows:
        if r.get("verified") is not True or r.get("split")!="holdout":
            continue
        if not (r["candidate_frozen_at"] <= cutoff < r["entry_ts"] < r["exit_ts"]):
            continue
        if not r.get("contract") or not r.get("trial_id"):
            continue
        a,b=r["baseline_net"],r["candidate_net"]
        if not all(isinstance(x,(int,float)) and not isinstance(x,bool) and math.isfinite(x) for x in (a,b)):
            continue
        groups[r["contract"]].append((r["trial_id"],a,b))
    results=[]
    for contract, trials in groups.items():
        seen={}
        for key,a,b in trials:
            if key in seen and seen[key]!=(a,b):
                raise ValueError("Conflicting trial evidence")
            seen[key]=(a,b)
        results.append(tuple(sum(x[i] for x in seen.values())/len(seen) for i in (0,1)))
    n=len(results)
    base=sum(a for a,b in results)/n if n else None
    candidate=sum(b for a,b in results)/n if n else None
    wins=sum(b>a for a,b in results)
    status="INSUFFICIENT_EVIDENCE"
    if n>=min_contracts:
        status="REJECT"
        if candidate>0 and candidate>base and wins/n>=0.6 and min(b for a,b in results)>=min(a for a,b in results):
            status="REVIEW_CANDIDATE"
    return {"status":status,"contracts":n,"baseline_mean_net":base,
            "candidate_mean_net":candidate,"improved_contracts":wins,
            "automatic_rule_changes":False}
