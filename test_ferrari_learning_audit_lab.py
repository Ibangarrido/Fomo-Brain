import unittest
from ferrari_learning_audit_lab import audit

def row(i):
    return dict(verified=True,split="holdout",candidate_id="v1",frozen_at=1,
                entry_ts=3,exit_ts=4,contract=str(i),trial_id=str(i),
                reason="late_entry",baseline_net=-1,candidate_net=1,exposure=10)

class LearningAuditTests(unittest.TestCase):
    def test_review(self):
        self.assertEqual(audit([row(i) for i in range(30)],2,"v1")["status"],"REVIEW_CANDIDATE")
    def test_duplicate(self):
        self.assertEqual(audit([row(1)]*30,2,"v1")["contracts"],1)
    def test_leakage(self):
        r=row(1); r["frozen_at"]=3
        self.assertEqual(audit([r],2,"v1")["contracts"],0)
    def test_loss(self):
        rows=[row(i) for i in range(30)]
        rows[0]["candidate_net"]=-5
        self.assertEqual(audit(rows,2,"v1")["status"],"REJECT")
    def test_conflict(self):
        a=row(1); b=dict(a,candidate_net=2)
        with self.assertRaises(ValueError):
            audit([a,b],2,"v1")
