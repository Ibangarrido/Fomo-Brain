import json, os, signal, subprocess, sys, tempfile, unittest
from pathlib import Path
from joint_638 import GuardedBudget, Capacity, audit_concurrency, run, HERE, joint
from cohort_recovery import recover_interrupted, reconstruct

CHILD = """
import os,signal,sys
from decimal import Decimal
from joint_638 import PaperExit
from cohort_recovery import expected_position
from muse_cohort import quote_body
s=PaperExit(sys.argv[1])
for i in (1,2,3):
    p=expected_position(i)
    s.seed_fixture(p)
    if i==3:break
    t=p.entry_ts+20
    s.fixture_mark(p.key,price=Decimal("0.0000085"),observed_ts=t,now=t,liquidity=0)
    if i==1:s.quote(p.key,transport=lambda url:quote_body(p),clock=lambda:t+1)
os.kill(os.getpid(),signal.SIGKILL)
"""

def crash(path):
    r=subprocess.run([sys.executable,"-c",CHILD,str(path)],cwd=HERE)
    if r.returncode!=-signal.SIGKILL:raise RuntimeError("actual SIGKILL required")
    return r.returncode

class Recovery(unittest.TestCase):
    def test_worker_death_reconstructs_full_denominator(self):
        with tempfile.TemporaryDirectory() as t:
            path=Path(t)/"shadow.sqlite"
            self.assertEqual(crash(path),-9)
            r=recover_interrupted(path)
            self.assertEqual(r["denominator"],30)
            self.assertEqual(r["positions"],3)
            self.assertEqual(r["persisted_stops"],2)
            self.assertEqual(r["receipts"],1)
            self.assertEqual(r["rows"][0]["status"],"FIXTURE_QUOTE_STRUCTURAL")
            self.assertEqual(r["rows"][1]["status"],"MISSING")
            self.assertEqual(r["rows"][2]["status"],"NO_STOP")
            self.assertEqual(r["rows"][3]["status"],"MISSING_POSITION")
            self.assertTrue(all(x["gap_detected"] for x in r["rows"][:3]))
            self.assertEqual(r,recover_interrupted(path))
            self.assertEqual(r["real_routes"],0); self.assertFalse(r["live_gate"])
    def test_hot_journal_rollback_does_not_invent_receipt(self):
        with tempfile.TemporaryDirectory() as t:
            path=Path(t)/"shadow.sqlite"
            code=CHILD.replace("os.kill(os.getpid(),signal.SIGKILL)", """
s.db.execute("PRAGMA cache_size=2")
s.db.execute("BEGIN IMMEDIATE")
s.db.execute("UPDATE stops SET payload=? WHERE k=?",(b"x"*50000,"fixture:muse636-02"))
os.kill(os.getpid(),signal.SIGKILL)
""")
            proc=subprocess.run([sys.executable,"-c",code,str(path)],cwd=HERE)
            self.assertEqual(proc.returncode,-signal.SIGKILL)
            self.assertTrue(Path(str(path)+"-journal").exists())
            r=recover_interrupted(path)
            self.assertEqual(r["persisted_stops"],2)
            self.assertEqual(r["receipts"],1)
            self.assertEqual(r["rows"][1]["status"],"MISSING")
            self.assertTrue(r["rows"][1]["gap_detected"])
    def test_no_database_never_created(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/"absent.db"
            with self.assertRaises(ValueError):recover_interrupted(p)
            self.assertFalse(p.exists())
    def test_reject_same_size_summary_forgery(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/"session"; run(p)
            self.assertTrue(audit_concurrency(p)["fixture_overlap"])
            report=p/"metadata/report.json"; b=report.read_bytes()
            a=b.replace(b'"persisted_stops": 30',b'"persisted_stops": 99')
            self.assertEqual(len(a),len(b));self.assertNotEqual(a,b);report.write_bytes(a)
            with self.assertRaisesRegex(ValueError,"summary differs"):audit_concurrency(p)

class BudgetAdmission(unittest.TestCase):
    def test_refuse_before_write(self):
        with tempfile.TemporaryDirectory() as t:
            b=GuardedBudget(Path(t)/"session")
            b.caps=dict(b.caps); b.caps["eur"]=100
            with self.assertRaises(Capacity):b.write("eur","sample.json",{"x":1})
            self.assertFalse((b.root/"eur/sample.json").exists())
            self.assertFalse((b.root/"eur/sample.json.tmp").exists())
    def test_normal_write_preserved(self):
        with tempfile.TemporaryDirectory() as t:
            b=GuardedBudget(Path(t)/"session")
            b.write("eur","sample.json",{"x":1})
            self.assertEqual(json.loads((b.root/"eur/sample.json").read_bytes()),{"x":1})

if __name__=="__main__":unittest.main()
