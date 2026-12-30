"""6.3.3 final Muse protocol: read-only observation, never orders or ledger."""
from __future__ import annotations
import argparse, asyncio, gzip, hashlib, json, math, sqlite3, time
from collections import Counter, defaultdict
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
import sys
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"brain_633"))
from durable import DurableArchive, atomic
from compact import gate as frozen_gate
from capture import SOURCES, canonical
from analyze_capture import PROGRAM, decode, payloads, verify_rows, utc_seconds
from shadow import Collector

CRITERIA = json.loads((HERE.parent/"brain_633"/"muse_denominator_freeze.json").read_text())
FROZEN=json.loads((HERE/"frozen.json").read_text())
SOURCES_NAMES = ("solana", "portal")
UNKNOWN = "unknown"
def sha(p):
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1024*1024), b""): h.update(chunk)
    return h.hexdigest()
def percentiles(items):
    a=sorted(items)
    return {"n":len(a), **{str(p):a[max(0,math.ceil(p*len(a)/100)-1)] if a else None for p in (50,95,99)}}
def sample_offsets(seconds):
    if seconds==3600: return CRITERIA["short_sample_offsets_s"]
    if seconds==86400: return CRITERIA["long_sample_offsets_s"]
    return []
def sample_index(start,t,offsets):
    return next((i for i,o in enumerate(offsets) if start+o<=t<start+o+60),None)

class Rotating:
    """Compressed, hour-indexed chain. A hard cap censors; no silent dropping."""
    def __init__(self, path, start, cap, prefix):
        self.path,self.start,self.cap,self.prefix=path,start,cap,prefix
        self.seq=0; self.tail="0"*64; self.f=None; self.raw=None
        self.hour=None; self.parts=[]; self.size=0
    def write(self,kind,data):
        t=data.get("t",self.start)
        h=max(0,int((t-self.start)//3600))
        if self.hour is None or h>self.hour:
            self.close()
            self.hour=h
            p=self.path/f"{self.prefix}-{h:03}.jsonl.gz"
            self.raw=p.open("xb"); self.f=gzip.GzipFile(fileobj=self.raw,mode="wb",mtime=0)
        body=dict(seq=self.seq,prev=self.tail,kind=kind,data=data)
        digest=hashlib.sha256(canonical(body)).hexdigest()
        line=canonical(dict(body,digest=digest))+b"\n"
        # Conservative bound before write, including gzip framing; stop rather than exceed.
        if self.size+self.raw.tell()+len(line)+65536>self.cap:
            raise OverflowError("evidence cap reached; session censored")
        self.f.write(line)
        if self.seq%128==0:self.f.flush()
        self.seq+=1;self.tail=digest
    def close(self):
        if self.f:
            self.f.close(); p=Path(self.raw.name); self.raw.close()
            n=p.stat().st_size; self.size+=n
            self.parts.append({"file":p.name,"bytes":n,"sha256":sha(p),"chain_tail":self.tail})
            self.f=self.raw=None
    def current_bytes(self):
        return self.size+(self.raw.tell() if self.raw else 0)

def verify_rotations(path,parts,check_unique=False):
    prev="0"*64; seq=0; keys=set(); duplicates=0
    for part in parts:
        p=path/part["file"]
        if sha(p)!=part["sha256"] or p.stat().st_size!=part["bytes"]: raise ValueError("manifest mismatch")
        with gzip.open(p,"rt") as f:
            for line in f:
                r=json.loads(line); digest=r.pop("digest")
                if r["prev"]!=prev or r["seq"]!=seq or hashlib.sha256(canonical(r)).hexdigest()!=digest:
                    raise ValueError("hash chain mismatch")
                if check_unique:
                    d=r["data"]; kind=r["kind"]; key=None
                    if kind=="birth_observation":
                        e=d["event"];key=(kind,d["source"],e["signature"],e["mint"])
                    elif kind=="trade_minute":key=(kind,d["minute"],d["mint"],d["quote_status"],d["quote_mint"])
                    elif kind=="minute_counters":key=(kind,d["minute"],d["source"])
                    elif kind=="other_event":
                        e=d["event"];key=(kind,d["source"],e["signature"],e.get("log_index"))
                    if key is not None:
                        if key in keys:duplicates+=1
                        keys.add(key)
                prev=digest;seq+=1
        if prev!=part["chain_tail"]: raise ValueError("chain tail mismatch")
    return (seq,duplicates) if check_unique else seq

class Observer(Collector):
    def __init__(self,out,start,end,cap=None):
        duration=round(end-start)
        if duration>3600: raise ValueError("24h blocked")
        self.cap= min(cap or FROZEN["max_hour_projection_bytes"],FROZEN["max_hour_projection_bytes"])
        super().__init__(out,start,end,segment=1024**2,total=self.cap)
        self.journal=Rotating(out,start,self.cap*15//100,"journal")
        self.raw=DurableArchive(out,self.cap*30//100)
        # reserve a third for keys, reconciliation, and metadata; enforce actual total at finish
        self.db.execute(f"PRAGMA max_page_count={max(1,self.cap*12//100//4096)}")
        self.offsets=sample_offsets(duration)
        self.counters=defaultdict(Counter);self.aggregate={};self.active_minute=None
        self.birth_meta={};self.latencies=defaultdict(list);self.signature_count=0;self.repeated_signature_count=0;self.signature_identity_count=0
        self.db.execute("CREATE TABLE signatures (k BLOB PRIMARY KEY) WITHOUT ROWID")
        self.db.commit()
        self.sample_sigs=defaultdict(dict);self.anchors={};self.gap_causes={s:[(start,"initial_not_subscribed")] for s in SOURCES_NAMES}
        self.disconnections={s:[] for s in SOURCES_NAMES};self.previous_stats=Counter();self.frames=Counter()
    def ack(self,s,t):
        super().ack(s,t)
        self.last[s]=t
    def disconnect(self,s,t,reason):
        super().disconnect(s,t,reason)
        self.gap_causes[s].append((max(t,self.start),str(reason)))
        self.disconnections[s].append({"start":max(t,self.start),"reason":str(reason)})
    def record(self,kind,**data):
        self.journal.write(kind,data)
    def minute(self,t):return max(0,int((t-self.start)//60))
    def flush_minute(self,minute):
        for key,row in sorted(list(self.aggregate.items())):
            if key[0]!=minute:continue
            _,mint,status,quote=key
            self.record("trade_minute",t=self.start+minute*60,minute=minute,mint=mint,quote_status=status,quote_mint=quote,**row)
            del self.aggregate[key]
        for (m,s),counts in list(self.counters.items()):
            if m==minute:
                self.record("minute_counters",t=self.start+minute*60,source=s,minute=m,counts=dict(counts))
                del self.counters[(m,s)]
    def event(self,s,e,t):
        key=(s,e["signature"],e["mint"]) if s=="portal" else (s,e["signature"],e["log_index"])
        if not self.unique(key):
            self.stats["duplicate_event"]+=1;return
        self.stats[s+"_"+e["kind"]]+=1
        status=e.get("quote_asset_status",UNKNOWN)
        self.stats["quote_"+status]+=1
        if type(e.get("source_ts_unix")) is int:
            lag=t-e["source_ts_unix"]
            if 0<=lag<86400:self.latencies[s].append(lag)
            else:self.stats[s+"_timestamp_censored"]+=1
        if e["kind"] in ("create","create_notice"):
            k=(e["mint"],e["signature"])
            self.births.setdefault(k,{}).setdefault(s,t)
            self.birth_meta.setdefault(k,{})[s]=e
            self.record("birth_observation",source=s,t=t,event=e)
        elif e["kind"]=="trade":
            k=(self.minute(t),e["mint"],status,e.get("quote_mint") or UNKNOWN)
            row=self.aggregate.setdefault(k,{"buys":0,"sells":0,"quote_volume_raw":0,"quote_volume_unknown":0})
            row["buys" if e["is_buy"] else "sells"]+=1
            q=e.get("quote_amount")
            if status in ("native_sol_consistent","other_quote_mint") and type(q) is int and q>=0:row["quote_volume_raw"]+=q
            else:row["quote_volume_unknown"]+=1
            self.stats["trade_events_aggregated"]+=1
        else:self.record("other_event",source=s,t=t,event=e)
    def frame(self,s,t,x):
        if not self.start<=t<self.end:
            self.stats[s+"_outside_requested_window"]+=1;return
        m=self.minute(t)
        if self.active_minute is None:self.active_minute=m
        if m>self.active_minute:
            self.db.commit()
            for i in range(self.active_minute,m):self.flush_minute(i)
            self.active_minute=m
        self.frames[s]+=1
        self.stats[s+"_frame_bytes"]+=len(canonical(x))
        i=sample_index(self.start,t,self.offsets)
        if i is None and self.raw.rows:self.raw.flush()
        if i is not None:self.raw.write("raw_frame",{"source":s,"t":t,"sample":i,"frame":x})
        if s=="solana" and isinstance(x,dict) and x.get("method")=="logsNotification":
            try:
                r=x["params"]["result"]; sig=r["value"]["signature"]; slot=r["context"]["slot"]
                if not isinstance(sig,str) or type(slot) is not int:raise ValueError()
                # Track exact sample signatures (including failed), not just decoded trades.
                self.signature_count+=1
                digest=hashlib.sha256(sig.encode()).digest()
                if self.db.execute("INSERT OR IGNORE INTO signatures VALUES (?)",(digest,)).rowcount==0:self.repeated_signature_count+=1
                else:self.signature_identity_count+=1
                if i is not None:self.sample_sigs[i][sig]=slot
                for j,o in enumerate(self.offsets):
                    b=self.start+o
                    a=self.anchors.setdefault(j,{})
                    if t<b and ("before_start" not in a or slot>a["before_start"]["slot"]):a["before_start"]={"signature":sig,"slot":slot}
                    if t>=b+60 and ("end_slot" not in a or slot>=a["end_slot"]) and ("after_end" not in a or slot<a["after_end"]["slot"]):a["after_end"]={"signature":sig,"slot":slot}
            except (KeyError,TypeError,ValueError):pass
        old=self.stats.copy()
        super().frame(s,t,x)
        delta=self.stats-old
        self.counters[(m,s)].update(delta)
    def report(self,origin,reason,rpc=None,archived=None):
        for s in SOURCES_NAMES:
            if s in self.opened:self.disconnect(s,min(self.end,self.last.get(s,self.start)),reason)
        for m in sorted(set(k[0] for k in self.aggregate)|set(k[0] for k in self.counters)):self.flush_minute(m)
        self.journal.close();self.raw.close();self.db.commit();self.db.close()
        common=sorted((max(a,c),min(b,d)) for a,b in self.windows["solana"] for c,d in self.windows["portal"] if max(a,c)<min(b,d))
        duration=self.end-self.start
        gaps={};uptime={}
        for s in SOURCES_NAMES:
            cursor=self.start;gaps[s]=[]
            for a,b in sorted(self.windows[s])+[(self.end,self.end)]:
                if a>cursor:
                    causes=[reason for t,reason in self.gap_causes[s] if cursor-1e-6<=t<a]
                    gaps[s].append({"start":cursor,"end":a,"causes":causes or ["UNEXPLAINED"],"censored":True})
                cursor=max(cursor,b)
            uptime[s]=sum(b-a for a,b in self.windows[s])/duration
        reconciliation=[]
        archived=archived or {}
        inside=lambda v:{s for s,t in v.items() if any(a<=t<b for a,b in common)}
        concordant=[k for k,v in self.births.items() if len(inside(v))==2]
        sample=set(sorted(concordant,key=lambda k:hashlib.sha256((CRITERIA["concordant_sample"]["seed"]+"|".join(k)).encode()).hexdigest())[:10])
        for k,times in sorted(self.births.items()):
            mint,sig=k
            selected=len(inside(times))==1 or k in sample
            # Archive crosscheck has only summarized evidence: not a fresh RPC call.
            evidence=rpc.birth(mint,sig,self.start,self.end) if selected and rpc else archived.get(sig,{"status":"not_checked"})
            if isinstance(evidence,dict) and evidence.get("mint") not in (None,mint):evidence={"status":"mint_mismatch"}
            if len(times)==2:
                ts=self.birth_meta[k].get("solana",{}).get("source_ts_unix")
                if type(ts) is int and 0<=times["portal"]-ts<86400:self.latencies["portal"].append(times["portal"]-ts)
            reconciliation.append({"mint":mint,"signature":sig,"receipts":times,"classification":"both" if len(times)==2 else next(iter(times))+"_only",
                "common_transport_receipts":{s:any(a<=t<b for a,b in common) for s,t in times.items()},
                "selected_rpc":selected,"rpc":evidence,"delay_s":times["solana"]-times["portal"] if len(times)==2 else None})
        discord=[x for x in reconciliation if x["classification"]!="both"]
        resolved=[x for x in discord if x["rpc"].get("status") in ("confirmed","failed","outside_window")]
        checked=[x for x in reconciliation if x["selected_rpc"] and x["rpc"].get("status")=="confirmed"]
        checked_concordant=[x for x in checked if x["classification"]=="both"]
        trade_samples=[]
        for i,o in enumerate(self.offsets):
            a=self.anchors.get(i,{})
            result=rpc.history(a,self.sample_sigs.get(i,{})) if rpc else {"status":"censored_no_rpc"}
            trade_samples.append({"offset":o,"duration":60,"anchors":a,"seen_receipt_signatures":len(self.sample_sigs.get(i,{})),**result})
        rpc_manifest=None
        if rpc and rpc.evidence:
            p=self.out/"rpc_evidence.json.gz"
            with gzip.GzipFile(filename=str(p),mode="wb",mtime=0) as f:f.write(canonical(rpc.evidence))
            rpc_manifest={"file":p.name,"sha256":sha(p),"bytes":p.stat().st_size,"calls":rpc.calls}
        report={"version":"6.3.3","rpc_manifest":rpc_manifest,"origin":origin,"reason":reason,"start":self.start,"end":self.end,"duration_s":duration,
          "source_windows":self.windows,"uptime":uptime,"common_windows":common,"gaps":gaps,
          "unexplained_gaps":sum("UNEXPLAINED" in g["causes"] for gs in gaps.values() for g in gs),
          "max_gap_s":max((g["end"]-g["start"] for gs in gaps.values() for g in gs),default=0),
          "birth_union":len(reconciliation),"birth_rows":reconciliation,"discordances":len(discord),"discordances_resolved":len(resolved),
          "concordant_rpc_sample":len(sample),"confirmed_selected_rpc":len(checked),"confirmed_concordant_rpc":len(checked_concordant),
          "birth_denominator":"observed union, not all market","market_coverage_proven":False,
          "sample_trade_history":trade_samples,"sample_aggregate":aggregate_samples(trade_samples),
          "latencies_s":{s:percentiles(self.latencies[s]) for s in SOURCES_NAMES},
          "portal_latency_note":"Only paired Solana timestamp; missing/censored for unpaired notices",
          "solana_minus_portal_s":percentiles([r["delay_s"] for r in reconciliation if r["delay_s"] is not None]),
          "frames":dict(self.frames),"stats":dict(self.stats),
          "frames_per_s":{s:self.frames[s]/duration for s in SOURCES_NAMES},
          "journal_manifest":self.journal.parts,"raw_sample_manifest":self.raw.parts,
          "entry_authorized":False,"verified_fills":0,"cost_eur":0}
        report["duplicate_notification_fraction"]=self.stats["duplicate_notification"]/max(1,self.frames["solana"]-self.stats["pre_ack"]-1)
        report["signature_notifications"]=self.signature_count
        report["signature_identity_disk_count"]=self.signature_identity_count
        report["unique_signatures"]=self.signature_count-self.repeated_signature_count
        report["repeated_signature_notifications"]=self.repeated_signature_count
        report["journal_rows_verified"],report["final_journal_duplicates"]=verify_rotations(self.out,self.journal.parts,check_unique=True)
        archive=DurableArchive.inspect(self.out)
        report["raw_rows_verified"]=archive["rows"] if archive["complete"] else 0
        delays=[abs(r["delay_s"]) for r in reconciliation if r["delay_s"] is not None and all(r["common_transport_receipts"].get(s) for s in SOURCES_NAMES)]
        report["finalized_delay"]={"n":len(delays),"max_s":max(delays) if delays else 0}
        report["version"]="6.3.5"
        summary=self.out/"summary.json"
        report["evidence_bytes_without_summary"]=sum(p.stat().st_size for p in self.out.iterdir() if p.is_file())
        # Fixed-point exact size including summary itself.
        report["evidence_bytes"]=report["evidence_bytes_without_summary"]
        for _ in range(20):
            report["projected_24h_bytes"]=math.ceil(report["evidence_bytes"]*86400/duration)
            report["gate"]=frozen_gate(report,report["evidence_bytes"],legacy_passed=0)
            body=json.dumps(report,indent=2,sort_keys=True,allow_nan=False)+"\n"
            total=report["evidence_bytes_without_summary"]+len(body.encode())
            if total==report["evidence_bytes"]:break
            report["evidence_bytes"]=total
        if report["evidence_bytes"]!=report["evidence_bytes_without_summary"]+len(body.encode()) or total>self.cap:
            raise OverflowError("total evidence cap or unstable size")
        atomic(summary,body.encode())
        return report

def aggregate_samples(samples):
    valid=[r for r in samples if r.get("status")=="complete"]
    n=sum(r["matched"] for r in valid);d=sum(r["historical_signatures"] for r in valid)
    return {"valid":len(valid),"planned":len(samples),"matched":n,"denominator":d,"ratio":n/d if d else None}
class RPC:
    """Single fixed free provider. No retry on 429; method allowlist."""
    def __init__(self,transport=None,evidence_cap=8*1024**2):
        self.transport=transport or self._http;self.blocked=False;self.calls=0;self.last=0;self.evidence=[];self.evidence_cap=evidence_cap;self.evidence_bytes=0;self.capacity_censored=False
    def _http(self,method,params):
        req=Request(CRITERIA["rpc"]["provider"],data=canonical({"jsonrpc":"2.0","id":1,"method":method,"params":params}),headers={"Content-Type":"application/json"})
        with urlopen(req,timeout=8) as r:return json.load(r)
    def call(self,method,params):
        if method not in ("getSlot","getTransaction","getSignaturesForAddress","getAccountInfo","getTokenLargestAccounts"):raise ValueError("not a read method")
        if self.blocked:return {"status":"censored_429"}
        if self.capacity_censored:return {"status":"censored_evidence_capacity"}
        wait=.5-(time.monotonic()-self.last)
        if wait>0:time.sleep(wait)
        self.last=time.monotonic();self.calls+=1
        try:
            r=self.transport(method,params)
            row={"method":method,"params":params,"sha256":hashlib.sha256(canonical(r)).hexdigest()}
            if method=="getSignaturesForAddress" and isinstance(r.get("result"),list):
                row["signature_slots"]=[{"signature":x.get("signature"),"slot":x.get("slot")} for x in r["result"]]
            elif method=="getTransaction":
                # record raw transaction response for independent birth log verification
                row["response"]=r
            else:row["response"]=r
            n=len(canonical(row))
            if self.evidence_bytes+n>self.evidence_cap:
                self.capacity_censored=True
                return {"status":"censored_evidence_capacity"}
            self.evidence.append(row);self.evidence_bytes+=n
            if r.get("error"):
                e=r["error"]; status="censored_version" if e.get("code")==-32015 else "censored_rpc_error"
                return {"status":status,"error":e}
            return {"status":"ok","result":r.get("result")}
        except HTTPError as e:
            if e.code==429:self.blocked=True
            return {"status":"censored_429" if e.code==429 else "censored_http","code":e.code}
        except (URLError,OSError,TimeoutError,ValueError) as e:return {"status":"censored_transport","detail":str(e)[:250]}
    def birth(self,mint,sig,start,end):
        if self.calls>=CRITERIA["rpc"]["max_calls_birth"]:return {"status":"censored_budget"}
        r=self.call("getTransaction",[sig,{"encoding":"json","commitment":"finalized","maxSupportedTransactionVersion":0}])
        if r["status"]!="ok":return r
        x=r["result"]
        if not isinstance(x,dict):return {"status":"censored_missing"}
        meta=x.get("meta") or {}; bt=x.get("blockTime")
        if type(bt) is not int:return {"status":"censored_timestamp"}
        if not start<=bt<end:return {"status":"outside_window","blockTime":bt}
        if meta.get("err") is not None:return {"status":"failed","blockTime":bt}
        try:
            matched=any(e and e["kind"]=="create" and e["mint"]==mint for _,p in payloads(meta["logMessages"]) for e in [decode(p)])
        except (ValueError,TypeError,KeyError):return {"status":"censored_decode"}
        return {"status":"confirmed" if matched else "censored_no_matching_create","blockTime":bt,"mint":mint}
    def history(self,anchors,observed):
        a,b=anchors.get("before_start"),anchors.get("after_end")
        if not a or not b or a["slot"]>=b["slot"]:return {"status":"censored_missing_boundaries"}
        if not anchors.get("slot_boundary_verified") or a["slot"]>anchors["start_slot"] or b["slot"]<anchors["end_slot"]:
            return {"status":"censored_unverified_slot_boundaries","note":"receipt-based signature anchors are not exact sample start/end slot measurements"}
        # Exact sampled finalized slots; edge slots excluded conservatively.
        lo,hi=anchors["start_slot"],anchors["end_slot"]
        if lo>=hi:return {"status":"censored_invalid_slot_range"}
        seen=set();before=b["signature"]
        for _ in range(CRITERIA["rpc"]["max_calls_per_sample"]):
            r=self.call("getSignaturesForAddress",[PROGRAM,{"commitment":"finalized","limit":1000,"before":before,"until":a["signature"]}])
            if r["status"]!="ok":return r
            page=r.get("result")
            if not isinstance(page,list):return {"status":"censored_bad_page"}
            if not page or len(page)<1000:
                for x in page:
                    if lo<x["slot"]<hi:seen.add(x["signature"])
                if not seen:return {"status":"censored_empty_denominator"}
                observed_inside={sig for sig,slot in observed.items() if lo<slot<hi}
                # An observed signature absent historically means the denominator cannot be trusted.
                if observed_inside-seen:return {"status":"censored_inconsistent_history","unexpected":len(observed_inside-seen)}
                m=len(observed_inside&seen)
                return {"status":"complete","historical_signatures":len(seen),"matched":m,"ratio":m/len(seen),"slot_start_excluded":lo,"slot_end_excluded":hi,
                        "method_independent_not_provider":True,"note":"strict interior slots, signature denominator, not decoded trades"}
            for x in page:
                if lo<x["slot"]<hi:seen.add(x["signature"])
            nxt=page[-1]["signature"]
            if before==nxt:return {"status":"censored_pagination_stalled"}
            before=nxt
        return {"status":"censored_budget"}

def replay(directory,out,archived_path=None):
    spec=json.loads((directory/"capture_summary.json").read_text())
    rows={}
    for s in SOURCES_NAMES:
        p=directory/(s+".jsonl");expected=next(r for r in spec if r["source"]==s)
        if sha(p)!=expected["sha256"]:raise ValueError("original capture hash mismatch")
        rows[s]=list(verify_rows(p))
    start=min(utc_seconds(r[0]["utc"]) for r in rows.values())
    end=start+max(r["duration_requested_s"] for r in spec)
    c=Observer(out,start,end)
    for t,s,r in sorted((utc_seconds(r["utc"]),s,r) for s,rr in rows.items() for r in rr):
        if t>=end:continue
        if r["kind"]=="frame":
            if s not in c.opened and c.stats[s+"_acked"] and r["data"].get("id")!=1:c.ack(s,t)
            c.frame(s,t,r["data"])
            if s in c.opened:c.stats[s+"_acked"]=1
        elif r["kind"]=="no_frame_timeout":c.disconnect(s,max(start,t-r["data"].get("seconds",5)),"archived_no_frame_timeout")
        elif r["kind"] in ("disconnect","end"):c.disconnect(s,t,"archived_"+r["kind"]+":"+str(r["data"].get("reason","unknown")))
    archived={}
    if archived_path:
        for row in json.loads(archived_path.read_text()):
            if row.get("method")=="getTransaction":
                status="archived_confirmed" if row.get("matched_log_identity") else "censored_version" if "version (1)" in row.get("detail","") else "censored_archived_error"
                archived[row["signature"]]={**row,"status":status,"fresh_rpc":False}
    return c.report("historical_6.3.2","original_short_unequal_windows",archived=archived)

async def live(out,seconds,preflight=False):
    import websockets
    start=time.time(); base=time.monotonic(); deadline=base+seconds
    clock=lambda:start+time.monotonic()-base
    c=Observer(out,start,start+seconds)
    reason="duration"
    async def run_source(s):
        spec=SOURCES[s]; delay=1
        while time.monotonic()<deadline:
            try:
                async with websockets.connect(spec["url"],open_timeout=min(8,max(.1,deadline-time.monotonic())),close_timeout=1,max_queue=64,max_size=1024**2) as ws:
                    await ws.send(json.dumps(spec["request"]))
                    queue=asyncio.Queue(maxsize=256)
                    for key in ("queue_peak","queue_overflow","queued_unprocessed","queue_lag_max_us","queue_backpressure"):
                        c.stats.setdefault(s+"_"+key,0)
                    async def reader():
                        while time.monotonic()<deadline:
                            try:raw=await asyncio.wait_for(ws.recv(),min(5,max(.01,deadline-time.monotonic())))
                            except asyncio.TimeoutError:
                                if time.monotonic()>=deadline:break
                                raw=None
                            item=(clock(),raw)
                            if queue.full():c.stats[s+"_queue_backpressure"]+=1
                            try:await asyncio.wait_for(queue.put(item),timeout=1)
                            except asyncio.TimeoutError:
                                c.stats[s+"_queue_overflow"]+=1
                                raise ValueError("application queue overflow, interval censored")
                            c.stats[s+"_queue_peak"]=max(c.stats[s+"_queue_peak"],queue.qsize())
                        await queue.put(None)
                    async def consumer():
                        nonlocal delay
                        subscribed=False
                        while True:
                            item=await queue.get()
                            if item is None:return
                            t,raw=item
                            lag=max(0,clock()-t)
                            c.stats[s+"_queue_lag_max_us"]=max(c.stats[s+"_queue_lag_max_us"],int(lag*1e6))
                            if lag>1:
                                c.stats[s+"_queue_overflow"]+=1
                                c.stats[s+"_processing_overflow"]+=1
                                raise ValueError("application queue lag over 1s, interval censored")
                            if raw is None:
                                c.disconnect(s,max(c.last.get(s,start),t-5),"no_frame_timeout")
                                c.stats[s+"_timeouts"]+=1
                                continue
                            try:x=json.loads(raw)
                            except (ValueError,UnicodeError):
                                c.stats[s+"_malformed_json"]+=1;continue
                            if subscribed and s not in c.opened:c.ack(s,t)
                            before=time.monotonic()
                            c.frame(s,t,x);subscribed=subscribed or s in c.opened
                            elapsed=time.monotonic()-before
                            c.stats[s+"_processing_max_us"]=max(c.stats[s+"_processing_max_us"],int(elapsed*1e6))
                            if elapsed>1:
                                c.stats[s+"_queue_overflow"]+=1
                                c.stats[s+"_processing_overflow"]+=1
                                raise ValueError("processing >1s, interval censored")
                            if subscribed:delay=1
                            if c.stats[s+"_frames"]%16==0:await asyncio.sleep(0)
                    workers=[asyncio.create_task(reader()),asyncio.create_task(consumer())]
                    try:await asyncio.gather(*workers)
                    finally:
                        for worker in workers:worker.cancel()
                        await asyncio.gather(*workers,return_exceptions=True)
                        c.stats[s+"_queued_unprocessed"]+=queue.qsize()
            except (OSError,ValueError,asyncio.TimeoutError,websockets.exceptions.WebSocketException) as e:
                c.stats[s+"_reconnects"]+=1
                c.disconnect(s,c.last.get(s,clock()),type(e).__name__+":"+str(e)[:160])
                await asyncio.sleep(min(delay,max(0,deadline-time.monotonic())));delay=min(30,delay*2)
            finally:
                if s in c.opened:c.disconnect(s,c.last.get(s,clock()),"connection_end")
    rpc=RPC(evidence_cap=c.cap//10)
    async def sample_boundaries():
        if preflight:return
        for i,o in enumerate(c.offsets):
            a=c.anchors.setdefault(i,{})
            for label,offset in (("start",o),("end",o+60)):
                await asyncio.sleep(max(0,base+offset-time.monotonic()))
                requested=clock()
                result=await asyncio.to_thread(rpc.call,"getSlot",[{"commitment":"finalized"}])
                received=clock()
                a[label+"_slot_rpc"]={"requested_utc":requested,"received_utc":received,"status":result["status"]}
                if result["status"]=="ok" and type(result["result"]) is int and abs(requested-(start+offset))<=1 and received-requested<=1:
                    a[label+"_slot"]=result["result"]
                    if label=="end" and a.get("after_end",{}).get("slot",-1)<a["end_slot"]:a.pop("after_end",None)
            a["slot_boundary_verified"]="start_slot" in a and "end_slot" in a
    tasks=[asyncio.create_task(run_source(s)) for s in SOURCES_NAMES]+[asyncio.create_task(sample_boundaries())]
    try:await asyncio.gather(*tasks)
    except (OverflowError,sqlite3.Error,OSError) as e:
        reason="capacity_or_storage_failure:"+str(e)
        for t in tasks:t.cancel()
        await asyncio.gather(*tasks,return_exceptions=True)
        # Fail closed: no summary is promoted if journal cannot be completed.
        try:c.journal.close()
        finally:c.db.close()
        atomic(out/"failure.json",canonical({"reason":reason,"gate":{"gate_pass":False},"entry_authorized":False}))
        return {"reason":reason,"gate":{"pass":False}}
    c.stats["backlog_instrumentation_complete"]=all(s+"_queue_peak" in c.stats for s in SOURCES_NAMES)
    try:
        return c.report("connectivity_preflight" if preflight else "live",reason,rpc=rpc)
    except (OverflowError,sqlite3.Error,OSError,ValueError) as e:
        failure={"reason":"censored_report:"+str(e),"gate":{"gate_pass":False},"entry_authorized":False}
        if sum(p.stat().st_size for p in out.iterdir() if p.is_file())+len(canonical(failure))<=c.cap:
            atomic(out/"failure.json",canonical(failure))
        return failure

def main():
    p=argparse.ArgumentParser();p.add_argument("--out",type=Path,required=True)
    g=p.add_mutually_exclusive_group(required=True);g.add_argument("--replay",type=Path);g.add_argument("--seconds",type=int)
    p.add_argument("--authorized-host",action="store_true",help="operator confirms free authorized host; never inferred");p.add_argument("--archive-rpc",type=Path);p.add_argument("--preflight",action="store_true");a=p.parse_args()
    if a.seconds not in (None,3600,86400) and not a.preflight:p.error("Only frozen 1h/24h durations; use --preflight for connectivity")
    if a.seconds is not None and not a.authorized_host:p.error("explicit authorized host required")
    if a.seconds==86400:p.error("24h requires independently audited 1h; not enabled")
    r=replay(a.replay,a.out,a.archive_rpc) if a.replay else asyncio.run(live(a.out,a.seconds,a.preflight))
    print(json.dumps({k:v for k,v in r.items() if k not in ("birth_rows","gaps","source_windows")},indent=2))
if __name__=="__main__":main()
