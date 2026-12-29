"""Offline replay of DexScreener-shaped market captures. No network release."""
import hashlib,json,time,math
from R60 import Integrated, evaluate, num, BASE, bot
from R61_MARKET_SCHEMA import ALPHABET, WSOL, address, normalize
class MarketReplay(Integrated):
 def tick(self,*args):raise PermissionError('Use capture replay')
 def replay(self,raw,received):
  try:
   quotes=normalize(raw,received,time.time());event=hashlib.sha256(raw).hexdigest()
   def f(s):
    if s['stopped'] or s['mode']=='PRO' or event in s['seen']:return []
    out=[];audit=[];pins=s.setdefault('pool_pins',{})
    for mint,q in quotes.items():
     if mint in pins and pins[mint]!=q['pairAddress']:raise ValueError('pool changed')
     pins[mint]=q['pairAddress']
    for k,x in s['strategies'].items():
     if x['profile']=='PRO':continue
     st=x['state'];st['cash']=s['cash'];c=dict(BASE,buy_usd=x['buy'],risk_only_mode=not x['enabled'])
     def gate(m,u):
      ok,results=evaluate(x['filters'],quotes[m]['evidence']);audit.append(dict(strategy=k,mint=m,results=results,profile=x['profile']))
      return ok and x['enabled'] and not any(m in y['state']['positions'] for y in s['strategies'].values()),'R61 replay estimate'
     ev,_=bot.step(st,c,quotes,risk_checker=gate);s['cash']=num(st['cash'],0,1e12)
     out.extend(dict(strategy=k,mode=x['profile'],event=e,synthetic=False,market_verified=False,replay=True) for e in ev)
    s['history'].extend(out);s['seen'].append(event);s.setdefault('decisions',[]).extend(audit);return out
   return self.change(f)
  except Exception:self.stop(True);raise
