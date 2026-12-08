import unittest
from ferrari_watchdog_lab import diagnose

NOW="2026-12-07T10:00:00+01:00"
BASE={"id":1,"branch":"main","event":"schedule","created_at":"2026-12-07T08:00:00+01:00","engine":"success","engine_completed_at":"2026-12-07T08:10:00+01:00","status":"completed"}
class WatchdogTests(unittest.TestCase):
    def test_skipped_does_not_reset_gap(self):
        r={**BASE,"id":2,"created_at":"2026-12-07T09:55:00+01:00","engine":"skipped"}
        self.assertEqual(diagnose([BASE,r],NOW)["status"],"COVERAGE_GAP")
    def test_failure(self):
        self.assertEqual(diagnose([{**BASE,"engine":"failure"}],NOW)["status"],"ENGINE_FAILURE")
    def test_manual_origin_excluded(self):
        self.assertEqual(diagnose([{**BASE,"event":"workflow_run","automatic_origin":False}],NOW)["status"],"NO_VERIFIED_AUTOMATIC_RUN")
    def test_pending(self):
        r={**BASE,"id":2,"created_at":"2026-12-07T09:55:00+01:00","engine":None,"status":"queued"}
        result=diagnose([BASE,r],NOW)
        self.assertEqual(result["status"],"RUN_PENDING")
        self.assertEqual(result["coverage_status"],"GAP")
        self.assertEqual(result["gap_seconds"],6600)
    def test_stalled(self):
        self.assertEqual(diagnose([{**BASE,"engine":None,"status":"in_progress"}],NOW)["status"],"RUN_STALLED")
    def test_healthy(self):
        self.assertEqual(diagnose([{**BASE,"engine_completed_at":"2026-12-07T09:50:00+01:00"}],NOW)["status"],"HEALTHY")
