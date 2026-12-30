import tempfile
import unittest
from pathlib import Path
from muse_cohort import read_freeze,run,summarize,key
class Cohort(unittest.TestCase):
    def test_denominator_missing_duplicate_and_forged_credit(self):
        f=read_freeze()
        r=summarize([{"position":key(1),"status":"FIXTURE_QUOTE_STRUCTURAL","real_route_verified":True},
          {"position":key(2),"status":"FIXTURE_QUOTE_STRUCTURAL"},
          {"position":key(2),"status":"FIXTURE_QUOTE_STRUCTURAL"},
          {"position":"wrong","status":"PROVIDER_QUOTE_RECEIPT_VERIFIED"}],f)
        self.assertEqual(r["denominator"],30)
        self.assertEqual(r["fixture_structural"],1)
        self.assertEqual(r["real_verified"],0)
        self.assertFalse(r["real_gate_pass"])
        self.assertEqual(r["rows"][1]["status"],"DUPLICATE")
        self.assertEqual(r["rows"][2]["status"],"MISSING")
        self.assertEqual(r["unexpected_positions"],["wrong"])
    def test_complete_recovery_and_failures(self):
        with tempfile.TemporaryDirectory() as tmp:
            r=run(Path(tmp)/"run")["cohort"]
        self.assertEqual(r["denominator"],30)
        self.assertEqual(r["positions"],30)
        self.assertEqual(r["persisted_stops"],30)
        self.assertEqual(r["receipts"],29)
        self.assertEqual(r["fixture_structural"],26)
        self.assertEqual(r["real_verified"],0)
        self.assertEqual(r["rows"][11]["error"],"HTTP_429")
        self.assertIn("stale",r["rows"][18]["error"])
        self.assertEqual(r["rows"][23]["kill_returncode"],-9)
        self.assertTrue(r["rows"][23]["gap_detected"])
        self.assertFalse(r["real_gate_pass"])
        self.assertIsNone(r["realized_eur"])
if __name__=="__main__":unittest.main()
