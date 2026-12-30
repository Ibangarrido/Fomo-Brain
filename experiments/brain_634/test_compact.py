import tempfile,unittest
from pathlib import Path
from compact import write_block,read_block,project,common_births,gate
class Test(unittest.TestCase):
    def test_lossless(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"b.gz";rows=[("s",1,{"x":1}),("p",2,{"x":1}),("s",3,{"x":2})]
            m=write_block(p,rows);self.assertEqual(m["unique_bodies"],2);self.assertEqual(read_block(p,m),rows)
            p.write_bytes(p.read_bytes()+b"x")
            with self.assertRaises(ValueError):read_block(p,m)
    def test_cap(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"b.gz"
            with self.assertRaises(OverflowError):write_block(p,[("s",1,{"x":1})],cap=1)
            self.assertFalse(p.exists())
    def test_chain(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"b.gz";m=write_block(p,[],previous="a"*64)
            with self.assertRaises(ValueError):read_block(p,m)
    def test_projection(self):
        self.assertFalse(project(10**7,1,1)["within_cap_model"]);self.assertFalse(project(1,10,1)["live_gate_pass"])
    def test_common_denominator(self):
        rows=[{"common_transport_receipts":{"solana":True},"rpc":{"status":"censored_version"}},{"common_transport_receipts":{"portal":False},"rpc":{}},{"common_transport_receipts":{"portal":True,"solana":True},"rpc":{}}]
        r=common_births(rows);self.assertEqual((r["observed_union_common"],r["discordant_common"],r["outside_common"]),(2,1,1));self.assertIsNone(r["all_market_coverage"]);self.assertEqual(r["resolved_common_discordances"],0)
    def test_gate_fail_closed(self):
        self.assertFalse(gate({},0)["gate_pass"])
    def test_bounded_stream(self):
        from compact import SampleArchive
        with tempfile.TemporaryDirectory() as d:
            stream=SampleArchive(d,100000,max_receipts=2)
            rows=[("s",i,{"x":i%2}) for i in range(5)]
            for row in rows:stream.add(*row)
            stream.flush();self.assertEqual(len(stream.parts),3);self.assertEqual(list(stream.verify()),rows)
    def test_stream_censor(self):
        from compact import SampleArchive
        with tempfile.TemporaryDirectory() as d:
            stream=SampleArchive(d,1)
            stream.add("s",1,{"x":0})
            with self.assertRaises(OverflowError):stream.flush()
            with self.assertRaises(ValueError):list(stream.verify())
if __name__=="__main__":unittest.main()
