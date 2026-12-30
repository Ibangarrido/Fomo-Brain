"""Benchmark using hashed historical 6.3.2 input, not a live session."""
from pathlib import Path
import argparse, sys, json, tempfile
from compact import SampleArchive, project, common_births, gate
p=argparse.ArgumentParser();p.add_argument("--predecessor",type=Path,required=True);p.add_argument("--input",type=Path,required=True);p.add_argument("--out",type=Path,required=True);a=p.parse_args()
sys.path.insert(0,str(a.predecessor))
from muse_observer import replay, verify_rows, sha
a.out.mkdir(parents=True,exist_ok=False)
capture=a.input/"live_sample"
spec=json.loads((capture/"capture_summary.json").read_text())
rows=[]
for s in spec:
    f=capture/(s["source"]+".jsonl")
    if sha(f)!=s["sha256"]:raise ValueError("source digest mismatch")
    for r in verify_rows(f):
        if r["kind"]=="frame":rows.append((s["source"],r["utc"],r["data"]))
rows.sort(key=lambda r:r[1])
archive=SampleArchive(a.out/"raw_sample",8*1024*1024)
for row in rows: archive.add(*row)
archive.flush()
assert list(archive.verify())==rows
m={"parts":archive.parts,"bytes":archive.size,"receipts":len(rows),"unique_bodies_within_blocks":sum(x["unique_bodies"] for x in archive.parts)}
r=replay(capture,a.out/"aggregate",a.input/"rpc_sample_crosscheck.json")
# Entire aggregate evidence, including identity.sqlite and report; sample projections
# use active Solana transport seconds, not the longer censored requested window.
base=sum(x.stat().st_size for x in (a.out/"aggregate").rglob("*") if x.is_file())
active=next(s["connected_duration_s_approx"] for s in spec if s["source"]=="solana")
raw_manifest_bytes=len(json.dumps(m).encode())
model=project(base,active,m["bytes"]+raw_manifest_bytes)
model["rpc_reserve_unmeasured_bytes_24h"]=2*1024**2*24
model["projected_with_unmeasured_reserve"]=model["total_projected_24h"]+model["rpc_reserve_unmeasured_bytes_24h"]
model["with_reserve_within_cap_model"]=model["projected_with_unmeasured_reserve"]<=model["cap"]
out={"manifest":m,"roundtrip_exact":True,"base_evidence_bytes":base,"base_files":{x.name:x.stat().st_size for x in (a.out/"aggregate").iterdir() if x.is_file()},"projection":model,"historical_capture":spec,"gate":gate(r,base+m["bytes"]),"births":common_births(r["birth_rows"])}
(a.out/"benchmark.json").write_text(json.dumps(out,indent=2)+"\n")
print(json.dumps(out,indent=2))
