"""PAPER ONLY: paired learning audit, independent of active ledgers."""
import math
from collections import defaultdict

def audit(rows, cutoff, candidate_id, minimum=30):
    groups=defaultdict(list)
    seen={}
    rejected=0
    for r in rows:
        try:
            if r.get("verified") is not True or r.get("split")!="holdout" or r["candidate_id"]!=candidate_id:
                raise ValueError()
            if not r["frozen_at"]<=cutoff<r["entry_ts"]<r["exit_ts"]:
                raise ValueError()
            if not r["contract"] or not r["trial_id"] or not r["reason"]:
                raise ValueError()
            a,b,e=r["baseline_net"],r["candidate_net"],r["exposure"]
            if not all(type(x) in (int,float) and math.isfinite(x) for x in (a,b,e)) or e<=0:
                raise ValueError()
            key=r["trial_id"]
            value=(r["contract"],r["reason"],a/e,b/e)
        except (KeyError,TypeError,ValueError):
            rejected+=1
            continue
        if key in seen:
            if seen[key]!=value:
                raise ValueError("Conflicting evidence")
            continue
        seen[key]=value
        groups[value[0]].append(value[1:])
    paired=[]
    reasons=defaultdict(set)
    for contract, trials in groups.items():
        paired.append((sum(t[1] for t in trials)/len(trials),sum(t[2] for t in trials)/len(trials)))
        for reason,_,_ in trials:
            reasons[reason].add(contract)
    n=len(paired)
    base=sum(a for a,b in paired)/n if n else None
    candidate=sum(b for a,b in paired)/n if n else None
    wins=sum(b>a for a,b in paired)
    status="INSUFFICIENT_EVIDENCE"
    if n>=minimum:
        status="REJECT"
        if candidate>0 and candidate>base and wins/n>=.6 and min(b for a,b in paired)>=min(a for a,b in paired):
            status="REVIEW_CANDIDATE"
    return dict(status=status,contracts=n,rejected_rows=rejected,baseline_mean_return=base,
                candidate_mean_return=candidate,improved_contracts=wins,
                reason_counts={k:len(v) for k,v in reasons.items()},automatic_rule_changes=False)
