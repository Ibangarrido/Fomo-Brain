import json,tempfile,unittest,hashlib,time
from pathlib import Path
from shadow import Collector,Journal,replay
from exit_guard import assess,security_status
from quote_probe import roundtrip,SOL

M="B7WPPHJRmspUc3ydNfNwUGSGk5c4hSGKfeGyA9DgStA5"
class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
    def test_windows_and_reconnect(self):
        c=Collector(self.root/"c",0,100)
        c.ack("solana",5);c.ack("portal",10)
        c.disconnect("solana",30,"lost");c.ack("solana",50)
        c.disconnect("portal",80,"lost");c.disconnect("solana",90,"end")
        r=c.finish("fixture","synthetic")
        self.assertEqual(r["common_windows"],[(10,30),(50,80)])
        self.assertEqual(r["max_gap_s"],20);self.assertEqual(r["common_transport_fraction"],.5)
        self.assertIsNone(r["detection_coverage"])
    def test_no_ack_no_coverage(self):
        c=Collector(self.root/"c",0,10)
        c.frame("portal",2,{"txType":"create","mint":M,"signature":"s"})
        r=c.finish("fixture","synthetic")
        self.assertEqual(r["common_transport_s"],0);self.assertEqual(r["stats"]["pre_ack"],1)
    def test_identity_and_early_dedup(self):
        c=Collector(self.root/"c",0,10)
        c.ack("portal",1);c.ack("solana",1)
        e={"txType":"create","mint":M,"signature":"s"}
        c.frame("portal",2,e);c.frame("portal",3,e)
        c.event("solana",{"kind":"create","mint":M,"signature":"s","log_index":1},4)
        c.event("solana",{"kind":"create","mint":M,"signature":"different","log_index":2},5)
        c.disconnect("portal",9,"end");c.disconnect("solana",9,"end")
        r=c.finish("fixture","synthetic")
        self.assertEqual(r["births"],{"both":1,"solana_only":1})
        self.assertEqual(r["stats"]["duplicate_event"],1)
    def test_rotation_chain_and_cap(self):
        j=Journal(self.root,300,900)
        with self.assertRaises(OverflowError):
            for i in range(10):j.write("fixture",{"i":i})
        j.close()
        rows=[json.loads(line) for p in sorted(self.root.glob("journal*")) for line in p.read_text().splitlines()]
        self.assertGreater(len(list(self.root.glob("journal*"))),1)
        self.assertEqual(len(rows),j.seq)
        prev="0"*64
        from capture import canonical
        for seq,r in enumerate(rows):
            digest=r.pop("digest")
            self.assertEqual(r["prev"],prev);self.assertEqual(r["seq"],seq)
            self.assertEqual(hashlib.sha256(canonical(r)).hexdigest(),digest);prev=digest
    def test_guard_fail_closed(self):
        p={"mint":M,"quote_mint":SOL,"quantity_raw":100,"cost_raw":1000}
        q={"mint":M,"quote_mint":SOL,"input_raw":100,"minimum_out_raw":700,
           "cost_raw":10,"observed_at":100,"continuous_observation":True,
           "route_available":True,"liquidity_verified":True,"provider_evidence_verified":True}
        self.assertEqual(assess(p,q,101)["net_quote_raw"],690)
        self.assertEqual(assess(p,q,101)["stop_state"],"STOP_QUOTE_PENDING")
        for field,val in [("route_available",False),("liquidity_verified",False),("cost_raw",None),
                          ("input_raw",99),("observed_at",-50),("continuous_observation",False),
                          ("provider_evidence_verified",False),("mint","bad")]:
            r=assess(p,dict(q,**{field:val},indicative_out_raw=700),101)
            self.assertIsNone(r["net_quote_raw"]);self.assertFalse(r["entry_authorized"])
            self.assertEqual(r["stop_state"],"STOP_INDICATIVE_PENDING")
            self.assertFalse(r["execution_verified"]);self.assertIsNone(r["realized_raw"])
    def test_rpc_429_unknown(self):
        r=security_status(None,429)
        self.assertEqual(r["status"],"UNKNOWN");self.assertFalse(r["holders_verified"])
    def test_rpc_rejects_non_read_method(self):
        from probe import rpc
        with self.assertRaises(ValueError):rpc("invalid",[])
    def test_rpc_rate_limit_censors_remaining(self):
        from unittest.mock import patch
        from probe import probe
        with patch("probe.rpc",return_value={"status":"UNKNOWN","http_status":429}) as rpc_mock, patch("probe.roundtrip",return_value={"status":"UNKNOWN"}):
            r=probe(M,100)
        self.assertEqual(rpc_mock.call_count,1)
        self.assertEqual(r["rpc_remaining"],"censored_rate_limit")
        self.assertFalse(r["holders_verified"])
    def test_roundtrip_exact_size_and_no_fills(self):
        from urllib.parse import parse_qs,urlsplit
        sizes=[]
        def fixture(url):
            q={k:v[0] for k,v in parse_qs(urlsplit(url).query).items()};sizes.append(int(q["amount"]))
            return {"success":True,"data":{"inputMint":q["inputMint"],"outputMint":q["outputMint"],
                    "inputAmount":q["amount"],"outputAmount":"90","otherAmountThreshold":"80",
                    "swapType":"BaseIn","slippageBps":200,"routePlan":[{}]}}
        r=roundtrip(M,100,fixture)
        self.assertEqual(sizes,[100,80]);self.assertEqual(r["status"],"PROVIDER_QUOTE_ONLY")
        self.assertIsNone(r["net_quote_raw"]);self.assertFalse(r["execution_verified"])
    def test_roundtrip_rejected(self):
        self.assertEqual(roundtrip(M,100,lambda _:{"success":False})["status"],"UNKNOWN")
    def test_capacity_stops(self):
        j=Journal(self.root,100,100)
        with self.assertRaises(OverflowError):j.write("large",{"x":"x"*100})
        self.assertEqual(j.seq,0)
    def test_replay_if_fixture_supplied(self):
        import os
        d=os.getenv("BRAIN632_SAMPLE")
        if not d:self.skipTest("external audited fixture not stored in Git")
        r=replay(Path(d),self.root/"replay")
        self.assertEqual(r["births"],{"both":3,"portal_only":2,"solana_only":1,"outside":3})
        self.assertEqual(r["stats"]["solana_trade"],431)
        self.assertEqual(r["stats"]["duplicate_notification"],4425)
        self.assertIsNone(r["detection_coverage"]);self.assertFalse(r["strict_entry_authorized"])
if __name__=="__main__":unittest.main()
