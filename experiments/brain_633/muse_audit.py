"""Audit journal evidence without touching state or trading. Fail closed."""
import argparse, collections, hashlib, json, math
from pathlib import Path
from capture import canonical

CRITERIA = json.loads(Path(__file__).with_name("muse_criteria.json").read_text())

def quantiles(values):
    v=sorted(values)
    return dict(n=len(v), **{f"p{p}": v[math.ceil(p*len(v)/100)-1] if v else None
                             for p in (50,95,99)})

def read_chain(directory, summary):
    prev="0"*64; seq=0; size=0
    for p in sorted(directory.glob("journal-*.jsonl")):
        with p.open("rb") as f:
            for line in f:
                size+=len(line); row=json.loads(line); digest=row.pop("digest")
                if row["prev"]!=prev or row["seq"]!=seq or hashlib.sha256(canonical(row)).hexdigest()!=digest:
                    raise ValueError("invalid sequence/hash")
                prev=digest; seq+=1
                yield row
    if prev!=summary["journal_tail"] or size!=summary["journal_bytes"]:
        raise ValueError("incomplete journal")

def audit(directory):
    s=json.loads((directory/"summary.json").read_text())
    c=CRITERIA; lat=collections.defaultdict(list); unknown=collections.Counter()
    quotes=collections.Counter(); disconnects=[]; n=0
    for row in read_chain(directory,s):
        n+=1; d=row["data"]
        if row["kind"]=="disconnect":disconnects.append(d)
        if row["kind"]!="event":continue
        e=d["event"]; source=d["source"]; ts=e.get("source_ts_unix")
        if type(ts) in (float,int) and math.isfinite(ts) and 0<=d["t"]-ts<86400:
            lat[source].append(d["t"]-ts)
        else:unknown[source]+=1
        quotes[source+":"+e.get("quote_asset_status","unknown")]+=1
    delta=[]; explanation=collections.Counter(); births=[]
    for b in s["birth_rows"]:
        status=b["status"]; receipts=b["receipts"]; lag=b.get("finalized_delay_s")
        if lag is not None:delta.append(lag)
        if status=="both":
            why="matched" if abs(lag)<=c["finalized_tolerance_s"] else "matched_excess_delay"
        elif status=="outside":why="outside_common_window_censored"
        elif len(receipts)==2:why="counterpart_outside_common_window_censored"
        else:why="unresolved_single_source" # do not invent cause
        explanation[why]+=1; births.append(dict(b,explanation=why))
    unresolved=explanation["unresolved_single_source"]+explanation["matched_excess_delay"]
    explained=(len(births)-unresolved)/len(births) if births else None
    duration=s["requested"][1]-s["requested"][0]
    # Extrapolate per observed common second, conservative for short/partial sessions.
    projected=math.ceil(s["journal_bytes"]*86400/s["common_transport_s"]) if s["common_transport_s"] else None
    counts=s["stats"]; drops=sum(v for k,v in counts.items() if k.endswith(("_queued_unprocessed","_dropped_at_enqueue")))
    lag=max((v/1e6 for k,v in counts.items() if k.endswith("_queue_lag_max_us")),default=None)
    latency={source:dict(quantiles(lat[source]),unknown=unknown[source]) for source in ("solana","portal")}
    gates=dict(live_hour=s["origin"]=="live_transport_only" and duration>=c["short_seconds"] and s["reason"]=="duration",
        uptime=s["common_transport_fraction"]>=c["min_common_transport_fraction"],
        gap=s["max_gap_s"]<=c["max_gap_s"],
        independent_coverage=False, # no independent enumerator implemented; cannot pass
        discordances=explained is not None and explained>=c["discordances_explained_fraction"],
        storage=projected is not None and projected<=c["max_projected_journal_bytes_24h"],
        queue=drops==0 and lag is not None and lag<=c["max_queue_lag_s"],
        latency=all(v["n"]>0 for v in latency.values()),
        legacy_42=False)
    return dict(origin=s["origin"],window=s["requested"],common_transport_fraction=s["common_transport_fraction"],max_gap_s=s["max_gap_s"],
        common_windows=s["common_windows"],censored_gaps=s["gaps"],disconnect_events=disconnects,
        chain_verified=True,journal_rows=n,journal_bytes=s["journal_bytes"],projected_bytes_24h=projected,
        per_source_frames_per_s={k:counts.get(k+"_frames",0)/duration for k in ("solana","portal")},
        bytes_per_hour_after_dedupe=s["journal_bytes"]*3600/duration,
        queue_dropped_or_unprocessed=drops,max_queue_lag_s=lag,latencies_s=latency,finalized_minus_portal_s=quantiles(delta),
        quote_class_counts=dict(quotes),unknown_discriminator=counts.get("unknown_discriminator",0),
        birth_discordances=dict(explanation),birth_details=births,explained_fraction=explained,
        independent_denominator=None,coverage=None,coverage_proven=False,gates=gates,allow_24h=all(gates.values()),
        entry_authorized=False,verified_fills=0)

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("directory",type=Path);p.add_argument("--out",type=Path,required=True);a=p.parse_args()
    with a.out.open("x") as f:json.dump(audit(a.directory),f,indent=2)
