import unittest
from ferrari_radar_batch_lab import plan,batch_urls,verified_pairs

def addr(i):
    return "1"*32+"23456789ABCDEFGHJKLMNPQRSTUVWXYZ"[i]

class RadarTests(unittest.TestCase):
    def test_isolated_cannot_starve_discovery(self):
        p=plan([], [addr(i) for i in range(7)], [addr(8)], [addr(9)])
        self.assertEqual(p["discovery"],[addr(9),addr(8)])
        self.assertEqual(len(p["isolated"]),2)
    def test_active_priority_and_rotation(self):
        p=plan([addr(0)],[addr(0),addr(1),addr(2),addr(3)],[],[],1)
        self.assertEqual(p["active"],[addr(0)])
        self.assertEqual(p["isolated"],[addr(2),addr(3)])
    def test_batch_dedup(self):
        self.assertEqual(len(batch_urls([addr(0)]*40)),1)
        self.assertEqual(len(batch_urls([addr(i) for i in range(31)])),2)
    def test_pair_identity(self):
        p={"chainId":"solana","baseToken":{"address":addr(0)},"pairAddress":"pool"}
        self.assertEqual(verified_pairs([p,p,{**p,"chainId":"base"}],[addr(0)]),[p])
        self.assertEqual(verified_pairs([p],[addr(1)]),[])
    def test_invalid_response(self):
        with self.assertRaises(ValueError):
            verified_pairs({},[])
    def test_case_rotation_and_freshness(self):
        from ferrari_radar_batch_lab import freshness
        self.assertEqual(plan([],[],[],[addr(i) for i in range(4)],2)["discovery"],[addr(2),addr(3)])
        now=1000000
        pairs=[{"pairCreatedAt":(now-age)*1000} for age in (600,700000,20,-10)]+[{}]
        self.assertEqual({k:len(v) for k,v in freshness(pairs,now).items()},
                         {"recent":1,"old":1,"too_new":1,"unknown":2})
    def test_discovery_budget(self):
        from ferrari_radar_batch_lab import discovery_queue
        q=discovery_queue([addr(i) for i in range(10)], [addr(i) for i in range(8,20)], [addr(0)],8)
        self.assertEqual(q["profile_count"],6)
        self.assertEqual(q["generic_count"],2)
        self.assertEqual(len(set(q["addresses"])),8)
        self.assertNotIn(addr(0),q["addresses"])
        self.assertEqual(discovery_queue([], [addr(1)]*3, [],8)["addresses"],[addr(1)])
        self.assertEqual(discovery_queue([addr(i) for i in range(10)],[],[],8)["profile_count"],8)
        with self.assertRaises(ValueError):
            discovery_queue([],[],[],31)
if __name__=="__main__":
    unittest.main()
