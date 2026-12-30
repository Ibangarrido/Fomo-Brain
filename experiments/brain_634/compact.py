"""Lossless raw sample blocks, with hash-chained manifest and exact replay.
Only offline evaluation; no network, orders, wallet or entry path.
"""
from pathlib import Path
import gzip, hashlib, json, math
from collections import Counter

def canonical(x):
    return json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode()
def digest(x): return hashlib.sha256(x).hexdigest()

def write_block(path, rows, previous="0"*64, cap=536870912):
    """Deduplicate identical frame bodies inside each block; preserve every receipt."""
    bodies=[]; indexes={}; receipts=[]
    for source,t,frame in rows:
        key=canonical(frame)
        if key not in indexes:
            indexes[key]=len(bodies);bodies.append(frame)
        receipts.append([source,t,indexes[key]])
    data={"schema":1,"previous":previous,"bodies":bodies,"receipts":receipts}
    blob=gzip.compress(canonical(data),compresslevel=9,mtime=0)
    if len(blob)>cap: raise OverflowError("sample storage cap; interval censored")
    with Path(path).open("xb") as f:f.write(blob)
    return {"file":Path(path).name,"sha256":digest(blob),"previous":previous,"bytes":len(blob),
            "receipts":len(receipts),"unique_bodies":len(bodies)}

def read_block(path, manifest, previous="0"*64):
    blob=Path(path).read_bytes()
    if digest(blob)!=manifest["sha256"] or len(blob)!=manifest["bytes"]:raise ValueError("block digest/size mismatch")
    data=json.loads(gzip.decompress(blob))
    if data["previous"]!=previous or manifest["previous"]!=previous:raise ValueError("chain mismatch")
    rows=[(s,t,data["bodies"][i]) for s,t,i in data["receipts"]]
    if len(rows)!=manifest["receipts"] or len(data["bodies"])!=manifest["unique_bodies"]:raise ValueError("manifest count mismatch")
    return rows

def project(storage, active_seconds, raw_bytes, sample_seconds_per_hour=180):
    """Conservative active-rate projection; components separate, not a live pass."""
    if active_seconds<=0:raise ValueError("no measured active sample")
    base=math.ceil(storage*86400/active_seconds)
    raw=math.ceil(raw_bytes*sample_seconds_per_hour*24/active_seconds)
    return {"base_projected_24h":base,"raw_projected_24h":raw,"total_projected_24h":base+raw,
            "cap":536870912,"within_cap_model":base+raw<=536870912,
            "active_seconds":active_seconds,"raw_sample_seconds_per_projected_hour":sample_seconds_per_hour,
            "live_gate_pass":False}

def common_births(rows):
    """Observed denominators: never infer all-market coverage."""
    inside=[r for r in rows if any(r["common_transport_receipts"].values())]
    both=[r for r in inside if all(r["common_transport_receipts"].get(k) is True for k in ("solana","portal"))]
    return {"observed_union_common":len(inside),"concordant_common":len(both),
        "discordant_common":len(inside)-len(both),"outside_common":len(rows)-len(inside),
        "all_market_coverage":None,"common_concordant_confirmed":sum(r.get("selected_rpc") is True and r["rpc"].get("status")=="confirmed" for r in both),"common_concordant_selected":sum(r.get("selected_rpc") is True for r in both),"resolved_common_discordances":sum(
          r["rpc"].get("status") in ("confirmed","failed","outside_window") for r in inside if r not in both)}

def gate(report, total_bytes, legacy_passed=0):
    """Additional strict v634 checks. A replay, missing evidence, or legacy <42 blocks."""
    c=json.loads(Path(__file__).with_name("frozen.json").read_text())
    birth=common_births(report.get("birth_rows",[]))
    duration=report.get("duration_s",0)
    uptime=report.get("uptime",{})
    stats=report.get("stats",{})
    lat=report.get("latencies_s",{})
    samples=report.get("sample_aggregate",{})
    keys=("solana","portal")
    common_s=sum(b-a for a,b in report.get("common_windows",[]))
    checks={
        "live_1h":report.get("origin")=="live" and duration==3600 and report.get("reason")=="duration",
        "uptime":all(uptime.get(s,0)>=c["min_source_uptime"] for s in keys),
        "common_uptime":duration>0 and common_s/duration>=c["min_common_transport_fraction"],
        "gap":report.get("max_gap_s",float("inf"))<=c["max_gap_s"] and report.get("unexplained_gaps")==0,
        "births":birth["observed_union_common"]>=c["min_births"] and birth["discordant_common"]==birth["resolved_common_discordances"],
        "concordant_rpc":birth["common_concordant_selected"]==min(c["concordant_sample_max"],birth["concordant_common"]) and birth["common_concordant_selected"]>0 and birth["common_concordant_confirmed"]==birth["common_concordant_selected"],
        "raw_integrity":report.get("raw_rows_verified",0)>0 and report.get("journal_rows_verified",0)>0,
        "finalized_delta":report.get("finalized_delay",{}).get("n",0)>0 and report.get("finalized_delay",{}).get("max_s",float("inf"))<=c["finalized_tolerance_s"],
        "duplicates":report.get("final_journal_duplicates")==0,
        "sampled_signatures":samples.get("planned")==3 and samples.get("valid")==3 and samples.get("denominator",0)>0 and samples.get("ratio") is not None,
        "storage":duration==3600 and 0<total_bytes<=c["max_hour_projection_bytes"],
        "queue":stats.get("backlog_instrumentation_complete") is True and all(stats.get(s+"_queue_lag_max_us",float("inf"))<=1000000 and stats.get(s+"_queue_overflow")==0 and stats.get(s+"_queued_unprocessed")==0 for s in keys),
        "latency":all(all(lat.get(s,{}).get(str(p)) is not None for p in (50,95,99)) for s in keys),
        "legacy":legacy_passed==42,
        "no_entries":report.get("entry_authorized") is False and report.get("verified_fills")==0 and report.get("cost_eur")==0,
    }
    # This implementation is an offline lab; it has no signed operational audit.
    return {"checks":checks,"all_checks_pass":all(checks.values()),"gate_pass":False,
            "reason":"offline evaluator; independent live audit required","entries_authorized":False,"birth_denominator":birth}

class SampleArchive:
    """Bounded chunk writer for integration into the observer.
    Flush each 4096 receipts or at subwindow end; evidence budget applies to all
    blocks. Once capacity is exhausted caller must censor the entire interval.
    """
    def __init__(self, directory, byte_cap, max_receipts=4096, max_input_bytes=8*1024*1024):
        if byte_cap<=0 or max_receipts<=0 or max_input_bytes<=0:raise ValueError("invalid cap")
        self.directory=Path(directory);self.directory.mkdir(parents=True,exist_ok=True)
        self.byte_cap=byte_cap;self.max_receipts=max_receipts;self.max_input_bytes=max_input_bytes
        self.parts=[];self.rows=[];self.input_bytes=0;self.size=0;self.censored=False
    def add(self,source,t,frame):
        if self.censored:raise OverflowError("sample censored")
        n=len(canonical([source,t,frame]))
        if n>self.max_input_bytes:
            self.censored=True;raise OverflowError("oversized raw frame")
        if self.rows and (len(self.rows)>=self.max_receipts or self.input_bytes+n>self.max_input_bytes):self.flush()
        self.rows.append((source,t,frame));self.input_bytes+=n
    def flush(self):
        if self.censored:raise OverflowError("sample censored")
        if not self.rows:return
        try:
            part=write_block(self.directory/f"raw-{len(self.parts):06}.json.gz",self.rows,
                self.parts[-1]["sha256"] if self.parts else "0"*64,self.byte_cap-self.size)
        except (OverflowError,OSError):
            self.censored=True;raise
        self.parts.append(part);self.size+=part["bytes"];self.rows=[];self.input_bytes=0
    def verify(self):
        if self.rows or self.censored:raise ValueError("sample incomplete")
        prev="0"*64
        for part in self.parts:
            yield from read_block(self.directory/part["file"],part,prev)
            prev=part["sha256"]
