"""Observational metrics derived from captured SOL-consistent trades only."""
from pathlib import Path
import json
from collections import defaultdict, Counter
from decimal import Decimal
def main():
 p=Path("evidence/live_sample")
 rows=[json.loads(l) for l in (p/"decoded.jsonl").read_text().splitlines()]
 trades=defaultdict(list);births={}
 for r in rows:
  if r["source"]!="solana_finalized_logs" or r["quote_asset_status"]!="native_sol_consistent":continue
  if r["kind"]=="create":births[r["mint"]]=r["source_ts_unix"]
  if r["kind"]=="trade" and r["token_amount"]>0 and r["sol_amount_field"]>0:trades[r["mint"]].append(r)
 results=[]
 for mint,data in sorted(trades.items()):
  buys=[r for r in data if r["is_buy"]];sells=[r for r in data if not r["is_buy"]]
  s=sum(r["sol_amount_field"] for r in data);units=sum(r["token_amount"] for r in data)
  # Unadjusted aggregate for the observed events ONLY. Do not infer decimals or the entire market.
  birth=births.get(mint);postbirth=[r for r in data if birth is not None and 0<=r["source_ts_unix"]-birth<=180]
  results.append({"mint":mint,"observed_trades":len(data),"observed_buys":len(buys),"observed_sells":len(sells),
    "distinct_buying_accounts_observed":len({r["user"] for r in buys}),
    "gross_buy_lamports_observed":sum(r["sol_amount_field"] for r in buys),
    "gross_sell_lamports_observed":sum(r["sol_amount_field"] for r in sells),
    "sample_vwap_lamports_per_raw_base_unit":str(Decimal(s)/Decimal(units)),
    "onchain_creation_in_sample":birth,"trades_with_source_age_le_180s":len(postbirth),
    "risk_verified":False,"coverage_verified":False,"entry_authorized":False})
 sigs=Counter();slots=set()
 for line in (p/"solana.jsonl").open():
  r=json.loads(line);v=r.get("data",{})
  if r["kind"]=="frame" and v.get("method")=="logsNotification":
   q=v["params"]["result"];sigs[q["value"]["signature"]]+=1;slots.add(q["context"]["slot"])
 result={"data_status":"sample_only_not_continuous", "native_sol_trades":sum(len(x) for x in trades.values()),
         "native_sol_trade_mints":len(trades),"native_sol_creations":len(births),
         "native_sol_mints_with_birth_and_trade":sum(bool(x["trades_with_source_age_le_180s"]) for x in results),
         "unique_transaction_signatures":len(sigs),"duplicate_tx_notifications":sum(sigs.values())-len(sigs),
         "distinct_slots_observed":len(slots),"min_slot":min(slots) if slots else None,"max_slot":max(slots) if slots else None,
         "metrics":results,"strict_entries":0}
 Path("evidence/market_metrics.json").write_text(json.dumps(result,sort_keys=True,indent=2)+"\n")
 print(json.dumps({k:v for k,v in result.items() if k!="metrics"},indent=2))
if __name__=="__main__":main()
