"""Decode public chain observations; no fills, no quote, no wallet access.

Schema facts from pump-fun/pump-public-docs/idl/pump.json,
commit e244b35ba70864c029411e81ed1bbd4dee4d2926, blob 62c20458667fe0f1e86bebb683ecb39984dd60b0.
"""
from __future__ import annotations
from collections import Counter
import argparse,base64,datetime,hashlib,json,re,struct
from pathlib import Path
PROGRAM="6EF8rrecthR5Dkzon8Nwu78hRvfCKubJ14M5uBEwF6P"
SOL_MINT="So11111111111111111111111111111111111111112"
DEFAULT_MINT="11111111111111111111111111111111"
DISCS={bytes([189,219,127,211,78,230,97,238]):"trade",
       bytes([27,114,169,77,222,235,99,118]):"create",
       bytes([95,114,97,156,212,46,152,8]):"complete"}
ALPHABET="123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
INVOKE=re.compile(r"Program (\S+) invoke \[(\d+)\]$")
RESULT=re.compile(r"Program (\S+) (?:success|failed.*)$")
def canon(x):return json.dumps(x,ensure_ascii=True,sort_keys=True,separators=(",",":"),allow_nan=False).encode()
def b58(b):
 n=int.from_bytes(b,"big");prefix=len(b)-len(b.lstrip(b"\0"));out=""
 while n:n,r=divmod(n,58);out=ALPHABET[r]+out
 return "1"*prefix+out
class Reader:
 def __init__(self,data):self.raw=data;self.off=0
 def read(self,n):
  if n<0 or self.off+n>len(self.raw):raise ValueError("truncated event")
  b=self.raw[self.off:self.off+n];self.off+=n;return b
 def u64(self):return struct.unpack("<Q",self.read(8))[0]
 def i64(self):return struct.unpack("<q",self.read(8))[0]
 def u32(self):return struct.unpack("<I",self.read(4))[0]
 def u8(self):return self.read(1)[0]
 def boolean(self):
  x=self.u8()
  if x not in (0,1):raise ValueError("invalid Borsh boolean")
  return bool(x)
 def key(self):return b58(self.read(32))
 def string(self):
  n=self.u32()
  if n>16384:raise ValueError("oversized string")
  return self.read(n).decode("utf-8",errors="strict")
def decode(payload):
 data=base64.b64decode(payload,validate=True)
 kind=DISCS.get(data[:8])
 if not kind:return None
 r=Reader(data[8:]);out={"kind":kind,"quote_asset_status":"unknown","schema_tail":"unknown"}
 if kind=="trade":
  out.update(mint=r.key(),sol_amount_field=r.u64(),token_amount=r.u64(),is_buy=r.boolean(),user=r.key(),
   source_ts_unix=r.i64(),virtual_sol_reserves_field=r.u64(),virtual_token_reserves=r.u64(),
   real_sol_reserves_field=r.u64(),real_token_reserves=r.u64())
  try:
   r.key();out["fee_bps"]=r.u64();out["fee_field"]=r.u64();r.key();out["creator_fee_bps"]=r.u64();out["creator_fee_field"]=r.u64()
   r.boolean();r.u64();r.u64();r.u64();r.i64()
   out["ix_name"]=r.string();out["mayhem_mode"]=r.boolean()
   for _ in range(4):r.u64()
   n=r.u32()
   if n>1024:raise ValueError("shareholder vector exceeds cap")
   r.read(n*34)
   out["quote_mint"]=r.key();out["quote_amount"]=r.u64();out["virtual_quote_reserves"]=r.u64();out["real_quote_reserves"]=r.u64()
   for _ in range(5):r.u64()
   out["schema_tail"]="exact_current_layout" if r.off==len(r.raw) else "trailing_fields_unknown"
  except (ValueError,UnicodeDecodeError):out["schema_tail"]="legacy_or_truncated_tail"
 elif kind=="create":
  # Token metadata is hostile/untrusted text. Don't use it in decisions or outputs.
  r.string();r.string();r.string()
  out.update(mint=r.key(),bonding_curve=r.key(),user=r.key(),creator=r.key(),source_ts_unix=r.i64(),
    virtual_token_reserves=r.u64(),virtual_sol_reserves_field=r.u64(),real_token_reserves=r.u64(),token_total_supply=r.u64())
  try:
   out["token_program"]=r.key();out["mayhem_mode"]=r.boolean();r.boolean();out["quote_mint"]=r.key();out["virtual_quote_reserves"]=r.u64()
   r.u64();r.boolean();r.u8()
   out["schema_tail"]="exact_current_layout" if r.off==len(r.raw) else "trailing_fields_unknown"
  except (ValueError,UnicodeDecodeError):out["schema_tail"]="legacy_or_truncated_tail"
 else:
  out.update(user=r.key(),mint=r.key(),bonding_curve=r.key(),source_ts_unix=r.i64())
  try:
   out["quote_mint"]=r.key();out["schema_tail"]="exact_current_layout" if r.off==len(r.raw) else "trailing_fields_unknown"
  except ValueError:out["schema_tail"]="legacy_or_truncated_tail"
 # Only classify explicitly identified wrapped/native SOL in the current layout.
 if out["schema_tail"]=="exact_current_layout" and out.get("quote_mint") in (SOL_MINT,DEFAULT_MINT):
  # Official COIN_CREATION docs identify default curve quote mint as SOL.
  # Trade event also needs consistency between quote and legacy SOL fields.
  consistent = (kind=="complete" or out.get("virtual_quote_reserves")==out.get("virtual_sol_reserves_field"))
  if kind=="trade":
   consistent = consistent and out.get("quote_amount")==out.get("sol_amount_field") and out.get("real_quote_reserves")==out.get("real_sol_reserves_field")
  out["quote_asset_status"]="native_sol_consistent" if consistent else "sol_field_mismatch"
 elif out["schema_tail"]=="exact_current_layout" and "quote_mint" in out:out["quote_asset_status"]="other_quote_mint"
 return out
def payloads(logs):
 stack=[];found=[]
 for pos,line in enumerate(logs):
  a=INVOKE.fullmatch(line)
  if a:
   if int(a.group(2))!=len(stack)+1:raise ValueError("inconsistent invocation depth")
   stack.append(a.group(1));continue
  b=RESULT.fullmatch(line)
  if b:
   if not stack or stack[-1]!=b.group(1):raise ValueError("inconsistent invocation stack")
   stack.pop();continue
  if line.startswith("Program data: ") and stack and stack[-1]==PROGRAM:
   found.append((pos,line[14:]))
 if stack:raise ValueError("unclosed invocation stack")
 return found
def verify_rows(path):
 prior="0"*64;seq=0
 with path.open("rb") as stream:
  for line in stream:
   row=json.loads(line);digest=row.pop("digest")
   if row["seq"]!=seq or row["prev"]!=prior or hashlib.sha256(canon(row)).hexdigest()!=digest:
    raise ValueError(f"journal corruption: {path.name}, sequence {seq}")
   seq+=1;prior=digest;yield row
def utc_seconds(s):return datetime.datetime.fromisoformat(s).timestamp()
def analyze(directory,output):
 summary=json.loads((directory/"capture_summary.json").read_text())
 for s in summary:
  if hashlib.sha256((directory/(s["source"]+".jsonl")).read_bytes()).hexdigest()!=s["sha256"]:raise ValueError("capture digest mismatch")
 stats=Counter();seen=set();mints=set();births=set();portal_births=set();source_mints={};latencies=[]; trade_mints=set()
 with output.open("x",encoding="utf-8") as f:
  for source in ("solana","portal"):
   prior=None
   for row in verify_rows(directory/(source+".jsonl")):
    kind=row["kind"];stats[source+"_"+kind]+=1
    if kind!="frame":continue
    x=row["data"]
    if not isinstance(x,dict):stats[source+"_invalid_frame"]+=1;continue
    if source=="portal":
     if x.get("txType")=="create" and isinstance(x.get("mint"),str) and isinstance(x.get("signature"),str):
      k=("portal",x["signature"],x["mint"])
      if k in seen:stats["portal_duplicate"]+=1;continue
      seen.add(k);portal_births.add(x["mint"])
      f.write(json.dumps({"source":"portal","kind":"create_notice","mint":x["mint"],"signature":x["signature"],"receipt_utc":row["utc"],"source_ts_unix":None})+"\n")
      stats["portal_create_notices"]+=1
     continue
    if x.get("method")!="logsNotification":continue
    try:
     result=x["params"]["result"];value=result["value"];signature=value["signature"];slot=result["context"]["slot"];logs=value["logs"]
     if not isinstance(signature,str) or not isinstance(logs,list) or not all(isinstance(s,str) for s in logs):raise ValueError()
    except (KeyError,TypeError,ValueError):stats["malformed_notification"]+=1;continue
    stats["log_notifications"]+=1
    elapsed=utc_seconds(row["utc"])
    if prior is not None and elapsed-prior>15:stats["notification_gap_gt15"]+=1
    prior=elapsed
    if value.get("err") is not None:stats["failed_tx"]+=1;continue
    if any("Log truncated" in l for l in logs):stats["truncated_notification"]+=1;continue
    try:parts=payloads(logs)
    except ValueError:stats["stack_rejected"]+=1;continue
    for pos,payload in parts:
     key=(signature,pos)
     if key in seen:stats["duplicate_log_event"]+=1;continue
     try:e=decode(payload)
     except (ValueError,UnicodeDecodeError,struct.error):stats["malformed_program_data"]+=1;continue
     if e is None:stats["unrecognized_pump_event"]+=1;continue
     seen.add(key);mints.add(e["mint"]);stats["decoded_"+e["kind"]]+=1
     if e["kind"]=="create":births.add(e["mint"])
     if e["kind"]=="trade":trade_mints.add(e["mint"])
     stats[e["quote_asset_status"]]+=1;stats[e["schema_tail"]]+=1
     if isinstance(e.get("source_ts_unix"),int):
      delta=elapsed-e["source_ts_unix"]
      if 0<=delta<86400:latencies.append(delta)
      else:stats["timestamp_outside_window"]+=1
     e.update(source="solana_finalized_logs",signature=signature,slot=slot,log_index=pos,receipt_utc=row["utc"],
          strict_entry_authorized=False,valuation_executable=False)
     f.write(json.dumps(e,sort_keys=True)+"\n")
 latencies.sort()
 return {"stats":dict(stats),"solana_unique_mints":len(mints),"solana_create_mints":len(births),
         "solana_trade_mints":len(trade_mints),"portal_create_mints":len(portal_births),
         "overlap_creation_mints":len(births&portal_births),"source_event_to_receipt_delta_s_approx":
         {"n":len(latencies),"median":latencies[len(latencies)//2] if latencies else None,
          "p95":latencies[min(len(latencies)-1,int(.95*len(latencies)))] if latencies else None},
          "strict_paper_entries":0,"verified_fills":0,"capture_coverage_proven":False,"note":"No independent completeness denominator, security audits, exact-sized round-trip quotes or continuous coverage."}
def main():
 ap=argparse.ArgumentParser();ap.add_argument("directory",type=Path);ap.add_argument("--out",type=Path,required=True);a=ap.parse_args()
 result=analyze(a.directory,a.out)
 print(json.dumps(result,indent=2))
if __name__=="__main__":main()
