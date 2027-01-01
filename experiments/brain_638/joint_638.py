"""Offline concurrency harness. Inherited cohort is unchanged; no market transport."""
import gzip, json, hashlib, multiprocessing as mp, os, stat, sys, threading, time
from pathlib import Path
from unittest.mock import patch
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"brain_637"))
import joint
from joint import Budget, Capacity, Observer, readonly_exit, convert_receipt, fixture_body, serialize
from muse_cohort import run as exit_cohort
from observer import verify_rotations
from paper_exit import PaperExit, TransactionalPaperExit
FREEZE_SHA="678081bd5bd0124bc34fc5e229b8ac9bbff70ffebc4fba0c3abd9c34ad476c59"
def freeze():
    data=(HERE/"muse_638_freeze.json").read_bytes()
    if hashlib.sha256(data).hexdigest()!=FREEZE_SHA: raise ValueError("638 freeze changed")
    f=json.loads(data)
    if joint.sha((HERE.parent/"brain_637/muse_637_freeze.json").read_bytes())!=f["parent_freeze_sha256"]: raise ValueError("637 freeze changed")
    joint.freeze()
    return f

def physical_tree(root):
    """Visible allocated blocks, including directories; races are counted, not hidden."""
    root=Path(root)
    if not root.exists(): return {"logical":0,"allocated":0,"races":0}
    logical=allocated=races=0
    for p in [root,*root.rglob("*")]:
        try: s=p.lstat()
        except FileNotFoundError:
            races+=1; continue
        if stat.S_ISDIR(s.st_mode): pass
        elif stat.S_ISREG(s.st_mode) and s.st_nlink==1: logical+=s.st_size
        else: raise ValueError("unsafe physical evidence path")
        allocated+=s.st_blocks*512
    return {"logical":logical,"allocated":allocated,"races":races}

def scan(root, caps, hour):
    root=Path(root)
    if root.is_symlink(): raise ValueError("unsafe root")
    if set(p.name for p in root.iterdir())-set(caps): raise ValueError("unexpected evidence")
    sections={k:physical_tree(root/k) for k in caps}
    total=physical_tree(root)
    for k,d in sections.items():
        if max(d["logical"],d["allocated"])>caps[k]: raise Capacity(k+" physical/logical sample above cap")
    if max(total["logical"],total["allocated"])>hour: raise Capacity("physical/logical total above cap")
    return {"sections":sections,"total":total}

class GuardedBudget(Budget):
    """Conservative admission for controlled metadata/EUR writes, not a kernel quota.
    Observer and SQLite still have independent caps and sampled monitoring.
    """
    def write(self,section,filename,row):
        body=serialize(row)
        disk=scan(self.root,self.caps,self.f["hour_bytes"])
        if section not in self.caps:
            raise ValueError("invalid section")
        block=os.statvfs(self.root).f_frsize
        # Round file data up and reserve one directory block for the atomic temp name.
        rounded=((len(body)+block-1)//block+1)*block
        for d,cap in ((disk["sections"][section],self.caps[section]),
                      (disk["total"],self.f["hour_bytes"])):
            if max(d["logical"]+len(body),d["allocated"]+rounded)>cap:
                raise Capacity("physical reservation refused before write")
        super().write(section,filename,row)
        scan(self.root,self.caps,self.f["hour_bytes"])

class Monitor:
    def __init__(self,root,caps,hour):
        self.root,self.caps,self.hour=root,caps,hour
        self.stop=threading.Event(); self.error=None; self.samples=0; self.races=0
        self.peak={"logical":0,"allocated":0}; self.peaks={k:{"logical":0,"allocated":0} for k in caps}
    def sample(self):
        r=scan(self.root,self.caps,self.hour); self.samples+=1
        self.races+=r["total"]["races"]+sum(x["races"] for x in r["sections"].values())
        for key in self.peak:
            self.peak[key]=max(self.peak[key],r["total"][key])
            for sec in self.peaks:self.peaks[sec][key]=max(self.peaks[sec][key],r["sections"][sec][key])
        return r
    def loop(self):
        while not self.stop.is_set():
            try:self.sample()
            except Exception as e:self.error=e; return
            self.stop.wait(.005)
    def check(self):
        if self.error: raise self.error
    def finish(self):
        self.stop.set(); self.thread.join(); self.check(); return self.sample()
    def start(self):
        self.thread=threading.Thread(target=self.loop,daemon=True); self.thread.start()

def _worker(out, conn):
    import socket
    original=PaperExit.fixture_mark
    first=True
    def mark(self,*a,**kw):
        nonlocal first
        r=original(self,*a,**kw)
        if first:
            first=False
            conn.send(("persisted_first_stop", time.monotonic_ns(),os.getpid()))
            if not conn.poll(10) or conn.recv()!="observer_frame_written": raise RuntimeError("observer handshake failed")
            conn.send(("resumed",time.monotonic_ns(),os.getpid()))
        return r
    try:
        with patch.object(PaperExit,"fixture_mark",mark),patch.object(socket.socket,"connect",side_effect=AssertionError("network forbidden")),patch.object(socket.socket,"connect_ex",side_effect=AssertionError("network forbidden")):
            exit_cohort(out,transactional=True)
        conn.send(("complete",time.monotonic_ns(),os.getpid()))
    except BaseException as e:
        conn.send(("error",str(e),os.getpid())); raise
    finally:conn.close()

def receive(conn, expected, timeout=15):
    if not conn.poll(timeout): raise TimeoutError(expected)
    r=conn.recv()
    if r[0]!=expected: raise RuntimeError(str(r))
    return r

def audit_concurrency(root):
    root=Path(root); f=freeze()
    proof=json.loads((root/"metadata/concurrency.json").read_bytes())
    times=[proof[k] for k in ("first_stop_persisted_ns","observer_frame_start_ns","observer_frame_end_ns","exit_resumed_ns","exit_completed_ns")]
    if (any(type(t) is not int or t<0 for t in times) or times!=sorted(times)
        or proof["observer_pid"]==proof["exit_pid"] or proof["frames_during_worker"]<1
        or proof["synthetic"] is not True or proof["kernel_hard_quota_verified"] is not False
        or proof["physical_peak_proven"] is not False):
        raise ValueError("invalid fixture concurrency proof")
    summary=json.loads((root/"observer/summary.json").read_bytes())
    manifest=summary["journal_manifest"]
    verify_rotations(root/"observer",manifest)
    found=0
    for part in manifest:
        with gzip.open(root/"observer"/part["file"],"rt") as stream:
            for line in stream:
                row=json.loads(line)
                if (row["kind"]=="birth_observation" and row["data"]["event"]["signature"]=="fixture-during-stop"):
                    found+=1
    if found!=1: raise ValueError("missing or duplicate handshake observation")
    result=joint.audit_joint(root)
    from cohort_recovery import validate_complete
    validate_complete(root,json.loads((root/"metadata/report.json").read_bytes()))
    db=readonly_exit(root/"exits/shadow.sqlite")
    try:
        # Same immutable snapshot and inherited receipt checks, no recovery writes.
        attempts=TransactionalPaperExit.audit_attempts(db)
        expected={f"fixture:muse636-{i:02d}":("CENSORED" if i==24 else "RECEIPTED") for i in range(1,31)}
        if attempts!=expected:raise ValueError("transactional cohort attempts mismatch")
    finally:db.close()
    disk=scan(root,joint.freeze()["allocations"],f["storage"]["hour_bytes"])
    return {"fixture_overlap":True,"handshake_observations":found,"physical_final_sample":disk,
            "fixture_conversions":result["verified_fixture_conversions"],"kernel_hard_quota_verified":False,
            "live_gate":False}

def run(root):
    f=freeze(); b=GuardedBudget(root); root=b.root
    mon=Monitor(root,b.caps,f["storage"]["hour_bytes"]); mon.start()
    p=None; conn=None
    try:
        c=Observer(root/"observer",0,3600,cap=b.caps["observer"])
        c.frame("solana",1,{"id":1,"result":7})
        c.frame("portal",1,{"message":"successfully subscribed"})
        ctx=mp.get_context("spawn")
        conn,child=ctx.Pipe()
        p=ctx.Process(target=_worker,args=(root/"exits",child)); p.start();child.close()
        first=receive(conn,"persisted_first_stop")
        start=time.monotonic_ns()
        c.frame("portal",303,{"txType":"create","mint":"fixture-mint","signature":"fixture-during-stop"})
        frame=time.monotonic_ns()
        conn.send("observer_frame_written")
        resumed=receive(conn,"resumed")
        # Additional observations while the exit worker progresses.
        frames=1; deadline=time.monotonic()+15
        while not conn.poll(.002):
            if time.monotonic()>deadline or not p.is_alive():raise TimeoutError("exit worker completion")
            mon.check()
            if frames<100:
                c.frame("portal",303+frames,{"txType":"create","mint":f"fixture-{frames}","signature":f"fixture-{frames}"})
                frames+=1
        completed=receive(conn,"complete");p.join(15)
        if p.exitcode!=0 or not first[1]<=start<=frame<=resumed[1]<=completed[1]: raise RuntimeError("concurrency proof invalid")
        c.disconnect("solana",500,"fixture gap");c.disconnect("portal",500,"fixture gap")
        obs=c.report("synthetic","fixture_concurrent_not_live")
        exits=json.loads((root/"exits/report.json").read_bytes())["cohort"]
        db=readonly_exit(root/"exits/shadow.sqlite")
        counts={"converted_fixture":0,"censored":0}; gaps=0
        try:
            for row in exits["rows"]:
                receipts=db.audit_receipts(row["position"])
                gaps+=int(db._load(row["position"]).gap_detected)
                if len(receipts)!=1:
                    fx={"position":row["position"],"status":"CENSORED","reason":"NO_UNIQUE_RECEIPT","net_eur":None,"realized_eur":None}
                else:
                    receipt=receipts[0];t=receipt["received"]
                    fx=convert_receipt(receipt,lambda url:fixture_body(t-1),lambda:t)
                b.write("eur",row["position"].split(":")[1]+".json",fx)
                counts["converted_fixture" if fx["status"]=="FIXTURE_EUR_INDICATIVE" else "censored"]+=1
                mon.check()
        finally:db.close()
        final_scan=mon.finish()
        b.write("metadata","concurrency.json",{"observer_pid":os.getpid(),"exit_pid":first[2],"first_stop_persisted_ns":first[1],"observer_frame_start_ns":start,"observer_frame_end_ns":frame,"exit_resumed_ns":resumed[1],"exit_completed_ns":completed[1],"frames_during_worker":frames,"synthetic":True,"sampled_peaks":mon.peak,"section_peaks":mon.peaks,"samples":mon.samples,"scan_races":mon.races,"pre_report_disk":final_scan,"kernel_hard_quota_verified":False,"physical_peak_proven":False})
        used=b.check()
        r={"paper_only":True,"euros":0,"entries":0,"realized_eur":None,"origin":"FIXTURE_ONLY","allocations":b.caps,"used_bytes":used,"total_bytes":sum(used.values()),"projected_24h_bytes":24*sum(used.values()),"observer_gate":obs["gate"]["gate_pass"],"cohort_denominator":exits["denominator"],"persisted_stops":exits["persisted_stops"],"final_stop_gaps":gaps,"structural_routes":exits["fixture_structural"],"real_routes":0,"eur":counts,"legacy_accredited":0,"live_gate":False,"promotion":False,"status":"FIXTURE_COMPLETE_NOT_LIVE"}
        old=used["metadata"]
        for _ in range(20):
            n=len(serialize(r));r["used_bytes"]["metadata"]=old+n
            total=sum(r["used_bytes"].values());r.update(total_bytes=total,projected_24h_bytes=total*24)
            if len(serialize(r))==n:break
        else:raise Capacity("unstable report size")
        b.write("metadata","report.json",r)
        scan(root,b.caps,f["storage"]["hour_bytes"])
        audit_concurrency(root)
        return r
    except BaseException as e:
        if p and p.is_alive():p.terminate();p.join(5)
        mon.stop.set();mon.thread.join()
        try:b.write("metadata","failure.json",{"status":"CENSORED","error":str(e)[:200],"live_gate":False})
        except (OSError,ValueError,Capacity):pass
        raise
    finally:
        if conn:conn.close()

if __name__=="__main__":
    if len(sys.argv)!=2:raise SystemExit("usage: concurrent.py NEW_DIRECTORY")
    print(json.dumps(run(Path(sys.argv[1])),indent=2))
