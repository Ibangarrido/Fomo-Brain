"""6.3.7 joint evidence wiring. Offline only; no live switch or order path."""
import base64
import hashlib
import json
import sqlite3
import stat
import sys
import urllib.error
import urllib.request
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import Path

HERE = Path(__file__).resolve().parent
for sibling in ("brain_635", "brain_636"):
    sys.path.insert(0, str(HERE.parent / sibling))
from observer import Observer
from paper_exit import PaperExit, SOL
from muse_cohort import run as exit_cohort
from durable import atomic

FREEZE_SHA = "fe678ea2b7398b0b91beecacd895beae9ecb86a7ef0ac0ef7e30d23aea4cb204"

def sha(b):
    return hashlib.sha256(b).hexdigest()

def serialize(row):
    return (json.dumps(row, sort_keys=True, indent=2, allow_nan=False) + "\n").encode()

def freeze():
    b = (HERE / "muse_637_freeze.json").read_bytes()
    if sha(b) != FREEZE_SHA:
        raise ValueError("637 freeze altered")
    f = json.loads(b)
    parent = HERE.parent / "brain_636"
    if sha((parent / "frozen.json").read_bytes()) != f["parent_frozen_sha256"]:
        raise ValueError("parent freeze altered")
    if sha((parent / "muse_636_freeze.json").read_bytes()) != f["parent_muse_freeze_sha256"]:
        raise ValueError("parent Muse freeze altered")
    if sum(f["allocations"].values()) != f["hour_bytes"] or f["hour_bytes"]*24 > f["day_bytes"]:
        raise ValueError("invalid joint budget")
    return f

class Capacity(OverflowError):
    pass

def bytes_tree(path):
    """Count even partial/temp/SQLite files. No symlink or hardlink escape."""
    if not path.exists():
        return 0
    if path.is_symlink() or not path.is_dir():
        raise ValueError("unsafe evidence directory")
    total = 0
    for p in path.rglob("*"):
        s = p.lstat()
        if stat.S_ISDIR(s.st_mode):
            continue
        if not stat.S_ISREG(s.st_mode) or s.st_nlink != 1:
            raise ValueError("unsafe evidence file")
        total += s.st_size
    return total

class Budget:
    """Static reservations; no borrowing. One writer/session, checkpoint accounting.
    Inherited observer has component guards, not an OS filesystem quota.
    """
    def __init__(self, root, create=True):
        self.root = Path(root)
        self.f = freeze()
        self.caps = self.f["allocations"]
        if create:
            self.root.mkdir(parents=False, exist_ok=False)
            for name in self.caps:
                (self.root/name).mkdir() if name != "observer" and name != "exits" else None
            self.write("metadata", "session.json", {"status": "OPEN_CENSORED_UNTIL_FINAL", "freeze_sha256": FREEZE_SHA})
    def usage(self):
        if self.root.is_symlink():
            raise ValueError("unsafe session root")
        unexpected = sorted(p.name for p in self.root.iterdir() if p.name not in self.caps)
        if unexpected:
            raise ValueError("unaccounted session entries: " + str(unexpected))
        return {k: bytes_tree(self.root/k) for k in self.caps}
    def check(self, reserve=None):
        used = self.usage()
        reserve = reserve or {}
        if any(k not in self.caps or type(n) is not int or n < 0 for k,n in reserve.items()):
            raise ValueError("invalid reservation")
        for k, cap in self.caps.items():
            if used[k] + reserve.get(k, 0) > cap:
                raise Capacity(k + " capacity censored")
        if sum(used.values())+sum(reserve.values()) > self.f["hour_bytes"]:
            raise Capacity("global capacity censored")
        return used
    def write(self, section, filename, row):
        if section not in self.caps or Path(filename).name != filename or filename in ("", ".", ".."):
            raise ValueError("invalid evidence path")
        body = serialize(row)
        path = self.root/section/filename
        if path.exists() or path.is_symlink():
            raise FileExistsError(path)
        # One atomic temporary file, same size as final; no replacement.
        self.check({section: len(body)})
        atomic(path, body)
        self.check()

def dec(v):
    if isinstance(v, bool) or not isinstance(v, (str, int, float, Decimal)) or len(str(v))>64:
        raise ValueError("invalid decimal")
    try:
        x = Decimal(str(v))
    except InvalidOperation as e:
        raise ValueError("invalid decimal") from e
    if not x.is_finite() or not -30<=x.adjusted()<=20:
        raise ValueError("invalid decimal")
    return x

def strict_object(pairs):
    d = {}
    for k,v in pairs:
        if k in d:
            raise ValueError("duplicate key")
        d[k] = v
    return d

def parse_eur(body, target, started, received):
    """Kraken public Trades response, SOL/EUR only, never price-at-receipt substitution."""
    f = freeze()["eur"]
    if not isinstance(body, bytes) or len(body)>f["max_body_bytes"]:
        raise ValueError("oversized or missing EUR evidence")
    target, started, received = map(dec, (target, started, received))
    age = f["max_age_s"]
    if not 0 <= started-target <= received-target <= age:
        raise ValueError("EUR receipt time invalid")
    d = json.loads(body, parse_float=Decimal, object_pairs_hook=strict_object)
    if d["error"] != [] or set(d["result"]) != {"SOLEUR", "last"}:
        raise ValueError("EUR provider error or wrong pair")
    rows = d["result"]["SOLEUR"]
    if not isinstance(rows, list) or not 1<=len(rows)<=10:
        raise ValueError("EUR trade count invalid")
    eligible = []
    for row in rows:
        if not isinstance(row,list) or len(row) not in (6,7):
            raise ValueError("EUR row malformed")
        price, amount, ts = map(dec, row[:3])
        if price <= 0 or amount <= 0 or ts <= 0 or ts > received:
            raise ValueError("EUR trade values invalid")
        if 0 <= target-ts <= age:
            eligible.append((ts, price))
    if not eligible:
        raise ValueError("EUR stale or missing trade at quote time")
    newest = max(t for t,p in eligible)
    prices = {p for t,p in eligible if t == newest}
    if len(prices)!=1:
        raise ValueError("EUR ambiguous timestamp")
    return {"price_eur_per_sol":str(prices.pop()), "trade_ts":str(newest),
            "age_s":str(target-newest)}

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError("EUR redirect refused")

def fetch_kraken_public(url):
    """Fixed public GET adapter; hard-blocked by the frozen authorization today."""
    config = freeze()
    if config["live_authorized"] is not True:
        raise PermissionError("EUR live disabled by frozen criteria")
    if url != config["eur"]["url"]:
        raise ValueError("only public SOL/EUR endpoint permitted")
    req = urllib.request.Request(url,method="GET",headers={"Accept":"application/json","Cache-Control":"no-cache","User-Agent":"Brain637-PAPER"})
    with urllib.request.build_opener(NoRedirect()).open(req,timeout=5) as response:
        if response.status!=200 or response.geturl()!=url or "application/json" not in response.headers.get("Content-Type","").lower():
            raise ValueError("EUR endpoint response mismatch")
        body = response.read(config["eur"]["max_body_bytes"]+1)
        if len(body)>config["eur"]["max_body_bytes"]:
            raise ValueError("EUR response exceeds bound")
        return body

def fixture_body(timestamp, price="100.00", pair="SOLEUR"):
    return json.dumps({"error":[], "result":{pair:[[price,"0.1",timestamp,"b","m","",1]], "last":"1"}}).encode()

def convert_receipt(receipt, transport, clock):
    """Output conversion receipt. Injected transport always fixture.
    Direct live retrieval intentionally unavailable (blocked by frozen criteria).
    """
    r = receipt["result"]
    result = {"position":receipt["position"], "quote_receipt_sha256":sha(serialize(receipt)),
              "endpoint":freeze()["eur"]["url"], "source":"fixture_transport",
              "status":"CENSORED", "gross_indicative_eur":None, "minimum_indicative_eur":None,
              "net_eur":None, "realized_eur":None, "execution_verified":False, "body_base64":None}
    if (r["status"]!="FIXTURE_QUOTE_STRUCTURAL" or receipt["output_mint"]!=SOL
            or receipt["source"]!="fixture_transport"):
        result["reason"]="NO_VALID_FIXTURE_SOL_QUOTE"
        return result
    if transport is None:
        raise PermissionError("EUR live disabled")
    target = receipt["received"]
    started = clock()
    result["started"] = started
    try:
        body = transport(result["endpoint"])
        received = clock()
        result["received"] = received
        if isinstance(body,bytes) and len(body)<=freeze()["eur"]["max_body_bytes"]:
            result["body_base64"] = base64.b64encode(body).decode("ascii")
            result["body_sha256"] = sha(body)
        fx = parse_eur(body,target,started,received)
        with localcontext() as ctx:
            ctx.prec = 70
            price = Decimal(fx["price_eur_per_sol"])
            gross = Decimal(r["out_lamports"])*price/Decimal(10**9)
            minimum = Decimal(r["minimum_lamports"])*price/Decimal(10**9)
        result.update(status="FIXTURE_EUR_INDICATIVE", fx=fx,
                      gross_indicative_eur=str(gross), minimum_indicative_eur=str(minimum))
    except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError,OSError) as exc:
        result["reason"] = "HTTP_"+str(exc.code) if isinstance(exc,urllib.error.HTTPError) else str(exc)[:160]
    return result

def observer_fixture(out, cap):
    c = Observer(out, 0, 3600, cap=cap)
    c.frame("solana",1,{"id":1,"result":7})
    c.frame("portal",1,{"message":"successfully subscribed"})
    raw={"method":"logsNotification","params":{"result":{"context":{"slot":12},"value":{"signature":"test","logs":[],"err":None}}}}
    c.frame("solana",301,raw)
    c.frame("solana",302,raw)
    c.frame("portal",303,{"txType":"create","mint":"m","signature":"s"})
    c.disconnect("solana",340,"fixture gap")
    c.disconnect("portal",340,"fixture gap")
    return c.report("synthetic", "fixture_not_live")

def readonly_exit(path):
    """Reuse inherited verification methods without the constructor's recovery writes."""
    s = PaperExit.__new__(PaperExit)
    s.db = sqlite3.connect(Path(path).resolve().as_uri()+"?mode=ro",uri=True)
    s.db.execute("PRAGMA query_only=ON")
    if s.db.execute("PRAGMA quick_check").fetchone()[0]!="ok":
        s.close()
        raise ValueError("exit database corrupt")
    return s

def audit_joint(root):
    b = Budget(root,create=False)
    r = json.loads((b.root/"metadata"/"report.json").read_bytes())
    if (b.root/"metadata"/"failure.json").exists() or b.check()!=r["used_bytes"]:
        raise ValueError("session incomplete or size mismatch")
    if r["total_bytes"]!=sum(r["used_bytes"].values()) or r["projected_24h_bytes"]!=24*r["total_bytes"]:
        raise ValueError("invalid accounting")
    if r["live_gate"] or r["promotion"] or r["real_routes"] or r["entries"] or r["euros"] or r["realized_eur"] is not None:
        raise ValueError("invalid promotion")
    s=readonly_exit(b.root/"exits"/"shadow.sqlite")
    converted=0
    final_gaps=0
    try:
        cohort=json.loads((b.root/"exits"/"report.json").read_bytes())["cohort"]
        expected=[f"fixture:muse636-{i:02d}" for i in range(1,31)]
        if [row["position"] for row in cohort["rows"]]!=expected:
            raise ValueError("cohort identity mismatch")
        if sorted(p.name for p in (b.root/"eur").iterdir())!=sorted(k.split(":")[1]+".json" for k in expected):
            raise ValueError("EUR cohort evidence missing or unexpected")
        for row in cohort["rows"]:
            k=row["position"]
            v=json.loads((b.root/"eur"/(k.split(":")[1]+".json")).read_bytes())
            if v["position"]!=k or v["net_eur"] is not None or v["realized_eur"] is not None:
                raise ValueError("invalid EUR accounting")
            receipts=s.audit_receipts(k)
            gap=s._load(k).gap_detected
            final_gaps+=int(gap)
            # Cohort rows are snapshots at each attempt; the later deliberate SIGKILL
            # marks all already registered slots as gaps on recovery, never erases one.
            if row["gap_detected"] and not gap:
                raise ValueError("stop gap erased")
            if len(receipts)!=1:
                if v["status"]!="CENSORED":
                    raise ValueError("missing receipt credited")
                continue
            receipt=receipts[0]
            if v["quote_receipt_sha256"]!=sha(serialize(receipt)):
                raise ValueError("EUR quote binding mismatch")
            if receipt["result"]["status"]=="FIXTURE_QUOTE_STRUCTURAL":
                body=base64.b64decode(v["body_base64"],validate=True)
                if sha(body)!=v["body_sha256"]:
                    raise ValueError("EUR body integrity mismatch")
                times=iter([v["started"],v["received"]])
                rebuilt=convert_receipt(receipt,lambda url:body,lambda:next(times))
                if rebuilt!=v:
                    raise ValueError("EUR receipt does not reproduce")
                converted+=1
            elif v["status"]!="CENSORED":
                raise ValueError("rejected route credited")
    finally:
        s.close()
    if r["final_stop_gaps"]!=final_gaps:
        raise ValueError("final gap totals mismatch")
    if r["eur"]!={"converted_fixture":converted,"censored":30-converted}:
        raise ValueError("EUR totals mismatch")
    return {"verified_fixture_conversions":converted,"real_routes":0,"live_gate":False}

def run(root):
    b = Budget(root)
    try:
        b.check()
        obs = observer_fixture(b.root/"observer", b.caps["observer"])
        b.check()
        # Unchanged cohort has its own SQLite cap; its fixed report fits reserved exit envelope.
        exits = exit_cohort(b.root/"exits")["cohort"]
        b.check()
        store = readonly_exit(b.root/"exits"/"shadow.sqlite")
        counts = {"converted_fixture":0,"censored":0}
        final_gaps=0
        try:
            for row in exits["rows"]:
                receipts = store.audit_receipts(row["position"])
                final_gaps+=int(store._load(row["position"]).gap_detected)
                if len(receipts)!=1:
                    fx = {"position":row["position"],"status":"CENSORED",
                          "reason":"NO_UNIQUE_RECEIPT","net_eur":None,"realized_eur":None}
                else:
                    receipt=receipts[0]; t=receipt["received"]
                    fx=convert_receipt(receipt,lambda url:fixture_body(t-1),lambda:t)
                b.write("eur",row["position"].split(":")[1]+".json",fx)
                counts["converted_fixture" if fx["status"]=="FIXTURE_EUR_INDICATIVE" else "censored"]+=1
        finally:
            store.close()
        used = b.check()
        # Include final report itself in exact sum. No deletion of evidence to fit.
        result = {"paper_only":True,"euros":0,"entries":0,"realized_eur":None,
                  "origin":"FIXTURE_ONLY","allocations":b.caps,"used_bytes":used,
                  "total_bytes":sum(used.values()),"projected_24h_bytes":24*sum(used.values()),
                  "observer_gate":obs["gate"]["gate_pass"],"cohort_denominator":exits["denominator"],
                  "persisted_stops":exits["persisted_stops"],"final_stop_gaps":final_gaps,"structural_routes":exits["fixture_structural"],
                  "real_routes":0,"eur":counts,"legacy_accredited":0,"live_gate":False,"promotion":False,
                  "status":"FIXTURE_COMPLETE_NOT_LIVE"}
        old=used["metadata"]
        for _ in range(20):
            n=len(serialize(result))
            result["used_bytes"]["metadata"]=old+n
            total=sum(result["used_bytes"].values())
            result.update(total_bytes=total,projected_24h_bytes=total*24)
            if len(serialize(result))==n:
                break
        else:
            raise Capacity("final report size unstable")
        b.write("metadata","report.json",result)
        if b.check()!=result["used_bytes"]:
            raise Capacity("final accounting mismatch")
        audit_joint(b.root)
        return result
    except Exception as exc:
        # OPEN marker remains if even failure marker would exceed cap.
        try:
            b.write("metadata","failure.json",{"status":"CENSORED","error":str(exc)[:200],"live_gate":False})
        except (OSError,ValueError,Capacity):
            pass
        raise

if __name__=="__main__":
    if len(sys.argv)!=2:
        raise SystemExit("usage: python joint.py NEW_DIRECTORY (OFFLINE FIXTURES ONLY)")
    print(json.dumps(run(Path(sys.argv[1])),indent=2))
