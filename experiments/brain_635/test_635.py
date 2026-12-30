import os, sys, tempfile, subprocess, unittest, json
from pathlib import Path
from unittest.mock import patch
from decimal import Decimal
from durable import DurableArchive, StopStore, StopMonitor, read_block
from observer import Observer, FROZEN
from compact import gate

class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.p=Path(self.tmp.name)
    def row(self,a,i=0,sample=0):
        a.write("raw_frame",{"source":"portal","t":i,"sample":sample,"frame":{"n":i%2}})
    def test_roundtrip(self):
        a=DurableArchive(self.p,100000,receipts=2)
        for i in range(5):self.row(a,i)
        a.close();self.assertEqual(DurableArchive.inspect(self.p)["rows"],5)
        self.assertTrue(DurableArchive.inspect(self.p)["complete"])
        result=[];prev="0"*64
        for part in a.parts:
            result+=read_block(self.p/part["file"],part,prev);prev=part["sha256"]
        self.assertEqual(result,[("portal",i,{"n":i%2}) for i in range(5)])
    def test_sample_switch(self):
        a=DurableArchive(self.p,100000)
        self.row(a);self.row(a,1,1);self.assertEqual(len(a.parts),1)
        a.close();self.assertEqual(len(a.parts),2)
    def test_cap(self):
        a=DurableArchive(self.p,1000);self.row(a)
        with self.assertRaises(OverflowError):a.close()
        self.assertFalse(DurableArchive.inspect(self.p)["complete"])
    def test_tampering(self):
        a=DurableArchive(self.p,100000);self.row(a);a.close()
        p=self.p/a.parts[0]["file"];p.write_bytes(p.read_bytes()+b"x")
        with self.assertRaises(ValueError):DurableArchive.inspect(self.p)
    def test_uncommitted_orphan(self):
        a=DurableArchive(self.p,100000);self.row(a);a.close()
        (self.p/"sample-999.json.gz.tmp").write_bytes(b"partial")
        self.assertFalse(DurableArchive.inspect(self.p)["complete"])
    def test_reopen_refused(self):
        a=DurableArchive(self.p,100000)
        with self.assertRaises(FileExistsError):DurableArchive(self.p,100000)
    def test_kill_recovers_only_committed_prefix(self):
        code="""from durable import DurableArchive
import os,signal,sys
a=DurableArchive(sys.argv[1],100000)
a.write('raw_frame',{'source':'portal','t':1,'sample':0,'frame':{'x':1}})
a.flush()
a.write('raw_frame',{'source':'portal','t':2,'sample':0,'frame':{'x':2}})
os.kill(os.getpid(),signal.SIGKILL)
"""
        r=subprocess.run([sys.executable,"-c",code,str(self.p)])
        self.assertEqual(r.returncode,-9)
        x=DurableArchive.inspect(self.p)
        self.assertEqual(x["rows"],1);self.assertFalse(x["complete"])
    def test_observer_integrated_samples_and_disk_identity(self):
        c=Observer(self.p/"session",0,3600)
        c.frame("solana",1,{"id":1,"result":7})
        c.frame("portal",1,{"message":"successfully subscribed"})
        raw={"method":"logsNotification","params":{"result":{"context":{"slot":12},"value":{"signature":"test","logs":[],"err":None}}}}
        c.frame("solana",301,raw);c.frame("solana",302,raw)
        c.frame("portal",303,{"txType":"create","mint":"m","signature":"s"})
        c.frame("portal",365,{"message":"heartbeat"})
        self.assertEqual(c.signature_identity_count,1)
        self.assertEqual(c.repeated_signature_count,1)
        self.assertEqual(c.db.execute("SELECT count(*) FROM signatures").fetchone()[0],1)
        r=c.report("synthetic","duration")
        self.assertEqual(r["raw_rows_verified"],3)
        self.assertFalse(r["gate"]["gate_pass"])
        actual=sum(p.stat().st_size for p in c.out.iterdir() if p.is_file())
        self.assertEqual(r["evidence_bytes"], actual)
        self.assertEqual(r["projected_24h_bytes"],actual*24)
    def test_disconnect_reconnect_gap_visible(self):
        c=Observer(self.p/"session",0,3600)
        c.frame("solana",1,{"id":1,"result":7})
        c.frame("portal",1,{"message":"successfully subscribed"})
        c.disconnect("solana",20,"fixture disconnect")
        c.frame("solana",400,{"id":1,"result":8})
        c.frame("portal",400,{"message":"heartbeat"})
        c.disconnect("solana",500,"fixture end")
        c.disconnect("portal",500,"fixture end")
        r=c.report("synthetic","fixture")
        self.assertTrue(any(g["end"]-g["start"]==380 for g in r["gaps"]["solana"]))
        self.assertFalse(r["gate"]["checks"]["gap"])
    def test_rpc_rate_limit_fails_closed(self):
        from observer import RPC
        from urllib.error import HTTPError
        calls=[]
        def transport(method,params):
            calls.append(method);raise HTTPError("https://example.invalid",429,"rate",{},None)
        r=RPC(transport)
        self.assertEqual(r.call("getSlot",[])["status"],"censored_429")
        self.assertEqual(r.birth("m","s",0,1)["status"],"censored_429")
        self.assertEqual(calls,["getSlot"])
        with self.assertRaises(ValueError):r.call("sendTransaction",[])
    def test_actual_common_window_selection(self):
        c=Observer(self.p/"session",0,3600)
        c.ack("solana",1);c.ack("portal",10)
        c.event("solana",{"signature":"A","mint":"M","kind":"create","log_index":1},5)
        c.event("portal",{"signature":"A","mint":"M","kind":"create_notice"},12)
        c.disconnect("solana",30,"end");c.disconnect("portal",30,"end")
        r=c.report("synthetic","fixture")
        row=r["birth_rows"][0]
        self.assertEqual(row["common_transport_receipts"],{"solana":False,"portal":True})
        self.assertTrue(row["selected_rpc"])
        self.assertEqual(r["gate"]["birth_denominator"]["discordant_common"],1)
    def test_live_pipeline_with_fake_websocket_reconnect(self):
        import asyncio, websockets
        from observer import live
        attempts={"solana":0,"portal":0}
        class Socket:
            def __init__(self,source,attempt):
                self.source,self.attempt,self.n=source,attempt,0
            async def __aenter__(self):return self
            async def __aexit__(self,*args):return False
            async def send(self,data):pass
            async def recv(self):
                self.n+=1
                if self.n==1:
                    return json.dumps({"id":1,"result":7} if self.source=="solana"
                        else {"message":"successfully subscribed"})
                if self.n==2:
                    if self.source=="solana" and self.attempt==1:raise OSError("fixture cable cut")
                    return json.dumps({"message":"heartbeat"})
                await asyncio.sleep(10)
        def connect(url,**kwargs):
            source="solana" if "solana" in url else "portal";attempts[source]+=1
            return Socket(source,attempts[source])
        # Synthetic offset only in this test, frozen configuration remains untouched.
        with patch.object(websockets,"connect",side_effect=connect),patch("observer.sample_offsets",return_value=[0]),patch("observer.RPC._http",side_effect=AssertionError("network forbidden")):
            r=asyncio.run(live(self.p/"session",2,preflight=True))
        self.assertGreaterEqual(attempts["solana"],2)
        self.assertGreaterEqual(r["stats"]["solana_reconnects"],1)
        self.assertGreater(r["raw_rows_verified"],0)
        self.assertFalse(r["gate"]["gate_pass"])
        self.assertEqual(r["origin"],"connectivity_preflight")
    def test_frozen_bytes(self):
        import hashlib
        self.assertEqual(hashlib.sha256(Path(__file__).with_name("frozen.json").read_bytes()).hexdigest(),"d084373677b6e6cfd5486c35b5536946e49b3c1c922590d9faddbbffe0751f95")

class StopTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.p=Path(self.tmp.name)/"stop.sqlite";self.k="fixture:mint:pool"
        s=StopStore(self.p);s.register_fixture(StopMonitor(self.k,Decimal(10),Decimal(1),1000));s.close()
    def observe(self,s,price,ts,**kw):
        return s.observe(self.k,key=self.k,price=price,observed_ts=ts,now=ts,**kw)
    def test_commit_then_sigkill(self):
        code="""from durable import StopStore
import sys,os,signal
s=StopStore(sys.argv[1])
r=s.observe('fixture:mint:pool',key='fixture:mint:pool',price=.84,observed_ts=1030,now=1030,liquidity=0)
assert r['new_stop_intent']
os.kill(os.getpid(),signal.SIGKILL)
"""
        r=subprocess.run([sys.executable,"-c",code,str(self.p)])
        self.assertEqual(r.returncode,-9)
        s=StopStore(self.p);r=self.observe(s,1.2,1100);s.close()
        self.assertTrue(r["stop_intent"]);self.assertFalse(r["new_stop_intent"])
        self.assertEqual(r["first_stop_ts"],1030);self.assertTrue(r["gap_detected"])
        self.assertFalse(r["execution_verified"]);self.assertIsNone(r["realized_eur"])
    def test_rollback_kill_uncommitted(self):
        code="""from durable import StopStore
import sys,os,signal
s=StopStore(sys.argv[1]);s.db.execute('BEGIN IMMEDIATE')
m=s._load('fixture:mint:pool')
m.observe(key=m.key,price=.8,observed_ts=1030,now=1030)
s._save(m)
os.kill(os.getpid(),signal.SIGKILL)
"""
        r=subprocess.run([sys.executable,"-c",code,str(self.p)])
        self.assertEqual(r.returncode,-9)
        s=StopStore(self.p);a=s.recover(self.k,1150)
        self.assertFalse(a["stop_intent"]);self.assertTrue(a["gap_detected"])
        b=self.observe(s,.8,1160);self.assertTrue(b["new_stop_intent"]);s.close()
    def test_low_liquidity_latch(self):
        s=StopStore(self.p);r=self.observe(s,.85,1030,liquidity=0);s.close()
        self.assertTrue(r["stop_intent"]);self.assertFalse(r["held_by_min_liquidity"])
        s=StopStore(self.p);r=s.recover(self.k,1400);s.close()
        self.assertTrue(r["stop_intent"]);self.assertTrue(r["gap_detected"])
    def test_duplicate_after_restart(self):
        s=StopStore(self.p);self.observe(s,.84,1030);s.close()
        s=StopStore(self.p);r=self.observe(s,.84,1030);s.close()
        self.assertFalse(r["observation_valid"]);self.assertFalse(r["new_stop_intent"])
    def test_tamper_blocks_reopen(self):
        s=StopStore(self.p);s.db.execute("UPDATE stops SET sha='bad'");s.close()
        with self.assertRaises(ValueError):StopStore(self.p)
    def test_fixture_only(self):
        s=StopStore(self.p)
        with self.assertRaises(ValueError):s.register_fixture(StopMonitor("actual",1,1,1000))
        s.close()
    def test_disk_transaction_failure(self):
        s=StopStore(self.p)
        with patch.object(s,"_save",side_effect=OSError("disk failure")):
            with self.assertRaises(OSError):self.observe(s,.8,1030)
        self.assertIsNone(s._load(self.k).first_stop_ts);s.close()

if __name__=="__main__":unittest.main()
