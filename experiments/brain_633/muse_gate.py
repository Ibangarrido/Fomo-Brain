"""Audit a completed session against immutable Muse criteria; read only."""
import argparse, hashlib, json
from pathlib import Path
from capture import canonical

CRITERIA = Path(__file__).with_name("muse_thresholds_v2.json")

def audit(directory, phase=1):
    c=json.loads(CRITERIA.read_text())
    r=json.loads((directory/"summary.json").read_text())
    prior="0"*64; seq=duplicates=bytes_read=0; keys=set(); chain_ok=True
    for p in sorted(directory.glob("journal-*.jsonl")):
        with p.open("rb") as f:
            for raw in f:
                bytes_read+=len(raw)
                row=json.loads(raw); digest=row.pop("digest")
                chain_ok &= row["seq"]==seq and row["prev"]==prior and hashlib.sha256(canonical(row)).hexdigest()==digest
                prior=digest;seq+=1
                if row["kind"]=="event":
                    d=row["data"];e=d["event"];s=d["source"]
                    k=(s,e["signature"],e["mint"] if s=="portal" else e["log_index"])
                    duplicates+=k in keys;keys.add(k)
    chain_ok &= prior==r["journal_tail"] and bytes_read==r["journal_bytes"]
    duration=r["requested"][1]-r["requested"][0]
    by_source=r.get("source_uptime",{})
    gaps=[g for rows in r.get("source_gaps",{}).values() for g in rows]
    unexplained=sum(not g.get("causes") for g in gaps)
    discordances=[x for x in r["birth_rows"] if x["status"] in ("solana_only","portal_only")]
    # No fabricated explanation: a receipt in a gap is not proof of why the other source missed it.
    stats=r["stats"]; latency=r.get("latency_by_source",{})
    dropped=sum(stats.get(s+"_"+k,0) for s in ("solana","portal") for k in ("queued_unprocessed","dropped_at_enqueue"))
    queue_measured=all(s+"_queue_lag_max_us" in stats and s+"_queued_unprocessed" in stats for s in ("solana","portal"))
    lag=max(stats.get(s+"_queue_lag_max_us",0) for s in ("solana","portal"))/1e6 if queue_measured else None
    projected=bytes_read/duration*86400
    checks={
        "actual_live_window":r["origin"]=="live_transport_only" and abs(duration-(c["short_seconds"] if phase==1 else c["long_seconds"]))<.001 and r["reason"]=="duration",
        "source_uptime_each":all(by_source.get(s,0)>=c["min_source_uptime"] for s in ("solana","portal")),
        "common_uptime":r["common_transport_fraction"]>=c["min_common_transport_fraction"],
        "gap_max":max([r["max_gap_s"]]+[g["end"]-g["start"] for g in gaps])<=c["max_gap_s"],
        "gap_explanations":set(r.get("source_gaps",{}))=={"solana","portal"} and unexplained==0,
        "discordances_explained":len(discordances)==0,
        "journal_integrity":bool(chain_ok),
        "zero_duplicates":duplicates==0,
        "queue":queue_measured and dropped==0 and lag<=c["max_queue_lag_s"],
        "legacy_42_mapping":False, # separate frozen suite not mapped/validated
        "latency_reported":all(all(latency.get(s,{}).get(k) is not None for k in ("median","p95","p99")) for s in ("solana","portal")),
        "finalized_delta_reported":r.get("finalized_delay",{}).get("n",0)>0,
        "journal_projection":projected<=c["max_projected_journal_bytes_24h"],
        "independent_coverage":False, # independent archive not available; never infer from union
        "no_entries_or_fills":r["strict_entry_authorized"] is False and r["verified_fills"]==0,
    }
    received=sum(stats.get(s+"_frames",0) for s in ("solana","portal"))
    repeated=stats.get("duplicate_notification",0)+stats.get("portal_duplicate_notification",0)
    return dict(passed=all(checks.values()),checks=checks,criteria_sha256=hashlib.sha256(CRITERIA.read_bytes()).hexdigest(),
                duration_s=duration,source_uptime=by_source,unexplained_gaps=unexplained,discordances=discordances,
                duplicate_journal_events=duplicates,repeated_notifications=repeated,received_frames=received,
                repeated_notifications_pct=100*repeated/received if received else None,
                latency_by_source=latency,finalized_delay=r.get("finalized_delay"),bytes_per_hour=bytes_read/duration*3600,
                projected_bytes_24h=projected,independent_denominator=None,coverage=None,queue_dropped=dropped if queue_measured else None,queue_lag_s=lag,historical_timeouts=r.get("historical_timeouts",[]),
                entries_authorized=False,verified_fills=0)
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("directory",type=Path);p.add_argument("--phase",type=int,choices=[1,24],default=1)
    a=p.parse_args();print(json.dumps(audit(a.directory,a.phase),indent=2))
