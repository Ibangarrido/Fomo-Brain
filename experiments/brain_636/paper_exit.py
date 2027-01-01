"""6.3.6 standalone PAPER exit evidence lab. No order, entry, wallet or ledger API."""
import hashlib
import json
import math
import sqlite3
import sys
import time
import urllib.parse
import urllib.request
import urllib.error
from decimal import Decimal
from pathlib import Path
from dataclasses import dataclass

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "brain_635"))
from durable import StopStore, StopMonitor, canonical, digest

FROZEN = json.loads((HERE / "frozen.json").read_bytes())
MAX_BODY = 128 * 1024
# Standalone experiment, not additive to an existing full-hour capture.
MAX_DB_BUDGET = FROZEN["max_hour_projection_bytes"] // 10
BASE = "https://transaction-v1.raydium.io/compute/swap-base-in"
SOL = "So11111111111111111111111111111111111111112"
ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
SLIPPAGE_BPS = 200  # quote parameter inherited from 6.3.3; not an entry criterion

def pubkey(s):
    if not isinstance(s, str) or not 32 <= len(s) <= 44:
        return False
    n = 0
    for ch in s:
        if ch not in ALPHABET:
            return False
        n = n * 58 + ALPHABET.index(ch)
    return (n.bit_length() + 7) // 8 + len(s) - len(s.lstrip("1")) == 32

def raw(v, zero=False):
    if type(v) is str and v.isascii() and v.isdigit() and len(v) <= 20:
        v = int(v)
    if type(v) is not int or not (0 if zero else 1) <= v < 2**64:
        raise ValueError("invalid raw units")
    return v

def number(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise ValueError("invalid timestamp")
    return v

@dataclass(frozen=True)
class Position:
    key: str
    mint: str
    units_raw: int
    entry_price_eur_per_raw: str
    entry_ts: float

    def validate(self):
        if not isinstance(self.key, str) or not self.key.startswith("fixture:") or len(self.key) > 100:
            raise ValueError("fixture only")
        if not pubkey(self.mint) or self.mint == SOL:
            raise ValueError("invalid mint")
        if type(self.units_raw) is not int: raise ValueError("integer raw units required")
        raw(self.units_raw)
        if not isinstance(self.entry_price_eur_per_raw, str) or len(self.entry_price_eur_per_raw) > 64:
            raise ValueError("decimal string required")
        p = Decimal(self.entry_price_eur_per_raw)
        if not p.is_finite() or p <= 0 or not -30 <= p.adjusted() <= 15:
            raise ValueError("invalid simulated entry")
        number(self.entry_ts)

def url_for(p):
    p.validate()
    return BASE + "?" + urllib.parse.urlencode(dict(inputMint=p.mint, outputMint=SOL,
        amount=p.units_raw, slippageBps=SLIPPAGE_BPS, txVersion="V0"))

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError("redirect refused")

def get_quote(url):
    """Fixed HTTPS GET only. Never invoke unless a cost-free host is authorized."""
    if not url.startswith(BASE + "?"):
        raise ValueError("quote endpoint only")
    opener = urllib.request.build_opener(NoRedirect())
    req = urllib.request.Request(url, headers={"User-Agent":"Brain636-PAPER", "Cache-Control":"no-cache"}, method="GET")
    with opener.open(req, timeout=5) as r:
        if r.status != 200 or r.geturl() != url:
            raise ValueError("response endpoint mismatch")
        if "application/json" not in r.headers.get("Content-Type","").lower():
            raise ValueError("unexpected content type")
        b = r.read(MAX_BODY + 1)
        if len(b) > MAX_BODY:
            raise ValueError("oversized quote")
        return b

def verify_body(body, p):
    """Audit the provider's claimed quote, not current pool state or execution."""
    if not isinstance(body, bytes) or len(body) > MAX_BODY:
        raise ValueError("invalid body")
    def unique(pairs):
        d = {}
        for k,v in pairs:
            if k in d: raise ValueError("duplicate JSON key")
            d[k] = v
        return d
    r = json.loads(body, object_pairs_hook=unique)
    d = r["data"]
    if (r["success"] is not True or d["swapType"] != "BaseIn"
            or d["inputMint"] != p.mint or d["outputMint"] != SOL
            or raw(d["inputAmount"]) != p.units_raw
            or type(d["slippageBps"]) is not int or d["slippageBps"] != SLIPPAGE_BPS):
        raise ValueError("quote identity mismatch")
    output, minimum = raw(d["outputAmount"]), raw(d["otherAmountThreshold"])
    if minimum > output or minimum * 10000 < output * (10000-SLIPPAGE_BPS)-10000:
        raise ValueError("threshold inconsistent")
    impact = Decimal(str(d["priceImpactPct"]))
    if not impact.is_finite() or not 0 <= impact <= 100:
        raise ValueError("invalid impact")
    routes = d["routePlan"]
    if not isinstance(routes, list) or not 1 <= len(routes) <= 16:
        raise ValueError("route absent")
    cursor = p.mint
    fees = []
    visited = {cursor}
    for hop in routes:
        if (hop["inputMint"] != cursor or not pubkey(hop["poolId"])
                or not pubkey(hop["outputMint"]) or hop["outputMint"] in visited
                or not pubkey(hop["feeMint"])):
            raise ValueError("route discontinuity or invalid pubkey")
        cursor = hop["outputMint"]; visited.add(cursor)
        fees.append({"mint":hop["feeMint"],"raw":raw(hop["feeAmount"],zero=True)})
    if cursor != SOL: raise ValueError("wrong route destination")
    return dict(out_lamports=output, minimum_lamports=minimum,
                reported_price_impact=str(impact), reported_route_fees=fees,
                network_fee_lamports=None, net_eur=None, provider_market_age_s=None)

class PaperExit(StopStore):
    """Store pre-existing hypothetical inventory, mark and quote receipts separately.
    Stop committed BEFORE requesting quote. Quote raw bytes + result atomically stored.
    Fixture marks never constitute market evidence; provider quote never constitutes execution.
    """
    def __init__(self, path, budget=MAX_DB_BUDGET):
        if type(budget) is not int or not 65536 <= budget <= MAX_DB_BUDGET:
            raise ValueError("invalid PAPER budget")
        path = Path(path)
        # Existing file plus rollback journal must fit with metadata margin.
        if any(f.exists() and f.stat().st_size > (budget-32768)//2 for f in
               (path, Path(str(path)+"-journal"))):
            raise OverflowError("existing stop evidence beyond allocation")
        super().__init__(path)
        pages = (budget-32768)//2//self.db.execute("PRAGMA page_size").fetchone()[0]
        if self.db.execute("PRAGMA max_page_count="+str(pages)).fetchone()[0] != pages:
            self.close(); raise OverflowError("SQLite budget too small")
        self.db.execute("CREATE TABLE IF NOT EXISTS positions (k TEXT PRIMARY KEY, payload BLOB NOT NULL, sha TEXT NOT NULL)")
        self.db.execute("CREATE TABLE IF NOT EXISTS receipts (id INTEGER PRIMARY KEY, k TEXT NOT NULL, meta BLOB NOT NULL, body BLOB NOT NULL, sha TEXT NOT NULL)")
    def register_fixture(self,m):
        raise ValueError("use seed_fixture with bound immutable position")
    def seed_fixture(self,p):
        p.validate()
        self.db.execute("BEGIN IMMEDIATE")
        try:
            b=canonical(vars(p))
            self.db.execute("INSERT INTO positions VALUES (?,?,?)",(p.key,b,digest(b)))
            if self.db.execute("SELECT 1 FROM stops WHERE k=?",(p.key,)).fetchone():
                raise ValueError("existing stop")
            self._save(StopMonitor(p.key,Decimal(p.units_raw),Decimal(p.entry_price_eur_per_raw),p.entry_ts))
            self.db.commit()
        except BaseException: self.db.rollback(); raise
    def position(self,k):
        row=self.db.execute("SELECT payload,sha FROM positions WHERE k=?",(k,)).fetchone()
        if row is None: raise KeyError(k)
        if digest(row[0]) != row[1]: raise ValueError("position digest mismatch")
        p=Position(**json.loads(row[0]));p.validate()
        m=self._load(k)
        if p.key != k or m.units != p.units_raw or m.entry_price != Decimal(p.entry_price_eur_per_raw) or m.entry_ts != p.entry_ts:
            raise ValueError("stop/position mismatch")
        return p
    def fixture_mark(self,k,*,price,observed_ts,now,liquidity=None,known_gap=False):
        self.position(k)
        return self.observe(k,key=k,price=price,observed_ts=observed_ts,now=now,liquidity=liquidity,known_gap=known_gap)
    def _claim_quote(self,p,m,start,url,source):
        """Legacy mode: no durable attempt (historical fixture tests)."""
    def _save_receipt(self,k,payload,body):
        self.db.execute("INSERT INTO receipts(k,meta,body,sha) VALUES (?,?,?,?)",(k,payload,body,digest(payload+body)))
    def quote(self,k,*,transport=None,clock=time.time,authorized_host=False):
        """For offline replay pass a test transport (always labelled fixture).
        No default network unless operator explicitly attests host authorization.
        """
        p=self.position(k);m=self._load(k)
        if m.first_stop_ts is None: raise ValueError("no persisted stop")
        if transport is None and authorized_host is not True: raise PermissionError("host not authorized")
        source="fixture_transport" if transport is not None else "direct_https_get"
        fetch=transport if transport is not None else get_quote
        url=url_for(p); start=number(clock()); body=b""
        self._claim_quote(p,m,start,url,source)
        result=dict(status="REJECTED",execution_verified=False,protected=False,
                    verified_simulable=False,realized_eur=None,entries_authorized=False,
                    net_eur=None,market_freshness_verified=False)
        try:
            if start < m.first_stop_ts or start < m.last_seen_now:
                raise ValueError("request predates stop or last observation")
            body=fetch(url)
            data=verify_body(body,p)
            end=number(clock())
            if not 0 <= end-start <= FROZEN["max_quote_age_s"]:
                raise ValueError("stale receipt")
            result.update(data,status="FIXTURE_QUOTE_STRUCTURAL" if transport is not None
                          else "PROVIDER_QUOTE_RECEIPT_VERIFIED")
        except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError,OSError) as exc:
            end=number(clock())
            result["error"]="HTTP_"+str(exc.code) if isinstance(exc,urllib.error.HTTPError) else type(exc).__name__+": "+str(exc)[:160]
            if not isinstance(body,bytes) or len(body)>MAX_BODY:body=b""
        meta=dict(position=k,input_mint=p.mint,units_raw=p.units_raw,output_mint=SOL,
                  source=source,request=url,started=start,received=end,
                  stop_ts=m.first_stop_ts,result=result,body_sha256=hashlib.sha256(body).hexdigest())
        self.db.execute("BEGIN IMMEDIATE")
        try:
            self.position(k);m=self._load(k)
            if m.first_stop_ts!=meta["stop_ts"]:raise ValueError("stop identity changed")
            meta["gap_detected"]=True if m.gap_detected or end-m.last_valid_ts>FROZEN["max_quote_age_s"] else False
            if meta["gap_detected"]:
                m.gap_detected=True;self._save(m)
            payload=canonical(meta)
            self._save_receipt(k,payload,body)
            self.db.commit()
        except BaseException:self.db.rollback();raise
        return meta
    def audit_receipts(self,k):
        p=self.position(k);out=[]
        for meta,body,sha in self.db.execute("SELECT meta,body,sha FROM receipts WHERE k=? ORDER BY id",(k,)):
            if digest(meta+body)!=sha:raise ValueError("receipt integrity mismatch")
            d=json.loads(meta)
            if d["position"]!=k or d["request"]!=url_for(p) or d["body_sha256"]!=hashlib.sha256(body).hexdigest():
                raise ValueError("receipt binding mismatch")
            if d["result"]["status"]!="REJECTED":
                if not d["stop_ts"] <= d["started"] <= d["received"] <= d["started"]+FROZEN["max_quote_age_s"]:
                    raise ValueError("receipt timestamps invalid")
                if d["result"]["execution_verified"] or d["result"]["protected"] or d["result"]["realized_eur"] is not None:
                    raise ValueError("invalid execution claim")
                check=verify_body(body,p)
                if any(d["result"][x]!=v for x,v in check.items()):raise ValueError("receipt calculation mismatch")
            out.append(d)
        return out

class TransactionalPaperExit(PaperExit):
    """6.3.8 offline one-attempt protocol. Claim before I/O, receipt and terminal
    state in one SQLite transaction. No recovery retry, no real transport.
    Historical PaperExit stays available only for legacy fixture reproduction.
    """
    def __init__(self,path,budget=MAX_DB_BUDGET):
        super().__init__(path,budget)
        try:
            self.db.execute("""CREATE TABLE IF NOT EXISTS quote_attempts (
                k TEXT PRIMARY KEY, claim BLOB NOT NULL, sha TEXT NOT NULL,
                state TEXT NOT NULL CHECK(state IN ('PENDING','RECEIPTED','CENSORED')),
                receipt_id INTEGER UNIQUE,
                CHECK((state='RECEIPTED' AND receipt_id IS NOT NULL) OR
                      (state!='RECEIPTED' AND receipt_id IS NULL)))""")
        except BaseException:
            self.close()
            raise

    def quote(self,k,*,transport=None,clock=time.time,authorized_host=False):
        if transport is None or authorized_host is not False:
            raise PermissionError("transactional 638 is offline fixture only")
        return super().quote(k,transport=transport,clock=clock,authorized_host=False)

    def _claim_quote(self,p,m,start,url,source):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            current=self.position(p.key); state=self._load(p.key)
            if (current!=p or state.first_stop_ts is None or
                state.first_stop_ts!=m.first_stop_ts or start<state.last_seen_now or
                start<state.first_stop_ts or source!="fixture_transport"):
                raise ValueError("invalid or stale claim")
            if (self.db.execute("SELECT 1 FROM quote_attempts WHERE k=?",(p.key,)).fetchone()
                or self.db.execute("SELECT 1 FROM receipts WHERE k=?",(p.key,)).fetchone()):
                raise ValueError("one attempt per stop; no retry or replacement")
            claim=canonical(dict(position=p.key,position_sha=digest(canonical(vars(p))),
                                 stop_ts=state.first_stop_ts,started=start,request=url,source=source))
            self.db.execute("INSERT INTO quote_attempts VALUES(?,?,?,'PENDING',NULL)",
                            (p.key,claim,digest(claim)))
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise

    def _save_receipt(self,k,payload,body):
        # The parent has already begun IMMEDIATE; both writes commit/rollback together.
        row=self.db.execute("SELECT claim,sha,state FROM quote_attempts WHERE k=?",(k,)).fetchone()
        if row is None or row[2]!="PENDING" or digest(row[0])!=row[1]:
            raise ValueError("missing, terminal or corrupt claim")
        claim=json.loads(row[0]); meta=json.loads(payload)
        if any(claim[x]!=meta[x] for x in ("position","stop_ts","started","request","source")):
            raise ValueError("receipt does not bind to claim")
        if claim["position_sha"]!=digest(canonical(vars(self.position(k)))):
            raise ValueError("claim position changed")
        rid=self.db.execute("INSERT INTO receipts(k,meta,body,sha) VALUES (?,?,?,?)",
                            (k,payload,body,digest(payload+body))).lastrowid
        if self.db.execute("UPDATE quote_attempts SET state='RECEIPTED',receipt_id=? WHERE k=? AND state='PENDING'",
                           (rid,k)).rowcount!=1:
            raise ValueError("attempt changed")

    def censor_interrupted(self,k):
        """Caller must first establish worker death/exclusive interrupted session.
        No automatic timeout-based takeover. Idempotent; fences late receipt.
        """
        self.db.execute("BEGIN IMMEDIATE")
        try:
            self.position(k);m=self._load(k)
            row=self.db.execute("SELECT claim,sha,state FROM quote_attempts WHERE k=?",(k,)).fetchone()
            if row is None or digest(row[0])!=row[1] or json.loads(row[0])["stop_ts"]!=m.first_stop_ts:
                raise ValueError("invalid interrupted claim")
            if row[2]=="RECEIPTED":raise ValueError("receipt already committed")
            m.gap_detected=True;self._save(m)
            self.db.execute("UPDATE quote_attempts SET state='CENSORED' WHERE k=? AND state='PENDING'",(k,))
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise

    def audit_attempts(self):
        """Read-only consistency check; use with exclusive/quiescent snapshot."""
        result={}
        for k,b,sha,state,rid in self.db.execute("SELECT k,claim,sha,state,receipt_id FROM quote_attempts ORDER BY k"):
            if digest(b)!=sha:raise ValueError("claim digest mismatch")
            c=json.loads(b);p=self.position(k);m=self._load(k)
            if (c["position"]!=k or c["position_sha"]!=digest(canonical(vars(p))) or
                c["stop_ts"] is None or c["stop_ts"]!=m.first_stop_ts or
                c["request"]!=url_for(p) or c["source"]!="fixture_transport" or
                number(c["started"])<m.first_stop_ts):
                raise ValueError("claim identity mismatch")
            ids=[i for i, in self.db.execute("SELECT id FROM receipts WHERE k=? ORDER BY id",(k,))]
            receipts=self.audit_receipts(k)
            if state=="RECEIPTED":
                if ids!=[rid] or len(receipts)!=1:raise ValueError("receipt cardinality/ID mismatch")
                r=receipts[0]; v=r["result"]
                if (any(c[x]!=r[x] for x in ("position","stop_ts","started","request","source")) or
                    v["status"] not in ("REJECTED","FIXTURE_QUOTE_STRUCTURAL") or
                    any(v.get(x) is not False for x in ("execution_verified","protected","verified_simulable","entries_authorized","market_freshness_verified")) or
                    v.get("realized_eur") is not None or v.get("net_eur") is not None):
                    raise ValueError("invalid transactional receipt")
            elif state not in ("PENDING","CENSORED") or ids or rid is not None:
                raise ValueError("invalid incomplete attempt")
            if state=="CENSORED" and not m.gap_detected:raise ValueError("censored gap erased")
            result[k]=state
        if {k for k, in self.db.execute("SELECT DISTINCT k FROM receipts")}-set(result):
            raise ValueError("receipt without claim")
        return result
