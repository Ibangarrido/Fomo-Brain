"""Offline orchestration; accepts supplied evidence, never trades or touches PAPER2."""
from ferrari_radar_batch_lab import plan,batch_urls,verified_pairs,freshness
from ferrari_checkpoint_lab import CheckpointJournal
from ferrari_watchdog_lab import diagnose
from ferrari_learning_lab import evaluate
from ferrari_learning_audit_lab import audit
import hashlib
import json
from ferrari_loss_audit_lab import summarize
from ferrari_strategy_lab import analogues,confirmed,compare_exits,recurring,realized_metrics

def cycle(directory, cycle_id, evidence):
    journal=CheckpointJournal(directory)
    latest=journal.latest()
    seq, state=latest or (0,{"portfolio_id":"ferrari-checkpoint-lab","cash":100,"cursor":0})
    fingerprint=hashlib.sha256(json.dumps(evidence,sort_keys=True,allow_nan=False).encode()).hexdigest()
    if state.get("cycle_id")==cycle_id:
        if state.get("evidence_sha256")!=fingerprint:
            raise ValueError("Conflicting cycle evidence")
        return state
    p=plan(evidence["active"],evidence["isolated"],evidence["watches"],evidence["cases"],state["cursor"])
    requested=p["active"]+p["discovery"]+p["isolated"]
    pairs=verified_pairs(evidence["payload"],requested)
    report={"plan":p,"batch_urls":batch_urls(requested),"observed_pairs":len(pairs),
            "pool_freshness":{k:len(v) for k,v in freshness(pairs,evidence["now_ts"]).items()},
            "watchdog":diagnose(evidence["runs"],evidence["now_iso"]),
            "losses":summarize(evidence["closed"]),
            "realized_metrics":realized_metrics(evidence["closed"]),
            "learning":evaluate(evidence["trials"],evidence["cutoff"]),
            "learning_audit":audit(evidence.get("paired_trials",[]),evidence["cutoff"],evidence.get("candidate_id","unconfigured")),
            "analogues":analogues(evidence["current"],evidence["history"]),
            "confirmed":confirmed(evidence["first"],evidence["second"]),
            "exit_comparison":compare_exits(evidence["quotes"]),
            "recurring":recurring(evidence["events"],evidence["now_ts"])}
    result={**state,"cycle_id":cycle_id,"evidence_sha256":fingerprint,"cursor":state["cursor"]+2,"report":report,"paper_only":True}
    journal.save(cycle_id,result,seq)
    return result
