import json, os, signal, subprocess, sys, tempfile, unittest, urllib.error
from pathlib import Path
from unittest.mock import patch
from decimal import Decimal
from paper_exit import PaperExit, Position, SOL, pubkey, verify_body, url_for, FROZEN
from hashlib import sha256

MINT="EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
POOL="11111111111111111111111111111111"
KEY="fixture:preexisting-001"
P=Position(KEY,MINT,1000000,"0.00001",1000)
def body(**change):
    data=dict(inputMint=MINT,outputMint=SOL,inputAmount="1000000",outputAmount="80000000",
        otherAmountThreshold="78400000",swapType="BaseIn",slippageBps=200,priceImpactPct=0.01,
        routePlan=[dict(poolId=POOL,inputMint=MINT,outputMint=SOL,feeMint=MINT,feeAmount="100")])
    data.update(change)
    return json.dumps(dict(success=True,data=data)).encode()
class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.path=Path(self.tmp.name)/"stop.sqlite"
        self.s=PaperExit(self.path);self.s.seed_fixture(P)
    def tearDown(self):
        self.s.close();self.tmp.cleanup()
    def mark(self, price=Decimal("0.0000085"), t=1020, **kw):
        return self.s.fixture_mark(KEY,price=price,observed_ts=t,now=t,**kw)
    def quote(self,bytes_=None,t=1021):
        return self.s.quote(KEY,transport=lambda url:body() if bytes_ is None else bytes_,clock=lambda:t)
    def test_exact_frozen_bytes(self):
        self.assertEqual(sha256(Path(__file__).with_name("frozen.json").read_bytes()).hexdigest(),"d084373677b6e6cfd5486c35b5536946e49b3c1c922590d9faddbbffe0751f95")
    def test_low_liquidity_stop_then_exact_size_quote(self):
        m=self.mark(liquidity=0);self.assertTrue(m["new_stop_intent"]);self.assertFalse(m["held_by_min_liquidity"])
        q=self.quote();self.assertEqual(q["result"]["minimum_lamports"],78400000)
        self.assertEqual(q["result"]["status"],"FIXTURE_QUOTE_STRUCTURAL")
        self.assertIsNone(q["result"]["realized_eur"]);self.assertFalse(q["result"]["protected"])
        self.assertEqual(self.s.audit_receipts(KEY),[q])
    def test_no_stop_no_quote(self):
        self.mark(Decimal("0.000009"))
        with self.assertRaises(ValueError):self.quote()
    def test_wrong_mint(self):
        self.mark();self.assertEqual(self.quote(body(inputMint=SOL))["result"]["status"],"REJECTED")
    def test_wrong_raw_units(self):
        self.mark();self.assertEqual(self.quote(body(inputAmount="999999"))["result"]["status"],"REJECTED")
    def test_wrong_output(self):
        self.mark();self.assertEqual(self.quote(body(outputMint=MINT))["result"]["status"],"REJECTED")
    def test_bad_route(self):
        self.mark();self.assertEqual(self.quote(body(routePlan=[]))["result"]["status"],"REJECTED")
    def test_disconnected_hop(self):
        self.mark();self.assertEqual(self.quote(body(routePlan=[dict(poolId=POOL,inputMint=SOL,outputMint=MINT,feeMint=MINT,feeAmount=1)]))["result"]["status"],"REJECTED")
    def test_invalid_key(self):
        self.assertFalse(pubkey("bonk"))
        with self.assertRaises(ValueError):Position("fixture:bad","bonk",1,"1",1000).validate()
    def test_minimum_inconsistent(self):
        self.mark();self.assertEqual(self.quote(body(otherAmountThreshold="1"))["result"]["status"],"REJECTED")
    def test_429_retains_stop(self):
        self.mark()
        def bad(url):raise urllib.error.HTTPError(url,429,"limit",{},None)
        r=self.s.quote(KEY,transport=bad,clock=lambda:1021)
        self.assertEqual(r["result"]["error"],"HTTP_429")
        self.assertEqual(self.s._load(KEY).first_stop_ts,1020)
    def test_stale_receipt(self):
        self.mark();it=iter([1021,1142,1142])
        r=self.s.quote(KEY,transport=lambda url:body(),clock=lambda:next(it))
        self.assertEqual(r["result"]["status"],"REJECTED")
    def test_predates_stop(self):
        self.mark();self.assertEqual(self.quote(t=1019)["result"]["status"],"REJECTED")
    def test_no_network_without_attestation(self):
        self.mark()
        with patch("paper_exit.get_quote") as call:
            with self.assertRaises(PermissionError): self.s.quote(KEY)
            call.assert_not_called()
    def test_reopen_gap_not_erased_by_valid_route(self):
        self.mark();self.s.close();self.s=PaperExit(self.path)
        q=self.quote(t=1030);self.assertTrue(q["gap_detected"])
        self.assertFalse(q["result"]["verified_simulable"])
        self.assertEqual(self.s._load(KEY).first_stop_ts,1020)
    def test_receipt_tampering(self):
        self.mark();self.quote()
        self.s.db.execute("UPDATE receipts SET body=?",(b"forged",))
        with self.assertRaises(ValueError):self.s.audit_receipts(KEY)
    def test_position_tampering(self):
        self.s.db.execute("UPDATE positions SET payload=?",(b"{}",))
        with self.assertRaises(ValueError):self.mark()
    def test_oversized_body(self):
        self.mark();r=self.quote(b"x"*200000)
        self.assertEqual(r["result"]["status"],"REJECTED")
        self.assertEqual(self.s.db.execute("select length(body) from receipts").fetchone()[0],0)
    def test_duplicate_fixture_refused(self):
        with self.assertRaises(Exception):self.s.seed_fixture(P)
    def test_sigkill_after_mark_before_quote(self):
        self.s.close()
        script="""from paper_exit import PaperExit
from decimal import Decimal
import sys,os,signal
s=PaperExit(sys.argv[1])
s.fixture_mark('fixture:preexisting-001',price=Decimal('0.0000085'),observed_ts=1020,now=1020,liquidity=0)
os.kill(os.getpid(),signal.SIGKILL)
"""
        r=subprocess.run([sys.executable,"-c",script,str(self.path)],cwd=Path(__file__).parent)
        self.assertEqual(r.returncode,-signal.SIGKILL)
        self.s=PaperExit(self.path)
        self.assertEqual(self.s._load(KEY).first_stop_ts,1020)
        self.assertTrue(self.quote(t=1030)["gap_detected"])
        self.assertFalse(self.mark(t=1040)["new_stop_intent"])
    def test_sigkill_during_quote_request(self):
        self.mark();self.s.close()
        script="""from paper_exit import PaperExit
import sys,os,signal
s=PaperExit(sys.argv[1])
def die(url):os.kill(os.getpid(),signal.SIGKILL)
s.quote('fixture:preexisting-001',transport=die,clock=lambda:1021)
"""
        r=subprocess.run([sys.executable,"-c",script,str(self.path)],cwd=Path(__file__).parent)
        self.assertEqual(r.returncode,-signal.SIGKILL)
        self.s=PaperExit(self.path)
        self.assertEqual(self.s.audit_receipts(KEY),[])
        self.assertEqual(self.s._load(KEY).first_stop_ts,1020)
        self.assertTrue(self.quote(t=1022)["gap_detected"])
    def test_exact_case_no_early_stop(self):
        m=self.mark(Decimal("0.000008500001"))
        self.assertFalse(m["stop_intent"])
    def test_preserve_first_stop_on_rebound(self):
        self.mark();m=self.mark(Decimal("0.000012"),1040)
        self.assertTrue(m["stop_intent"]);self.assertEqual(m["first_stop_ts"],1020)
    def test_duplicate_json_rejected(self):
        self.mark();r=self.quote(body().replace(b'"success": true',b'"success": false, "success": true'))
        self.assertEqual(r["result"]["status"],"REJECTED")
    def test_database_capacity(self):
        self.mark()
        # Explicitly bounded SQLite allocation. Legal response enlarged with ignored padding.
        d=json.loads(body());d["padding"]="x"*110000
        b=json.dumps(d).encode()
        with self.assertRaises(sqlite_error()):
            for i in range(100):self.quote(b,t=1021+i)
        self.assertEqual(self.s._load(KEY).first_stop_ts,1020)
        self.assertLessEqual(self.path.stat().st_size,FROZEN["max_hour_projection_bytes"]//10)
def sqlite_error():
    import sqlite3
    return sqlite3.OperationalError
if __name__=="__main__":unittest.main()
