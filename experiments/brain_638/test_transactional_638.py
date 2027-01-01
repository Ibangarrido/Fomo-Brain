"""Same regression suite against base and candidate; no market requests."""
import os, signal, sqlite3, subprocess, sys, tempfile, threading, unittest
from pathlib import Path
from decimal import Decimal
from unittest.mock import patch
from joint_638 import HERE
import paper_exit
from test_636 import P, KEY, body
Store=getattr(paper_exit,"TransactionalPaperExit",paper_exit.PaperExit)

class Transactional(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)/"test.sqlite"
        self.s=Store(self.path); self.s.seed_fixture(P)
    def tearDown(self):
        self.s.close(); self.tmp.cleanup()
    def mark(self, price="0.0000085",t=1020,**kw):
        return self.s.fixture_mark(KEY,price=Decimal(price),observed_ts=t,now=t,**kw)
    def attempt(self):
        return self.s.db.execute("SELECT state,receipt_id FROM quote_attempts WHERE k=?",(KEY,)).fetchone()
    def test_claim_visible_before_transport(self):
        self.mark()
        def transport(url):
            with sqlite3.connect(self.path) as db:
                self.assertEqual(db.execute("SELECT state FROM quote_attempts WHERE k=?",(KEY,)).fetchone(),("PENDING",))
            return body()
        self.s.quote(KEY,transport=transport,clock=lambda:1021)
        self.assertEqual(self.attempt()[0],"RECEIPTED")
    def test_two_connections_one_attempt(self):
        self.mark()
        ready=threading.Event(); release=threading.Event()
        results=[]; calls=[]
        def one():
            s=Store(self.path)
            def transport(url):
                calls.append("one");ready.set()
                if not release.wait(5):raise RuntimeError("timeout")
                return body()
            try:results.append(s.quote(KEY,transport=transport,clock=lambda:1021))
            except BaseException as e:results.append(e)
            finally:s.close()
        thread=threading.Thread(target=one);thread.start()
        self.assertTrue(ready.wait(5))
        try:
            def other(url):calls.append("other");return body()
            try:self.s.quote(KEY,transport=other,clock=lambda:1021)
            except ValueError:pass
        finally:release.set();thread.join(6)
        self.assertFalse(thread.is_alive())
        self.assertEqual(calls,["one"])
        self.assertEqual(len(self.s.audit_receipts(KEY)),1)
        self.assertIsInstance(results[0],dict)
    def test_sigkill_in_transport(self):
        self.mark()
        script="""import os,signal,sys,paper_exit
S=getattr(paper_exit,'TransactionalPaperExit',paper_exit.PaperExit)
s=S(sys.argv[1])
def die(url):os.kill(os.getpid(),signal.SIGKILL)
s.quote(sys.argv[2],transport=die,clock=lambda:1021)
"""
        r=subprocess.run([sys.executable,"-c",script,str(self.path),KEY],cwd=HERE.parent/"brain_636")
        self.assertEqual(r.returncode,-signal.SIGKILL)
        self.assertEqual(self.attempt(),("PENDING",None))
        self.assertEqual(self.s.audit_receipts(KEY),[])
        self.assertEqual(self.s._load(KEY).first_stop_ts,1020)
        self.s.censor_interrupted(KEY)
        self.assertEqual(self.attempt(),("CENSORED",None))
        with self.assertRaises(ValueError):self.s.quote(KEY,transport=lambda _:body(),clock=lambda:1022)
        self.assertTrue(self.s._load(KEY).gap_detected)
    def test_receipt_rollback_atomic(self):
        self.mark()
        self.s.db.execute("CREATE TRIGGER fail_receipt BEFORE INSERT ON receipts BEGIN SELECT RAISE(ABORT,'injected failure'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.s.quote(KEY,transport=lambda _:body(),clock=lambda:1021)
        self.assertEqual(self.attempt(),("PENDING",None))
        self.assertEqual(self.s.audit_receipts(KEY),[])
        self.assertEqual(self.s._load(KEY).first_stop_ts,1020)
    def test_receipt_and_terminal_update_atomic(self):
        self.mark()
        self.s.db.execute("CREATE TRIGGER fail_terminal BEFORE UPDATE ON quote_attempts BEGIN SELECT RAISE(ABORT,'injected state failure'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.s.quote(KEY,transport=lambda _:body(),clock=lambda:1021)
        self.assertEqual(self.attempt(),("PENDING",None))
        self.assertEqual(self.s.audit_receipts(KEY),[])
        self.assertEqual(self.s._load(KEY).first_stop_ts,1020)
    def test_no_retry_after_rejection(self):
        self.mark()
        q=self.s.quote(KEY,transport=lambda _:b"not-json",clock=lambda:1021)
        self.assertEqual(q["result"]["status"],"REJECTED")
        with self.assertRaises(ValueError):
            self.s.quote(KEY,transport=lambda _:body(),clock=lambda:1022)
        self.assertEqual(len(self.s.audit_receipts(KEY)),1)
    def test_drop_sweep_and_rebound(self):
        from paper_exit import Position
        for i,price in enumerate(("0.0000085","0.000005","0.0000001")):
            k="fixture:drop-"+str(i);p=Position(k,P.mint,P.units_raw,P.entry_price_eur_per_raw,P.entry_ts)
            self.s.seed_fixture(p)
            a=self.s.fixture_mark(k,price=Decimal(price),observed_ts=1020,now=1020,liquidity=None)
            self.assertTrue(a["new_stop_intent"]);self.assertFalse(a["held_by_min_liquidity"])
            b=self.s.fixture_mark(k,price=Decimal("0.000012"),observed_ts=1021,now=1021,liquidity=0)
            self.assertEqual(b["first_stop_ts"],1020);self.assertFalse(b["new_stop_intent"])
    def test_open_position_recovery_no_fabricated_stop(self):
        self.s.close();self.s=Store(self.path)
        self.assertTrue(self.s._load(KEY).gap_detected)
        self.assertIsNone(self.s._load(KEY).first_stop_ts)
        self.assertTrue(self.mark()["new_stop_intent"])
        self.assertTrue(self.s._load(KEY).gap_detected)
    def test_no_live_even_with_flag(self):
        self.mark()
        with patch("paper_exit.get_quote") as call:
            with self.assertRaises(PermissionError):self.s.quote(KEY,authorized_host=True)
            call.assert_not_called()
    def test_two_processes_one_attempt(self):
        self.mark()
        marker=Path(self.tmp.name)/"ready";release=Path(self.tmp.name)/"release"
        code="""import sys,time,paper_exit
from pathlib import Path
from test_636 import body
S=getattr(paper_exit,'TransactionalPaperExit',paper_exit.PaperExit)
s=S(sys.argv[1])
def fetch(url):
    Path(sys.argv[3]).write_text('transport called')
    deadline=time.monotonic()+8
    while not Path(sys.argv[4]).exists():
        if time.monotonic()>deadline:raise RuntimeError('timeout')
        time.sleep(.01)
    return body()
s.quote(sys.argv[2],transport=fetch,clock=lambda:1021)
s.close()
"""
        import time
        proc=subprocess.Popen([sys.executable,"-c",code,str(self.path),KEY,str(marker),str(release)],cwd=HERE.parent/"brain_636")
        try:
            deadline=time.monotonic()+5
            while not marker.exists() and proc.poll() is None and time.monotonic()<deadline:time.sleep(.01)
            self.assertTrue(marker.exists())
            calls=[]
            def other(url):calls.append(url);return body()
            try:self.s.quote(KEY,transport=other,clock=lambda:1021)
            except ValueError:pass
            self.assertEqual(calls,[])
        finally:
            release.touch()
            try:proc.wait(10)
            except subprocess.TimeoutExpired:proc.kill();proc.wait()
        self.assertEqual(proc.returncode,0)
        self.assertEqual(len(self.s.audit_receipts(KEY)),1)

    def test_sigkill_after_receipt_before_commit(self):
        self.mark()
        code="""import os,signal,sys,paper_exit
from test_636 import body
S=getattr(paper_exit,'TransactionalPaperExit',paper_exit.PaperExit)
class Kill(S):
    def _save_receipt(self,*args):
        super()._save_receipt(*args)
        os.kill(os.getpid(),signal.SIGKILL)
s=Kill(sys.argv[1])
s.quote(sys.argv[2],transport=lambda _:body(),clock=lambda:1021)
"""
        r=subprocess.run([sys.executable,"-c",code,str(self.path),KEY],cwd=HERE.parent/"brain_636")
        self.assertEqual(r.returncode,-signal.SIGKILL)
        self.assertEqual(self.attempt(),("PENDING",None))
        self.assertEqual(self.s.audit_receipts(KEY),[])
        self.assertEqual(self.s._load(KEY).first_stop_ts,1020)
        self.s.censor_interrupted(KEY)
        self.assertEqual(self.s.audit_attempts(),{KEY:"CENSORED"})

    def test_recover_fixed_cohort_with_open_position_and_claim(self):
        from cohort_recovery import expected_position,recover_interrupted
        path=Path(self.tmp.name)/"cohort.sqlite"
        code="""import os,signal,sys
from decimal import Decimal
import joint_638
from cohort_recovery import expected_position
import paper_exit
S=getattr(paper_exit,"TransactionalPaperExit",paper_exit.PaperExit)
s=S(sys.argv[1])
for i in (1,2):
    p=expected_position(i);s.seed_fixture(p)
p=expected_position(1);t=p.entry_ts+20
s.fixture_mark(p.key,price=Decimal('0.0000085'),observed_ts=t,now=t,liquidity=0)
def die(url):os.kill(os.getpid(),signal.SIGKILL)
s.quote(p.key,transport=die,clock=lambda:t+1)
"""
        r=subprocess.run([sys.executable,"-c",code,str(path)],cwd=HERE)
        self.assertEqual(r.returncode,-signal.SIGKILL)
        report=recover_interrupted(path)
        self.assertEqual((report["denominator"],report["positions"],report["persisted_stops"],report["receipts"]),(30,2,1,0))
        self.assertEqual(report["rows"][0]["status"],"MISSING")
        self.assertEqual(report["rows"][1]["status"],"NO_STOP")
        self.assertEqual(report,recover_interrupted(path))
        x=Store(path)
        try:
            self.assertEqual(x.audit_attempts(),{expected_position(1).key:"CENSORED"})
            self.assertTrue(x._load(expected_position(2).key).gap_detected)
        finally:x.close()

    def test_audit_receipt_binding(self):
        self.mark();self.s.quote(KEY,transport=lambda _:body(),clock=lambda:1021)
        self.s.db.execute("UPDATE quote_attempts SET receipt_id=999 WHERE k=?",(KEY,))
        with self.assertRaises(ValueError):self.s.audit_attempts()
if __name__=="__main__":unittest.main()
