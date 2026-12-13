import unittest
from experiments.academy_evaluation import audit, whale_signal, exit_replay, compare
from experiments.academy_memory_v1 import Observation

class EvaluationTests(unittest.TestCase):
    def test_missed(self):
        self.assertTrue(audit([],False,50)["missed_opportunity"])
    def test_loss(self):
        self.assertTrue(audit([],True,-20)["losing_entry"])
    def test_whale_unknown(self):
        self.assertEqual(whale_signal(100,False),"unknown")
    def test_whale_verified(self):
        self.assertEqual(whale_signal(-100,True),"distribution")
    def test_exit(self):
        r=exit_replay([1,1.2,1.3,0.5])
        self.assertAlmostEqual(r["indicative_pnl"],-1.25)
        self.assertFalse(r["execution_verified"])
    def test_comparison(self):
        r=dict(contract="a",horizon=20,baseline_pnl=-3,candidate_pnl=-1,out_of_sample=True)
        self.assertEqual(compare([r,r])["net_difference"],2)
        self.assertFalse(compare([r])["promotion_authorized"])
