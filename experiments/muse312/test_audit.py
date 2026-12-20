import unittest,os
from audit import coverage,classify_exits,valid_positive
from radar_431_shadow import source
class Audit(unittest.TestCase):
    def test_exact_cases(self):
        state,_=source(os.environ['SHADOW_SOURCE_ZIP'])
        a=classify_exits(state)
        self.assertEqual(len(a['rows']),88)
        s=[r for r in a['rows'] if r['symbol']=='SANTARALLY' and r.get('observed_move_pct')==-21.57][0]
        self.assertEqual(round(s['indicative_pnl_eur'],2),-2.31)
        self.assertIsNone(s['realizable_pnl_eur']);self.assertFalse(s['censored_by_gap'])
        l=[r for r in a['rows'] if r['symbol']=='LIPREADER' and r['status']=='isolated_not_sold'][0]
        self.assertIsNone(l['indicative_pnl_eur']);self.assertIsNone(l['realizable_pnl_eur'])
        self.assertTrue(l['isolation_evidence_gap_over_threshold'])
    def test_threshold_missing_and_overlap(self):
        c=coverage([dict(started_at=0,ended_at=10),dict(started_at=5,ended_at=20),dict(started_at=100,ended_at=110)])
        self.assertEqual(c['poll_window_union_seconds'],30);self.assertEqual(c['max_gap_seconds'],80)
        self.assertFalse(c['continuous_monitoring_verified'])
        for n in (float('nan'),float('inf'),0,-1,None,True): self.assertFalse(valid_positive(n))
