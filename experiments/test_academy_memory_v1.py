import unittest
from experiments.academy_memory_v1 import Observation, classify, summarize

class MemoryTests(unittest.TestCase):
    def history(self, caps, liquidity=None):
        return [Observation("synthetic",i,c,(liquidity or [25000]*len(caps))[i],100,50) for i,c in enumerate(caps)]
    def test_tail_like_rebound(self):
        self.assertEqual(classify(self.history([192750,195042,119488,136281])), "late_rebound")
    def test_rising(self):
        self.assertEqual(classify(self.history([10000,12000,15000,18000])), "rising_candidate")
    def test_liquidity(self):
        self.assertEqual(classify(self.history([10000,12000,15000,18000],[25000,25000,25000,10000])), "liquidity_deterioration")
    def test_insufficient(self):
        self.assertEqual(classify(self.history([10000])), "insufficient_history")
    def test_duplicate(self):
        r=dict(contract="a",pattern="late_rebound",horizon_minutes=20,decision_ts=1,outcome_ts=2,return_pct=-30)
        self.assertEqual(summarize([r,r])[("late_rebound",20)]["contracts"],1)
    def test_future_only(self):
        r=dict(contract="a",pattern="late_rebound",horizon_minutes=20,decision_ts=2,outcome_ts=1,return_pct=-30)
        self.assertEqual(summarize([r]),{})
