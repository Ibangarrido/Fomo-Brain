"""Fixed 30-case offline shadow sample. Never calls a provider or creates entries."""
import hashlib
import json
import os
import signal
import subprocess
import sys
import urllib.error
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch
from paper_exit import PaperExit, TransactionalPaperExit, Position, SOL
from test_636 import MINT, POOL

HERE = Path(__file__).resolve().parent
FREEZE_SHA = "f7b31cd53cc04a3b0235fcb2505ef40d00d11a75a7543453a526cfb3570c0a30"

def read_freeze():
    b = (HERE / "muse_636_freeze.json").read_bytes()
    if hashlib.sha256(b).hexdigest() != FREEZE_SHA:
        raise ValueError("Muse freeze changed")
    f = json.loads(b)
    if hashlib.sha256((HERE / "frozen.json").read_bytes()).hexdigest() != f["parent_frozen_sha256"]:
        raise ValueError("parent freeze changed")
    return f

def key(i):
    return f"fixture:muse636-{i:02d}"

def quote_body(p, no_route=False):
    return json.dumps({"success": True, "data": {
        "inputMint": p.mint, "outputMint": SOL, "inputAmount": str(p.units_raw),
        "outputAmount": "80000000", "otherAmountThreshold": "78400000",
        "swapType": "BaseIn", "slippageBps": 200, "priceImpactPct": 0.01,
        "routePlan": [] if no_route else [{"poolId": POOL, "inputMint": p.mint,
        "outputMint": SOL, "feeMint": p.mint, "feeAmount": "100"}]}}).encode()

def summarize(rows, f):
    expected = [key(i) for i in range(1, f["sample"]["count"]+1)]
    by_key = {}
    for row in rows:
        by_key.setdefault(row["position"], []).append(row)
    result = []
    for k in expected:
        candidates = by_key.get(k, [])
        if len(candidates) != 1:
            result.append({"position": k, "status": "MISSING" if not candidates else "DUPLICATE",
                           "fixture_structural": False, "real_route_verified": False})
        else:
            row = candidates[0]
            # This runner is deliberately fixture-only: no input label grants real credit.
            result.append({**row, "fixture_structural": row["status"] == "FIXTURE_QUOTE_STRUCTURAL",
                           "real_route_verified": False})
    unexpected = sorted(set(by_key)-set(expected))
    return {"denominator": len(expected), "fixture_structural": sum(r["fixture_structural"] for r in result),
            "real_verified": 0, "required_real": f["sample"]["min_verified_real_routes"],
            "real_gate_pass": False, "unexpected_positions": unexpected,
            "execution_verified": 0, "realized_eur": None, "rows": result}

def run(out, *, transactional=False):
    f = read_freeze()
    out.mkdir(exist_ok=False)
    db = out / "shadow.sqlite"
    store_cls = TransactionalPaperExit if transactional else PaperExit
    s = store_cls(db)
    rows = []
    try:
        # Fixed cohort, frozen before any execution; no retries or substitutions.
        for i in range(1,31):
            k = key(i)
            p = Position(k,MINT,1000000+i,"0.00001",1000+1000*i)
            t = p.entry_ts+20
            s.seed_fixture(p)
            mark = s.fixture_mark(k,price=Decimal("0.0000085"),
                                  observed_ts=t,now=t,liquidity=0)
            if not mark["new_stop_intent"] or mark["held_by_min_liquidity"]:
                raise RuntimeError("stop failed")
            fault = f["sample"]["faults"].get(f"{i:02d}", "none")
            killed = None
            if fault == "SIGKILL_during_quote_no_receipt":
                s.close()
                kill_code = """from paper_exit import PaperExit, TransactionalPaperExit
import os,signal,sys
s=(TransactionalPaperExit if sys.argv[4]=="1" else PaperExit)(sys.argv[1])
def die(url): os.kill(os.getpid(),signal.SIGKILL)
s.quote(sys.argv[2],transport=die,clock=lambda:float(sys.argv[3]))
"""
                proc = subprocess.run([sys.executable,"-c",kill_code,str(db.resolve()),k,str(t+1),"1" if transactional else "0"],cwd=HERE)
                killed = proc.returncode
                s = store_cls(db)
                if killed != -signal.SIGKILL:
                    raise RuntimeError("expected actual SIGKILL")
                if s.audit_receipts(k) or s._load(k).first_stop_ts != t or not s._load(k).gap_detected:
                    raise RuntimeError("stop recovery mismatch")
                if transactional:s.censor_interrupted(k)
                recovered = s.fixture_mark(k,price=Decimal("0.0000085"),
                                           observed_ts=t+2,now=t+2,liquidity=0)
                if recovered["new_stop_intent"]:
                    raise RuntimeError("duplicated stop")
            else:
                def transport(url):
                    if fault == "http_429":
                        raise urllib.error.HTTPError(url,429,"fixture",{},None)
                    return quote_body(p, fault == "no_route")
                times = iter([t+1,t+122,t+122]) if fault == "stale" else iter([t+1,t+1,t+1])
                with patch("paper_exit.get_quote",side_effect=AssertionError("network forbidden")):
                    s.quote(k,transport=transport,clock=lambda:next(times))
            receipts = s.audit_receipts(k)
            if len(receipts) > 1:
                status = "DUPLICATE"
            else:
                status = receipts[0]["result"]["status"] if receipts else "MISSING"
            m = s._load(k)
            rows.append({"position": k, "raw_units": p.units_raw, "fault": fault,
                         "status": status, "stop_ts": m.first_stop_ts,
                         "gap_detected": m.gap_detected, "kill_returncode": killed,
                         "receipt_count": len(receipts),
                         "indicative_eur": None, "quoted_net_eur": None,
                         "censored": status != "FIXTURE_QUOTE_STRUCTURAL",
                         "realized_eur": None, "error": receipts[0]["result"].get("error") if receipts else None})
        result = summarize(rows,f)
        result["positions"] = s.db.execute("SELECT COUNT(*) FROM positions").fetchone()[0]
        result["persisted_stops"] = s.db.execute("SELECT COUNT(*) FROM stops").fetchone()[0]
        result["receipts"] = s.db.execute("SELECT COUNT(*) FROM receipts").fetchone()[0]
        result["actual_database_bytes"] = db.stat().st_size
    finally:
        s.close()
    report = {"freeze_sha256": FREEZE_SHA, "paper_only": True, "entries": 0, "euros": 0,
              "cohort": result, "legacy_current": "0/42 pending original equivalence",
              "codespaces": "BLOCKED: no confirmed authorization and zero-cost screenshots",
              "live_1h": "NOT RUN; blocked", "live_24h": "NOT RUN; blocked",
              "operational_score": 5, "promotion": False}
    (out/"report.json").write_text(json.dumps(report,indent=2)+"\n")
    return report

if __name__ == "__main__":
    report=run(Path(sys.argv[1]).resolve())
    print(json.dumps({k:v for k,v in report["cohort"].items() if k != "rows"},indent=2))
