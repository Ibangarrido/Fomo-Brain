"""Reproduce the exact original 42 on their original architecture, not on 6.3.6."""
import argparse, csv, hashlib, json, pathlib, socket, sys, tempfile, unittest, zipfile
from unittest.mock import patch

RC2_SHA="b8b1bd8af90b7f7eeebf16c68bd164974148e9bf93c3497917367ec0ddb5d444"
class Result(unittest.TextTestResult):
    def __init__(self,*a,**k):
        super().__init__(*a,**k);self.rows={}
    def addSuccess(self,test):
        super().addSuccess(test);self.rows[test.id()]="PASS"
    def addFailure(self,test,err):
        super().addFailure(test,err);self.rows[test.id()]="FAIL"
    def addError(self,test,err):
        super().addError(test,err);self.rows[test.id()]="ERROR"
    def addSubTest(self,test,subtest,err):
        super().addSubTest(test,subtest,err)
        if err is not None:self.rows[test.id()]="FAIL_SUBTEST"
    def addSkip(self,test,reason):
        super().addSkip(test,reason);self.rows[test.id()]="SKIP"

def run(zpath,map_path,out):
    if hashlib.sha256(zpath.read_bytes()).hexdigest()!=RC2_SHA:
        raise ValueError("archive hash mismatch")
    with tempfile.TemporaryDirectory() as tmp:
        root=pathlib.Path(tmp)
        with zipfile.ZipFile(zpath) as z:
            for n in z.namelist():
                if not (root/n).resolve().is_relative_to(root):raise ValueError("unsafe archive")
            z.extractall(root)
        for line in (root/"ORIGINALS.sha256").read_text().splitlines():
            sha,name=line.split(maxsplit=1);f=root/name
            if hashlib.sha256(f.read_bytes()).hexdigest()!=sha:raise ValueError("original test hash")
            target=root/(("tests/" if f.name.startswith(("test_collector_shadow","test_shadow_policy")) else "")+f.name)
            if f.read_bytes()!=target.read_bytes():raise ValueError("original executed bytes differ")
        sys.path[:0]=[str(root),str(root/"tests")]
        with map_path.open() as f: rows=list(csv.DictReader(f))
        ids=[r["id_original_completo"] for r in rows]
        if len(set(ids))!=42 or len(rows)!=42:raise ValueError("wrong denominator")
        suite=unittest.defaultTestLoader.loadTestsFromNames(ids)
        if suite.countTestCases()!=42:raise ValueError("wrong suite count")
        # No market network permitted. Fake RPC/WS inside historical suite can still run.
        with patch.object(socket.socket,"connect",side_effect=AssertionError("network disabled")),patch.object(socket.socket,"connect_ex",side_effect=AssertionError("network disabled")):
            result=unittest.TextTestRunner(verbosity=2,resultclass=Result).run(suite)
        if set(result.rows)!=set(ids):raise ValueError("test IDs differ")
        report=dict(original_sha256=RC2_SHA,original_count=42,original_pass=sum(x=="PASS" for x in result.rows.values()),
            accredited_636=0,meaning="Historical implementation only, not current architecture",cases=[
                dict(id=r["id_original_completo"],rc2_original=result.rows[r["id_original_completo"]],
                     relation=r["mapeo_633_pre634"],limit=r["limite"],accredited_636=False) for r in rows])
        out.write_text(json.dumps(report,indent=2,ensure_ascii=False)+"\n")
        return report
if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("archive",type=pathlib.Path);p.add_argument("mapping",type=pathlib.Path);p.add_argument("output",type=pathlib.Path)
    a=p.parse_args();r=run(a.archive.resolve(),a.mapping.resolve(),a.output.resolve())
    print(f"Historical rc2: {r['original_pass']}/42; 6.3.6 accredited: 0/42")
