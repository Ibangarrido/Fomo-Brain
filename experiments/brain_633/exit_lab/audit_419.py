"""Read-only reproduction of two outstanding Muse questions, using frozen #419."""
import argparse, hashlib, json, zipfile
from pathlib import Path

SHA="5cdc13830b1d294dd54ca73b349781ee40d6d43d198f1d0ea2b232b421939506"
BYTE_COUNT=288869
ENGINE="0142b54dba2faeebee7503edab9d02a0fe2c789d"
STATE="brain_clean_v1_paper2_state.json"
REPORT="brain_clean_v1_paper2_report.json"

def inspect(path):
    raw=Path(path).read_bytes()
    if len(raw)!=BYTE_COUNT or hashlib.sha256(raw).hexdigest()!=SHA:
        raise ValueError("not exact #419")
    with zipfile.ZipFile(path) as z:
        state=json.loads(z.read(STATE));report=json.loads(z.read(REPORT))
    if report["run"]["sha"]!=ENGINE:
        raise ValueError("not expected engine")
    active=list(state["positions"].values())
    if len(active)!=1 or active[0]["symbol"]!="ATTENTION":
        raise ValueError("unexpected active positions")
    pos=active[0]; key=pos["key"]; ts=pos["entry_quote_ts"]
    entries=[x for x in state["decisions"] if x.get("key")==key and x.get("decision")=="PAPER_ENTRY"]
    q=[x for x in state["history"][key] if x["ts"]<=ts][-3:]
    if len(q)!=3 or q[-1]["ts"]!=ts:raise ValueError("exact entry history not available")
    # Same pure conditions as brain_clean_v1.py lines 318-323 at ENGINE.
    steps=[]
    for i,(a,b) in enumerate(zip(q,q[1:]),1):
        steps.append(dict(transition=i,seconds=b["ts"]-a["ts"],time_ok=b["ts"]>a["ts"]+20,
            cap_before=a["cap"],cap_after=b["cap"],cap_increasing=b["cap"]>a["cap"],
            price_before=a["price"],price_after=b["price"],price_increasing=b["price"]>a["price"],
            pass_rule=b["ts"]>a["ts"]+20 and b["cap"]>a["cap"] and b["price"]>a["price"]))
    return dict(input_sha256=SHA,input_bytes=BYTE_COUNT,actions_run_id=report["run"]["id"],engine_sha=ENGINE,
        history_source="artifact #419, last 3 snapshots at or before entry_quote_ts (no future observations)",
        symbol=pos["symbol"],key=key,entry_at=pos["entry_at"],entry_decisions=entries,
        three_step_recovery_pass=all(s["pass_rule"] for s in steps),failed_transitions=[s["transition"] for s in steps if not s["pass_rule"]],
        steps=steps,report_entries=report["entries"],aggregate_paper_entry=report["aggregate_counts"].get("paper_entry"),
        aggregate_shadow_three_step_would_block=report["aggregate_counts"].get("shadow_three_step_would_block"),
        last_poll_paper_entry=report["counts"].get("paper_entry",0),
        report_scope_explanation="Step returns only that poll's entries (engine line 623); main replaces report per poll (962) and aggregates counts (964,987). Thus last-poll entries empty despite one earlier entry.")
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("zip");p.add_argument("out");a=p.parse_args()
    result=inspect(a.zip)
    Path(a.out).write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n")
    print(json.dumps(result,ensure_ascii=False,indent=2))
