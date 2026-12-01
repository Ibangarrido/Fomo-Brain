"""PAPER ONLY. Pure decision logic; never dispatches workflows or writes state."""
import math
import unittest

def watchdog(now, last_completed, active, state_verified):
    if state_verified is not True or active is not False:
        return "hold"
    if not all(type(x) in (int, float) and math.isfinite(x) for x in (now,last_completed)):
        return "unknown"
    if now < last_completed:
        return "unknown"
    return "recovery_candidate" if now-last_completed >= 1200 else "healthy"

class TestWatchdog(unittest.TestCase):
    def test_stale(self):
        self.assertEqual(watchdog(1300,100,False,True),"recovery_candidate")
    def test_active(self):
        self.assertEqual(watchdog(5000,100,True,True),"hold")
    def test_unverified(self):
        self.assertEqual(watchdog(5000,100,False,False),"hold")
    def test_healthy(self):
        self.assertEqual(watchdog(1000,100,False,True),"healthy")
    def test_invalid(self):
        self.assertEqual(watchdog(1000,float("nan"),False,True),"unknown")

if __name__ == "__main__":
    unittest.main()
