"""Offline multi-source evidence intake. No network calls or release."""
import json, hashlib, time
from R61 import MarketReplay, address, normalize
SOURCES=('DexScreener','GeckoTerminal','Raydium','Helius','Alchemy','Solana','RugCheck','Birdeye','Jupiter','FluxRPC')
class MultiSource(MarketReplay):
 def ingest(self,source,mint,raw):
  if source not in SOURCES: raise ValueError('source')
  address(mint)
  if not isinstance(raw,bytes) or len(raw)>524288: raise ValueError('size')
  obj=json.loads(raw,parse_constant=lambda x: (_ for _ in ()).throw(ValueError(x)))
  if not isinstance(obj,(dict,list)):raise ValueError('schema')
  digest=hashlib.sha256(raw).hexdigest()
  def f(s):
   records=s.setdefault('research_reports',[])
   if any(r['source']==source and r['mint']==mint and r['sha256']==digest for r in records):return False
   if len(records)>=1000:raise ValueError('report limit')
   records.append(dict(source=source,mint=mint,sha256=digest,received=time.time(),qualified=False,payload=obj));return True
  return self.change(f)
 def scan_local(self,raw,received):
  # Only the existing market adapter may drive simulated execution.
  return self.replay(raw,received)
