"""Read-only cross-check of a bounded sample of recorded logs and mint accounts."""
import json,urllib.request,urllib.error,time
from pathlib import Path
from analyze_capture import PROGRAM,payloads,decode
URL="https://api.mainnet.solana.com"
def rpc(method,params):
 if method not in {"getTransaction","getAccountInfo","getTokenLargestAccounts","getTokenSupply"}:raise ValueError("read-only rule")
 body=json.dumps({"jsonrpc":"2.0","id":1,"method":method,"params":params}).encode()
 req=urllib.request.Request(URL,data=body,headers={"Content-Type":"application/json"})
 with urllib.request.urlopen(req,timeout=8) as r:
  data=json.load(r)
 if data.get("error"):raise RuntimeError("RPC error "+str(data["error"])[:160])
 return data.get("result")
def main():
 rows=[json.loads(l) for l in Path("evidence/live_sample/decoded.jsonl").open()]
 births=[r for r in rows if r["source"]=="solana_finalized_logs" and r["kind"]=="create"]
 trade=next(r for r in rows if r["kind"]=="trade" and r["quote_asset_status"]=="native_sol_consistent")
 result=[]
 for r in [*births[:2],trade]:
  try:
   tx=rpc("getTransaction",[r["signature"],{"encoding":"json","commitment":"finalized","maxSupportedTransactionVersion":0}])
   if tx is None:raise ValueError("transaction unavailable")
   logs=tx["meta"]["logMessages"];decoded=[]
   for idx,p in payloads(logs):
    e=decode(p)
    if idx==r["log_index"] and e is not None:decoded.append(e)
   matched=(tx["slot"]==r["slot"] and tx["meta"]["err"] is None and r["signature"] in tx["transaction"]["signatures"]
      and any(e["mint"]==r["mint"] and e["kind"]==r["kind"] and e["source_ts_unix"]==r["source_ts_unix"] for e in decoded))
   result.append({"method":"getTransaction","kind":r["kind"],"signature":r["signature"],"mint":r["mint"],"matched_log_identity":matched})
  except Exception as e:result.append({"method":"getTransaction","signature":r["signature"],"error":type(e).__name__,"detail":str(e)[:160]})
  time.sleep(.25)
 # Bounded audit of one actual newborn; account state is observed later, not entry-time proof.
 if births:
  m=births[0]["mint"]
  for method,params in [("getAccountInfo",[m,{"encoding":"jsonParsed","commitment":"finalized"}]),
                        ("getTokenLargestAccounts",[m,{"commitment":"finalized"}]),
                        ("getTokenSupply",[m,{"commitment":"finalized"}])]:
   try:
    obj=rpc(method,params)
    result.append({"method":method,"mint":m,"observation_only":True,"response":obj})
   except Exception as e:result.append({"method":method,"mint":m,"error":type(e).__name__,"detail":str(e)[:160]})
   time.sleep(.25)
 Path("evidence/rpc_sample_crosscheck.json").write_text(json.dumps(result,indent=2)+"\n")
 print(json.dumps([{k:v for k,v in row.items() if k!="response"}|({"response_received":row["response"] is not None} if "response" in row else {}) for row in result],indent=2))
if __name__=="__main__":main()
