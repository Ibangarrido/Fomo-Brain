import tempfile
import unittest
from ferrari_checkpoint_lab import CheckpointJournal

class JournalTests(unittest.TestCase):
    def test_recovery_and_replay(self):
        with tempfile.TemporaryDirectory() as d:
            j=CheckpointJournal(d)
            s={"portfolio_id":"ferrari-checkpoint-lab","cash":100}
            self.assertEqual(j.save("a",s,0),1)
            self.assertEqual(CheckpointJournal(d).latest(),(1,s))
            self.assertEqual(j.save("a",s,0),1)
            with self.assertRaises(ValueError):
                j.save("a",{**s,"cash":90},1)
            with self.assertRaises(ValueError):
                j.save("b",s,0)
            self.assertEqual(j.save("b",{**s,"cash":90},1),2)
    def test_reject_existing_portfolio(self):
        with tempfile.TemporaryDirectory() as d:
            j=CheckpointJournal(d)
            with self.assertRaises(ValueError):
                j.save("a",{"portfolio_id":"clean-v1-paper-2"},0)
            self.assertIsNone(j.latest())
if __name__=="__main__":
    unittest.main()
