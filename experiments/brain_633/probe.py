"""One bounded read-only market/RPC probe; never connects a wallet or creates a transaction."""
import argparse,json,time,urllib.request,urllib.error
from pathlib import Path
from quote_probe import roundtrip,valid_mint

URL="https://api.mainnet.solana.com"
def rpc(method,params):
    if method not in {"getAccountInfo","getTokenLargestAccounts","getTokenSupply","getTransaction"}:
        raise ValueError("read-only methods only")
    req=urllib.request.Request(URL,data=json.dumps(dict(jsonrpc="2.0",id=1,method=method,params=params)).encode(),
                               headers={"Content-Type":"application/json"})
    try:
        with urllib.request.urlopen(req,timeout=5) as r:
            body=r.read(1024**2+1)
            if len(body)>1024**2:raise ValueError("oversized")
            obj=json.loads(body)
        if obj.get("error"):
            err=obj["error"]
            return {"status":"UNKNOWN","rpc_code":err.get("code"),"reason":"unsupported_transaction_version" if err.get("code")==-32015 else "rpc_error"}
        if obj.get("id")!=1 or obj.get("result") is None:return {"status":"UNKNOWN","reason":"missing_result"}
        return {"status":"OBSERVATION_ONLY","result":obj["result"]}
    except urllib.error.HTTPError as e:return {"status":"UNKNOWN","http_status":e.code,"retry_after":e.headers.get("Retry-After")}
    except (OSError,ValueError,TypeError) as e:return {"status":"UNKNOWN","reason":type(e).__name__}

def transaction_observation(signature):
    """One bounded lookup, no version escalation or retries. Unsupported is censored."""
    if not isinstance(signature,str) or not signature:raise ValueError("invalid signature")
    r=rpc("getTransaction",[signature,{"encoding":"json","commitment":"finalized","maxSupportedTransactionVersion":0}])
    return {"signature":signature,"status": "OBSERVATION_ONLY" if r.get("status")=="OBSERVATION_ONLY" else "CENSORED",
            "evidence":r,"execution_verified":False,"entry_authorized":False}

def probe(mint,amount):
    out={"mint":mint,"started_at":time.time(),"entry_authorized":False,"holders_verified":False,
         "authorities_verified":False,"execution_verified":False,"observations":{}}
    if not valid_mint(mint):raise ValueError("invalid mint")
    for method,params in [("getAccountInfo",[mint,{"encoding":"jsonParsed","commitment":"finalized"}]),
                          ("getTokenLargestAccounts",[mint,{"commitment":"finalized"}]),
                          ("getTokenSupply",[mint,{"commitment":"finalized"}])]:
        item=rpc(method,params);out["observations"][method]=item
        if item.get("http_status")==429:
            out["rpc_remaining"]="censored_rate_limit";break
        time.sleep(1)
    out["roundtrip"]=roundtrip(mint,amount)
    out["finished_at"]=time.time()
    return out

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("mint");p.add_argument("--hypothetical-lamports",type=int,required=True);p.add_argument("--out",type=Path,required=True)
    a=p.parse_args()
    if not 0<a.hypothetical_lamports<2**64:p.error("invalid size")
    result=probe(a.mint,a.hypothetical_lamports)
    with a.out.open("x") as f:json.dump(result,f,indent=2)
