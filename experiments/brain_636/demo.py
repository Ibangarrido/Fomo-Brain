"""Reproducible completely synthetic fixture. Never touches network."""
import json, sys
from pathlib import Path
from decimal import Decimal
from paper_exit import PaperExit
from test_636 import P,KEY,body
out=Path(sys.argv[1]);out.mkdir()
s=PaperExit(out/"paper.sqlite");s.seed_fixture(P)
mark=s.fixture_mark(KEY,price=Decimal("0.0000085"),observed_ts=1020,now=1020,liquidity=0)
s.close();s=PaperExit(out/"paper.sqlite")
receipt=s.quote(KEY,transport=lambda url:body(),clock=lambda:1021)
audit=s.audit_receipts(KEY);s.close()
(out/"summary.json").write_text(json.dumps(dict(origin="synthetic_fixture",mark=mark,recovered_quote=receipt,audit=audit),indent=2)+"\n")
print("Fixture stop survived, receipt audited; no trade or real quote")
