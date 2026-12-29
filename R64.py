"""Offline integration: scheduled fixture transport, parsed research and PAPER replay.
No network release. External observations never become verified evidence.
"""
import time,json,hashlib
from R62 import MultiSource,SOURCES
from R63_PARSE import parse
from R63_COLLECTOR import mint_check,decode
from R61 import normalize
from R59 import evaluate
class Runtime(MultiSource):
 def cycle(self,mint,reports,received):
  try:
   mint_check(mint)
   if set(reports)!=set(SOURCES):raise ValueError('incomplete source batch')
   if not 0<=time.time()-received<=30:raise ValueError('stale batch')
   observations={s:parse(s,mint,reports[s]) for s in SOURCES}
   quotes=normalize(reports['DexScreener'],received,time.time())
   if set(quotes)!={mint}:raise ValueError('market binding')
   for s in SOURCES:self.ingest(s,mint,reports[s])
   self.change(lambda state:state.update(last_observations=observations))
   return self.replay(reports['DexScreener'],received)
  except Exception:self.stop(True);raise
 def scheduled(self,mint,transport):
  if self.read()['stopped']:return []
  start=time.time()
  try:
   reports={s:transport(s,mint) for s in SOURCES}
   return self.cycle(mint,reports,start)
  except Exception:self.stop(True);raise
 def balance(self,amount):
  from R58 import num
  amount=num(amount,0,1e9)
  def change(s):
   if not s['stopped'] or s['history'] or any(x['state']['positions'] for x in s['strategies'].values()):raise ValueError('initial balance only')
   s['cash']=amount
  self.change(change)
