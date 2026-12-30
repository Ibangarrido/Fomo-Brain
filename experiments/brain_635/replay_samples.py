"""Historical frame replay into one frozen sample window. Not a real-time test."""
import argparse,json
from pathlib import Path
from observer import Observer,sha,verify_rows,utc_seconds
from durable import read_block
def run(src,out):
    specs=json.loads((src/"capture_summary.json").read_text())
    events=[]
    for spec in specs:
        p=src/(spec["source"]+".jsonl")
        if sha(p)!=spec["sha256"]:raise ValueError("input mismatch")
        for r in verify_rows(p):
            if r["kind"]=="frame":events.append((utc_seconds(r["utc"]),spec["source"],r["data"]))
    events.sort(key=lambda r:r[0])
    start=events[0][0]-300
    c=Observer(out,start,start+3600)
    for t,s,x in events:c.frame(s,t,x)
    result=c.report("historical_shifted_window","historical_replay_not_live")
    # preserve receipt timestamps and structures. Window placement only is artificial.
    expected=[(s,t,x) for t,s,x in events if start+300<=t<start+360]
    rows=[];prev="0"*64
    for part in result["raw_sample_manifest"]:
        rows+=read_block(out/part["file"],part,prev);prev=part["sha256"]
    assert rows==expected
    return {"input_frames":len(events),"sample_rows_exact":len(rows),"roundtrip":True,
            "disk_signature_count":result["signature_identity_disk_count"],
            "repeat_signature_count":result["repeated_signature_notifications"],
            "total_bytes":result["evidence_bytes"],
            "raw_block_bytes":sum(p["bytes"] for p in result["raw_sample_manifest"]),
            "live_gate_pass":False,"note":"historical capture re-positioned relative to the window; no throughput/coverage or daily projection certified"}
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("src",type=Path);p.add_argument("out",type=Path);a=p.parse_args()
    print(json.dumps(run(a.src,a.out),indent=2))
