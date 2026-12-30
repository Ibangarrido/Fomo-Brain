"""Finite, keyless, read-only capture for CHAP/MUSE 6.3.2. No trading path."""
from __future__ import annotations
import asyncio, json, os, hashlib, time, argparse, datetime
from pathlib import Path
import websockets

PROGRAM="6EF8rrecthR5Dkzon8Nwu78hRvfCKubJ14M5uBEwF6P"
SOURCES={
 "solana":{"url":"wss://api.mainnet.solana.com","request":{"jsonrpc":"2.0","id":1,"method":"logsSubscribe","params":[{"mentions":[PROGRAM]},{"commitment":"finalized"}]}},
 "portal":{"url":"wss://pumpportal.fun/api/data","request":{"method":"subscribeNewToken"}}
}
def canonical(x):
 return json.dumps(x,ensure_ascii=True,sort_keys=True,separators=(",",":"),allow_nan=False).encode()
def iso():
 return datetime.datetime.now(datetime.timezone.utc).isoformat()
class Journal:
 def __init__(self,path,max_bytes):
  self.path=path;self.f=path.open("xb");self.previous="0"*64;self.seq=0;self.size=0;self.max_bytes=max_bytes
 def append(self,kind,data):
  body={"seq":self.seq,"utc":iso(),"mono_ns":time.monotonic_ns(),"kind":kind,"data":data,"prev":self.previous}
  digest=hashlib.sha256(canonical(body)).hexdigest();row={**body,"digest":digest}
  line=canonical(row)+b"\n"
  if self.size+len(line)>self.max_bytes:
   raise OverflowError("capture size cap")
  self.f.write(line);self.size+=len(line);self.seq+=1;self.previous=digest
  if self.seq%64==0: self.f.flush();os.fsync(self.f.fileno())
 def close(self):
  self.f.flush();os.fsync(self.f.fileno());self.f.close()
async def capture_source(source,output,seconds,max_frames,max_bytes):
 spec=SOURCES[source];start=time.monotonic();end=start+seconds
 j=Journal(output/(source+".jsonl"),max_bytes);frames=0;ack=False;timeouts=0;reconnects=0;errors=[];stop="duration";connected_s=0
 try:
  j.append("start",{"source":source,"endpoint":spec["url"],"request":spec["request"],"duration_s":seconds})
  while time.monotonic()<end and frames<max_frames and reconnects<3:
   attempt_begin=time.monotonic();opened=None
   try:
    async with websockets.connect(spec["url"],open_timeout=min(8,max(1,end-time.monotonic())),close_timeout=2,max_size=1024*1024,max_queue=64,ping_interval=20,ping_timeout=10) as ws:
     opened=time.monotonic()
     j.append("connected",{"attempt":reconnects+1})
     await ws.send(json.dumps(spec["request"]))
     while time.monotonic()<end and frames<max_frames:
      try: raw=await asyncio.wait_for(ws.recv(),min(5,max(0.01,end-time.monotonic())))
      except asyncio.TimeoutError:
       timeouts+=1;j.append("no_frame_timeout",{"seconds":5,"note":"not proof no trades occurred"});continue
      try: x=json.loads(raw)
      except (json.JSONDecodeError,UnicodeDecodeError):
       j.append("malformed",{"length":len(raw)});continue
      if source=="solana" and isinstance(x,dict) and x.get("id")==1:
       if type(x.get("result")) is int:ack=True
       else:raise RuntimeError("RPC rejected subscription")
      if source=="portal" and isinstance(x,dict) and "successfully subscribed" in str(x.get("message","")).lower():ack=True
      j.append("frame",x);frames+=1
     if frames>=max_frames:stop="frame_cap"
     break
   except OverflowError:
    stop="byte_cap";break
   except (OSError,ValueError,RuntimeError,asyncio.TimeoutError,websockets.exceptions.WebSocketException) as exc:
    errors.append({"type":type(exc).__name__,"detail":str(exc)[:160]})
    reconnects+=1
    try:j.append("disconnect",{"error":errors[-1],"attempt":reconnects})
    except OverflowError:stop="byte_cap";break
    if reconnects<3:
     await asyncio.sleep(min(2**reconnects,max(0,end-time.monotonic())))
   finally:
    if opened is not None:connected_s+=max(0,time.monotonic()-opened)
  if reconnects>=3:stop="reconnect_cap"
  try:j.append("end",{"reason":stop,"frames":frames,"ack":ack})
  except OverflowError:pass
 finally:j.close()
 raw=output/(source+".jsonl")
 return {"source":source,"duration_requested_s":seconds,"wall_elapsed_s":round(time.monotonic()-start,3),"connected_duration_s_approx":round(connected_s,3),"ack":ack,"frames":frames,"read_timeouts":timeouts,"disconnects":reconnects,"errors":errors,"stop":stop,"bytes":raw.stat().st_size,"sha256":hashlib.sha256(raw.read_bytes()).hexdigest(),"hash_chain_tail":j.previous,"coverage_proven":False}
async def run(output,seconds,max_frames,max_bytes):
 output.mkdir(parents=True,exist_ok=False)
 rows=await asyncio.gather(*(capture_source(source,output,seconds,max_frames,max_bytes) for source in SOURCES))
 (output/"capture_summary.json").write_text(json.dumps(rows,indent=2)+"\n")
 print(json.dumps(rows,indent=2))
def main():
 ap=argparse.ArgumentParser()
 ap.add_argument("--out",type=Path,required=True)
 ap.add_argument("--seconds",type=int,default=45)
 ap.add_argument("--max-frames",type=int,default=10000)
 ap.add_argument("--max-mib",type=int,default=64)
 args=ap.parse_args()
 if not 1<=args.seconds<=86400 or not 1<=args.max_frames<=1000000 or not 1<=args.max_mib<=256:raise ValueError("invalid bounded capture limits")
 asyncio.run(run(args.out,args.seconds,args.max_frames,args.max_mib*1024*1024))
if __name__=="__main__":main()
