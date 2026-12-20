import json
from pathlib import Path
import tempfile
import unittest
import monitor

class MonitorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.db = monitor.open_db(str(self.root/"events.sqlite"))
        self.addCleanup(self.db.close)
    def events(self,kind):
        return [json.loads(x[0]) for x in self.db.execute("SELECT body FROM events WHERE kind=? ORDER BY id",(kind,))]
    def test_exact_pool_first_and_no_snapshot_write(self):
        snap=self.root/"snapshot.json"
        snap.write_text(json.dumps({"portfolio_id":"clean-v1-paper-2","version":1,"positions":{"mint:pool":{}}, "last_run":{"id":"312"}}))
        before=snap.read_bytes()
        calls=[]
        def fetch(url):
            calls.append(url)
            if url == monitor.PROFILES: return []
            return [{"chainId":"solana","pairAddress":"wrong","baseToken":{"address":"mint"},"priceUsd":"1","liquidity":{"usd":10000}}]
        monitor.poll(self.db,snap,fetch,lambda:100)
        self.assertEqual(calls,[monitor.PAIRS+"mint",monitor.PROFILES])
        self.assertFalse(self.events("active_snapshot")[0]["quotes"][0]["ok"])
        self.assertEqual(snap.read_bytes(),before)
    def test_failures_do_not_hide_data_gaps(self):
        def fail(url): raise TimeoutError()
        monitor.poll(self.db,fetch=lambda url:[],clock=lambda:100)
        monitor.poll(self.db,fetch=fail,clock=lambda:170)
        monitor.poll(self.db,fetch=lambda url:[],clock=lambda:250)
        self.assertEqual(len(self.events("discovery_success")),2)
        self.assertEqual(self.events("discovery_success_gap")[0]["seconds"],150)
        self.assertEqual(len(self.events("process_gap")),2)
        self.assertFalse(self.events("discovery_attempt")[1]["ok"])
    def test_digest_chain_and_restart(self):
        monitor.append(self.db,"test",{"x":1},1)
        monitor.poll(self.db,fetch=lambda url:[],clock=lambda:2)
        rows=self.db.execute("SELECT previous,digest FROM events ORDER BY id").fetchall()
        self.assertEqual(rows[0][0],"")
        self.assertTrue(all(b[0]==a[1] for a,b in zip(rows,rows[1:])))

if __name__ == "__main__":
    unittest.main()
