"""Read-only, bounded GET calculation. Provider route is not executable liquidity."""
import json, time, urllib.request, urllib.parse, urllib.error
from exit_guard import integer
SOL="So11111111111111111111111111111111111111112"
BASE="https://transaction-v1.raydium.io/compute/swap-base-in"
ALPHABET=set("123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz")

def valid_mint(m): return isinstance(m,str) and 32<=len(m)<=44 and set(m)<=ALPHABET
def raw(v):
    if type(v) is str and v.isascii() and v.isdigit() and len(v)<=20:v=int(v)
    if not integer(v) or v>=2**64:raise ValueError("invalid units")
    return v

def fetch(url):
    with urllib.request.urlopen(urllib.request.Request(url,headers={"User-Agent":"Brain633-read-only"}),timeout=5) as r:
        body=r.read(1024**2+1)
        if len(body)>1024**2:raise ValueError("oversized response")
        return json.loads(body)

def pair(mint,out,amount,reader=fetch):
    if not valid_mint(mint) or not valid_mint(out) or mint==out:raise ValueError("invalid mint")
    amount=raw(amount)
    q=urllib.parse.urlencode(dict(inputMint=mint,outputMint=out,amount=amount,slippageBps=200,txVersion="V0"))
    start=time.time()
    r=reader(BASE+"?"+q)
    d=r.get("data") or {}
    if (r.get("success") is not True or d.get("inputMint")!=mint or d.get("outputMint")!=out
        or raw(d.get("inputAmount"))!=amount or d.get("swapType")!="BaseIn" or d.get("slippageBps")!=200
        or not isinstance(d.get("routePlan"),list) or not 1<=len(d["routePlan"])<=16):
        raise ValueError("quote identity/route mismatch")
    out_raw=raw(d.get("outputAmount")); minimum=raw(d.get("otherAmountThreshold"))
    if minimum>out_raw:raise ValueError("invalid threshold")
    return dict(input_mint=mint,output_mint=out,input_raw=amount,out_raw=out_raw,minimum_out_raw=minimum,
                provider_route_reported=True,request_started_at=start,observed_at=time.time(),
                liquidity_verified=False,cost_raw=None,market_data_age=None,execution_verified=False)

def roundtrip(mint,base_amount_raw,reader=fetch):
    result=dict(status="UNKNOWN",entry_authorized=False,execution_verified=False,net_quote_raw=None)
    try:
        # Use minimum received units to test conservative hypothetical reverse size.
        buy=pair(SOL,mint,base_amount_raw,reader)
        result["buy"]=buy
        sell=pair(mint,SOL,buy["minimum_out_raw"],reader)
        result["sell"]=sell
        result.update(status="PROVIDER_QUOTE_ONLY",gross_min_return_raw=sell["minimum_out_raw"])
    except urllib.error.HTTPError as e:result["error"]="HTTP_"+str(e.code)
    except (OSError,ValueError,TypeError,KeyError,AttributeError) as e:result["error"]=type(e).__name__
    return result
