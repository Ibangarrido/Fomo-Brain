import os
from pathlib import Path
import unittest
from exit_replay import StopShadow,replay_archive

class StopReplayTests(unittest.TestCase):
    def test_bro_indicative_stop_latches_despite_liquidity(self):
        m=StopShadow("mint:pool",100)
        m.observe("mint:pool",100,1,1,11000)
        r=m.observe("mint:pool",75,40,40,9794.25)
        self.assertTrue(r["low_liquidity"])
        self.assertEqual(r["stop_state"],"STOP_INDICATIVE_PENDING")
        r=m.observe("mint:pool",95,80,80,10037.56)
        self.assertEqual(r["stop_state"],"STOP_INDICATIVE_PENDING")
        self.assertEqual(r["first_stop_ts"],40)
        self.assertFalse(r["execution_verified"])
        self.assertIsNone(r["realized_raw"])

    def test_xexe_observation_gap_censored(self):
        m=StopShadow("mint:pool",100)
        m.observe("mint:pool",100,1,1)
        self.assertEqual(m.observe("mint:pool",50.9,4564,4564)["first_stop_ts"],4564)
        self.assertEqual(m.censored,[[1,4564]])

    def test_bitcoinu_sampled_jump_not_stop_price(self):
        m=StopShadow("mint:pool",100)
        m.observe("mint:pool",100,1,1)
        r=m.observe("mint:pool",60.72,38.59,38.59)
        self.assertEqual(r["first_stop_ts"],38.59)
        self.assertIsNone(r["realized_raw"])
        self.assertEqual(m.censored,[])

    def test_invalid_freshness_identity_reordering(self):
        m=StopShadow("mint:pool",100)
        m.observe("mint:pool",100,100,100)
        for args in [("wrong",10,101,101),("mint:pool",10,98,101),
                     ("mint:pool",10,110,109),("mint:pool",10,101,222),
                     ("mint:pool",float("nan"),102,102)]:
            self.assertEqual(m.observe(*args)["stop_state"],"UNKNOWN")
        self.assertFalse(m.pending)

    def test_attention_positive_after_gap_still_censored(self):
        m=StopShadow("mint:pool",100)
        m.observe("mint:pool",100,1,1)
        r=m.observe("mint:pool",145.58,5036,5036)
        self.assertEqual(r["stop_state"],"NO_STOP_OBSERVED")
        self.assertEqual(m.censored,[[1,5036]])
        self.assertFalse(r["execution_verified"])

    def test_exact_archive(self):
        path=os.environ.get("BRAIN422_ARCHIVE")
        if not path:
            self.skipTest("external exact PAPER2-422.zip not stored in Git")
        r=replay_archive(Path(path))
        self.assertEqual(r["closed_count"],105)
        self.assertEqual(r["case_counts"],{"unknown":101,"blindness_gap":1,
                         "sampled_jump":1,"liquidity_retention_consistent":1,"blind_luck_censored":1})
        self.assertEqual(r["verified_historical_fills"],0)
        self.assertFalse(r["entries_authorized"])
        self.assertTrue(all(x["realizable_proceeds_eur"] is None for x in r["rows"]))

if __name__=="__main__":
    unittest.main()
