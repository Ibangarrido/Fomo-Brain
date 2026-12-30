"""Brain 6.3.3: read-only replay and shared-window collector. No execution path."""
from __future__ import annotations
import argparse, asyncio, hashlib, json, sqlite3, time, math, struct
from collections import Counter, OrderedDict
from pathlib import Path
import websockets
from capture import SOURCES, canonical
from analyze_capture import decode, payloads, verify_rows, utc_seconds

S = ("solana", "portal")

class Journal:
    """Rotate without deletion. A hard total cap stops and censors the session."""
    def __init__(self, path, segment=4*1024**2, total=512*1024**2):
        if not 0 < segment <= total:
            raise ValueError("invalid limits")
        self.path, self.segment, self.total = path, segment, total
        self.seq = self.size = self.part_size = self.part = 0
        self.tail = "0"*64
        self.f = None
    def write(self, kind, data):
        body = dict(seq=self.seq, prev=self.tail, kind=kind, data=data)
        digest = hashlib.sha256(canonical(body)).hexdigest()
        line = canonical(dict(body, digest=digest))+b"\n"
        if len(line)>self.segment or self.size+len(line)>self.total:
            raise OverflowError("journal capacity: session censored")
        if self.f is None or self.part_size+len(line)>self.segment:
            self.close()
            self.f = (self.path/f"journal-{self.part:05}.jsonl").open("xb")
            self.part+=1
            self.part_size=0
        self.f.write(line)
        self.size+=len(line); self.part_size+=len(line)
        self.seq+=1; self.tail=digest
    def close(self):
        if self.f:
            self.f.flush()
            import os
            os.fsync(self.f.fileno())
            self.f.close(); self.f=None

class Collector:
    def __init__(self, out, start, end, segment=4*1024**2, total=512*1024**2,
                 cache=100000):
        if not start<end or cache<1: raise ValueError("bad window")
        out.mkdir(parents=True, exist_ok=False)
        self.out, self.start, self.end = out,start,end
        self.journal=Journal(out,segment,total)
        self.db=sqlite3.connect(out/"identity.sqlite")
        self.db.execute("PRAGMA max_page_count=65536") # 256 MiB at 4 KiB
        self.db.execute("CREATE TABLE seen (k BLOB PRIMARY KEY) WITHOUT ROWID")
        self.cache=OrderedDict(); self.cache_cap=cache
        self.stats=Counter()
        self.windows={s:[] for s in S}; self.opened={}
        self.births={}; self.last={}; self.censored=[]
        self.disconnects={s:[] for s in S}; self.latencies={s:[] for s in S}; self.historical_timeouts=[]
    def record(self, kind, **data):
        self.journal.write(kind,data)
    def ack(self,s,t):
        if s in self.opened: return
        self.opened[s]=max(self.start,t)
        self.record("ack",source=s,t=t)
    def disconnect(self,s,t,reason):
        if s in self.opened:
            a=self.opened.pop(s); b=min(t,self.end)
            if a<b:self.windows[s].append((a,b))
        self.disconnects[s].append((t,reason))
        self.record("disconnect",source=s,t=t,reason=reason)
    def unique(self,key):
        h=hashlib.sha256(canonical(key)).digest()
        cur=self.db.execute("INSERT OR IGNORE INTO seen VALUES (?)",(h,))
        return cur.rowcount==1
    def event(self,s,e,t):
        key=(s,e["signature"],e["mint"]) if s=="portal" else (s,e["signature"],e["log_index"])
        if not self.unique(key):
            self.stats["duplicate_event"]+=1
            if s=="portal":self.stats["portal_duplicate_notification"]+=1
            return
        self.stats[s+"_"+e["kind"]]+=1
        if type(e.get("source_ts_unix")) is int:
            lag=t-e["source_ts_unix"]
            if 0<=lag<86400:
                self.latencies[s].append(lag)
                self.stats["max_event_receipt_lag_ms"]=max(self.stats["max_event_receipt_lag_ms"],int(lag*1000))
                self.stats["event_lag_samples"]+=1
                if lag>120:self.stats["event_lag_gt120s"]+=1
        self.stats[s+"_quote_"+e.get("quote_asset_status","unknown")]+=1
        self.record("event",source=s,t=t,event=e)
        if e["kind"] in ("create","create_notice"):
            k=(e["mint"],e["signature"])
            if k not in self.births: self.births[k]={}
            self.births[k].setdefault(s,t)
    def frame(self,s,t,x):
        self.stats[s+"_frames"]+=1
        self.last[s]=t
        if not isinstance(x,dict):
            self.stats["invalid"]+=1;return
        if s=="portal":
            if "successfully subscribed" in str(x.get("message","")).lower(): self.ack(s,t);return
            if x.get("txType")=="create" and all(isinstance(x.get(k),str) and x[k] for k in ("mint","signature")):
                if s not in self.opened: self.stats["pre_ack"]+=1;return
                self.event(s,{"kind":"create_notice","mint":x["mint"],"signature":x["signature"]},t)
            else:self.stats["portal_unrecognized"]+=1
            return
        if x.get("id")==1:
            if type(x.get("result")) is not int:raise ValueError("subscription rejected")
            self.ack(s,t);return
        if x.get("method")!="logsNotification":
            self.stats["solana_unrecognized"]+=1;return
        if s not in self.opened: self.stats["pre_ack"]+=1;return
        try:
            r=x["params"]["result"]; v=r["value"]; sig=v["signature"]; logs=v["logs"];slot=r["context"]["slot"]
            if not isinstance(sig,str) or not isinstance(logs,list) or not all(isinstance(l,str) for l in logs):raise ValueError()
        except (KeyError,TypeError,ValueError):
            self.stats["malformed"]+=1;return
        # Identical payload only: don't discard a corrected/truncated log by signature alone.
        h=hashlib.sha256(canonical([sig,v.get("err"),logs])).digest()
        if h in self.cache:
            self.cache.move_to_end(h); self.stats["duplicate_notification"]+=1;return
        self.cache[h]=None
        if len(self.cache)>self.cache_cap:
            self.cache.popitem(last=False); self.stats["cache_evictions"]+=1
        if v.get("err") is not None:self.stats["failed_tx"]+=1;return
        if any("Log truncated" in l for l in logs):self.stats["truncated"]+=1;return
        try:parts=payloads(logs)
        except ValueError:self.stats["stack_rejected"]+=1;return
        for pos,p in parts:
            try:e=decode(p)
            except (ValueError,TypeError,struct.error):self.stats["decode_error"]+=1;continue
            if e is None:self.stats["unknown_discriminator"]+=1;continue
            e.update(signature=sig,slot=slot,log_index=pos)
            self.event(s,e,t)
    def finish(self,reason,origin):
        for s in S:
            if s in self.opened:
                # only until most recent actual frame / heartbeat, not requested end
                self.disconnect(s,self.last.get(s,self.opened[s]),"end")
        common=sorted((max(a,c),min(b,d)) for a,b in self.windows["solana"] for c,d in self.windows["portal"] if max(a,c)<min(b,d))
        duration=sum(b-a for a,b in common)
        gaps=[]; cursor=self.start
        for a,b in common:
            if a>cursor:gaps.append([cursor,a])
            cursor=max(cursor,b)
        if cursor<self.end:gaps.append([cursor,self.end])
        def inside(t):return any(a<=t<=b for a,b in common)
        matched=Counter(); details=[]
        for (mint,sig),times in sorted(self.births.items()):
            in_window={s for s,t in times.items() if inside(t)}
            status="both" if len(in_window)==2 else next(iter(in_window))+"_only" if in_window else "outside"
            matched[status]+=1
            details.append(dict(mint=mint,signature=sig,receipts=times,status=status,
                finalized_delay_s=round(times["solana"]-times["portal"],6) if len(times)==2 else None))
        def percentile(values, p):
            return sorted(values)[max(0,math.ceil(p*len(values)/100)-1)] if values else None
        def latency(values):
            return dict(n=len(values),median=percentile(values,50),p95=percentile(values,95),p99=percentile(values,99))
        source_gaps={}
        for s in S:
            cur=self.start; spans=[]
            for a,b in self.windows[s]+[(self.end,self.end)]:
                if a>cur:
                    causes=[reason for t,reason in self.disconnects[s] if cur<=t<=a]
                    if cur==self.start and not causes:causes=["initial_no_ack"]
                    spans.append(dict(start=cur,end=a,causes=causes or (["session_end"] if a==self.end and reason=="duration" else []),censored=True))
                cur=max(cur,b)
            source_gaps[s]=spans
        report=dict(version="6.3.3",origin=origin,reason=reason,requested=[self.start,self.end],
            source_windows=self.windows,common_windows=common,common_transport_s=duration,
            common_transport_fraction=duration/(self.end-self.start),
            source_uptime={s:sum(b-a for a,b in self.windows[s])/(self.end-self.start) for s in S},
            source_gaps=source_gaps,historical_timeouts=self.historical_timeouts,latency_by_source={s:latency(self.latencies[s]) for s in S},
            finalized_delay=latency([r["finalized_delay_s"] for r in details if r["status"]=="both" and r["finalized_delay_s"] is not None]),
            gaps=gaps,max_gap_s=max((b-a for a,b in gaps),default=0),
            births=dict(matched),birth_rows=details,independent_denominator=None,
            detection_coverage=None,coverage_proven=False,stats=dict(self.stats),
            journal_bytes=self.journal.size,journal_tail=self.journal.tail,
            strict_entry_authorized=False,verified_fills=0)
        self.journal.close();self.db.commit();self.db.close()
        (self.out/"summary.json").write_text(json.dumps(report,indent=2)+"\n")
        return report

def replay(src,out):
    summary=json.loads((src/"capture_summary.json").read_text())
    rows={}
    for s in S:
        p=src/(s+".jsonl")
        expected=next(r for r in summary if r["source"]==s)
        if hashlib.sha256(p.read_bytes()).hexdigest()!=expected["sha256"]:raise ValueError("capture digest mismatch")
        rows[s]=list(verify_rows(p))
    start=min(utc_seconds(r[0]["utc"]) for r in rows.values())
    end=max(utc_seconds(r[0]["utc"])+next(x["duration_requested_s"] for x in summary if x["source"]==s) for s,r in rows.items())
    c=Collector(out,start,end)
    for t,s,r in sorted((utc_seconds(r["utc"]),s,r) for s,rr in rows.items() for r in rr):
        if r["kind"]=="frame":c.frame(s,t,r["data"])
        elif r["kind"] in ("disconnect","end"):c.disconnect(s,t,r["kind"])
        elif r["kind"]=="no_frame_timeout":
            c.stats[s+"_no_frame_timeout"]+=1
            g=dict(source=s,start=max(start,t-r["data"].get("seconds",5)),end=t,cause="historical_no_frame_timeout",censored=True)
            c.historical_timeouts.append(g);c.record("historical_timeout",**g)
        # Original ACK intervals are historical transport estimates only; timeout intervals separately censored.
    return c.finish("historical replay; source ends unequal","historical_6.3.2")

async def live(out,seconds,max_mib=512):
    start=time.time(); mono_start=time.monotonic(); deadline=mono_start+seconds
    def clock():return start+time.monotonic()-mono_start
    c=Collector(out,start,start+seconds,total=max_mib*1024**2)
    reason="duration"
    async def source(s):
        spec=SOURCES[s]; delay=1
        while time.monotonic()<deadline:
            try:
                async with websockets.connect(spec["url"],open_timeout=min(8,max(.1,deadline-time.monotonic())),
                        close_timeout=1,max_size=1024**2,max_queue=64,ping_interval=None) as ws:
                    await ws.send(json.dumps(spec["request"]))
                    queue=asyncio.Queue(maxsize=256)
                    for k in ("queue_peak","queue_overflow","queued_unprocessed","queue_lag_max_us","queue_backpressure","queue_wait_max_us"):c.stats.setdefault(s+"_"+k,0)
                    async def reader():
                        while time.monotonic()<deadline:
                            try:
                                raw=await asyncio.wait_for(ws.recv(),min(3,max(.01,deadline-time.monotonic())))
                            except asyncio.TimeoutError:
                                if time.monotonic()>=deadline:break
                                c.stats[s+"_no_frame_timeout"]+=1
                                raise ValueError("no_frame_timeout")
                            else:
                                c.stats[s+"_received_bytes"]+=len(raw.encode() if isinstance(raw,str) else raw)
                                item=(clock(),raw)
                            if queue.full():
                                # Bounded backpressure instead of immediately throwing away a burst.
                                c.stats[s+"_queue_backpressure"]+=1
                                waited=time.monotonic()
                                try:
                                    await asyncio.wait_for(queue.put(item),min(1,max(.01,deadline-time.monotonic())))
                                except asyncio.TimeoutError:
                                    c.stats[s+"_queue_overflow"]+=1
                                    c.stats[s+"_dropped_at_enqueue"]+=1
                                    raise ValueError("backlog timeout; interval censored")
                                finally:
                                    c.stats[s+"_queue_wait_max_us"]=max(c.stats[s+"_queue_wait_max_us"],int((time.monotonic()-waited)*1e6))
                            else:queue.put_nowait(item)
                            c.stats[s+"_queue_peak"]=max(c.stats[s+"_queue_peak"],queue.qsize())
                        await queue.put(None)
                    async def consumer():
                        nonlocal delay
                        while True:
                            item=await queue.get()
                            if item is None:return
                            t,raw=item
                            c.stats[s+"_queue_lag_max_us"]=max(c.stats[s+"_queue_lag_max_us"],int(max(0,clock()-t)*1e6))
                            if raw is None:
                                c.last[s]=t;c.stats[s+"_pong"]+=1;continue
                            before=time.monotonic()
                            try:x=json.loads(raw)
                            except (ValueError,UnicodeError):
                                c.stats["malformed_json"]+=1;continue
                            c.frame(s,t,x)
                            elapsed=time.monotonic()-before
                            c.stats["max_processing_us"]=max(c.stats["max_processing_us"],int(elapsed*1e6))
                            if s in c.opened:delay=1
                            if c.stats[s+"_frames"]%512==0:
                                c.db.commit()
                            # Yield to the competing source and receiver; no long CPU monopolies.
                            if c.stats[s+"_frames"]%16==0:await asyncio.sleep(0)
                    workers=[asyncio.create_task(reader()),asyncio.create_task(consumer())]
                    try:
                        await asyncio.gather(*workers)
                    finally:
                        for worker in workers:worker.cancel()
                        await asyncio.gather(*workers,return_exceptions=True)
                        c.stats[s+"_queued_unprocessed"]+=queue.qsize()
            except (OSError,ValueError,asyncio.TimeoutError,websockets.exceptions.WebSocketException) as exc:
                c.stats[s+"_reconnects"]+=1
                c.disconnect(s,c.last.get(s,clock()),f"{type(exc).__name__}: {str(exc)[:160]}")
                await asyncio.sleep(min(delay,max(0,deadline-time.monotonic())))
                delay=min(30,delay*2)
            finally:
                if s in c.opened:c.disconnect(s,c.last.get(s,clock()),"connection_end")
    tasks=[asyncio.create_task(source(s)) for s in S]
    try:
        await asyncio.gather(*tasks)
    except (OverflowError,sqlite3.Error,OSError) as exc:
        reason="capacity_or_storage_failure:"+type(exc).__name__
        for task in tasks:task.cancel()
        await asyncio.gather(*tasks,return_exceptions=True)
        # Journal may be full; close windows without attempting another write.
        for s,a in list(c.opened.items()):
            b=min(c.last.get(s,a),c.end)
            if a<b:c.windows[s].append((a,b))
        c.opened.clear()
    return c.finish(reason,"live_transport_only")

if __name__=="__main__":
    p=argparse.ArgumentParser(); p.add_argument("--out",type=Path,required=True)
    g=p.add_mutually_exclusive_group(required=True);g.add_argument("--replay",type=Path);g.add_argument("--seconds",type=int);p.add_argument("--max-mib",type=int,default=512);p.add_argument("--prior-short",type=Path)
    a=p.parse_args()
    if a.seconds is not None and not 1<=a.seconds<=86400:p.error("seconds 1..86400")
    if not 4<=a.max_mib<=8192:p.error("max-mib 4..8192")
    if a.seconds==86400:
        from muse_gate import audit
        if a.prior_short is None or not audit(a.prior_short,1)["passed"]:p.error("24h blocked: exact 1h Muse gate has not passed")
    r=replay(a.replay,a.out) if a.replay else asyncio.run(live(a.out,a.seconds,a.max_mib))
    print(json.dumps({k:v for k,v in r.items() if k!="birth_rows"},indent=2))
