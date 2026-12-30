import gzip,json,tempfile,unittest
from pathlib import Path
from urllib.error import HTTPError
from muse_observer import Observer, RPC, sample_offsets, sample_index, verify_rotations, gate, Rotating, aggregate_samples

class Tests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.p=Path(self.temp.name)
    def test_frozen_windows(self):
        self.assertEqual(sample_offsets(3600),[300,1800,3300])
        self.assertEqual(len(sample_offsets(86400)),12)
        self.assertEqual(sample_index(0,300,[300]),0)
        self.assertIsNone(sample_index(0,360,[300]))
    def test_dedup_and_aggregation(self):
        c=Observer(self.p/"out",0,100)
        c.ack("portal",0);c.ack("solana",0)
        e={"signature":"A","mint":"M","kind":"trade","log_index":1,"is_buy":True,"quote_asset_status":"native_sol_consistent","quote_mint":"S","quote_amount":11}
        c.event("solana",e,2);c.event("solana",e,3);c.event("solana",dict(e,log_index=2,is_buy=False),4)
        c.event("solana",dict(e,log_index=3,quote_asset_status="other_quote_mint",quote_mint="Q"),4)
        c.disconnect("solana",100,"end");c.disconnect("portal",100,"end")
        r=c.report("synthetic","fixture")
        self.assertEqual(r["stats"]["trade_events_aggregated"],3)
        self.assertEqual(r["stats"]["duplicate_event"],1)
        self.assertEqual(r["final_journal_duplicates"],0)
        with gzip.open(self.p/"out"/r["journal_manifest"][0]["file"],"rt") as f:
            rows=[json.loads(line)["data"] for line in f if '"kind":"trade_minute"' in line]
        self.assertEqual(len(rows),2)
        sol=next(x for x in rows if x["quote_mint"]=="S")
        self.assertEqual((sol["buys"],sol["sells"],sol["quote_volume_raw"]),(1,1,22))
        self.assertFalse(r["gate"]["pass"])
    def test_birth_denominator_and_unknown(self):
        c=Observer(self.p/"out",0,100)
        c.ack("portal",0);c.ack("solana",0)
        c.event("portal",{"signature":"A","mint":"M","kind":"create_notice"},1)
        c.event("solana",{"signature":"A","mint":"M","kind":"create","log_index":0,"source_ts_unix":1},2)
        c.event("portal",{"signature":"B","mint":"N","kind":"create_notice"},3)
        c.disconnect("portal",50,"timeout");c.disconnect("solana",100,"end")
        r=c.report("synthetic","fixture")
        self.assertEqual((r["birth_union"],r["discordances"],r["discordances_resolved"]),(2,1,0))
        self.assertFalse(r["market_coverage_proven"]);self.assertEqual(r["uptime"]["portal"],.5)
        self.assertEqual(r["unexplained_gaps"],0)
    def test_version_censored(self):
        rpc=RPC(lambda m,p:{"error":{"code":-32015}})
        self.assertEqual(rpc.birth("m","s",0,10)["status"],"censored_version")
    def test_429_no_retry_or_switch(self):
        calls=[]
        def fixture(m,p):
            calls.append(m);raise HTTPError("https://example.invalid",429,"rate",{},None)
        rpc=RPC(fixture)
        self.assertEqual(rpc.call("getSlot",[])["status"],"censored_429")
        self.assertEqual(rpc.birth("m","s",0,10)["status"],"censored_429")
        self.assertEqual(len(calls),1)
        with self.assertRaises(ValueError):rpc.call("sendTransaction",[])
    def test_history_boundaries_and_signature_ratio(self):
        rpc=RPC(lambda m,p:{"result":[{"slot":12,"signature":"B"},{"slot":11,"signature":"A"}]})
        a={"before_start":{"signature":"lower","slot":9},"after_end":{"signature":"higher","slot":14},"start_slot":10,"end_slot":13}
        self.assertEqual(rpc.history(a,{"A":11})["status"],"censored_unverified_slot_boundaries")
        a["slot_boundary_verified"]=True
        self.assertEqual(rpc.history(a,{"A":11})["ratio"],.5)
        self.assertEqual(rpc.history(a,{"C":11})["status"],"censored_inconsistent_history")
    def test_history_aggregate(self):
        r=aggregate_samples([{"status":"complete","matched":2,"historical_signatures":4},{"status":"censored_429"}])
        self.assertEqual(r,{"valid":1,"planned":2,"matched":2,"denominator":4,"ratio":.5})
    def test_rotation_and_tamper(self):
        j=Rotating(self.p,0,1024**2,"journal")
        j.write("x",{"t":1});j.write("x",{"t":3601});j.close()
        self.assertEqual(len(j.parts),2);self.assertEqual(verify_rotations(self.p,j.parts),2)
        q=self.p/j.parts[0]["file"];q.write_bytes(q.read_bytes()+b"x")
        with self.assertRaises(ValueError):verify_rotations(self.p,j.parts)
    def test_storage_cap(self):
        j=Rotating(self.p,0,65536,"too-small")
        with self.assertRaises(OverflowError):j.write("x",{"t":0,"n":"X"*100})
        j.close()
    def test_independent_repeat_detection(self):
        j=Rotating(self.p,0,1024**2,"journal")
        for t in (1,2):j.write("birth_observation",{"t":t,"source":"portal","event":{"signature":"S","mint":"M"}})
        j.close()
        self.assertEqual(verify_rotations(self.p,j.parts,check_unique=True),(2,1))
if __name__=="__main__":unittest.main()
