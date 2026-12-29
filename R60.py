"""Offline synthetic replay integration. No market release or LIVE."""
from R59 import Manager, defaults, evaluate, validate, SPEC
from R58 import BASE, bot, num
import json, math, time
class Integrated(Manager):
 def tick(self,event,quotes):
  if not isinstance(event,str) or not event or not isinstance(quotes,dict): raise ValueError('event')
  for mint,q in quotes.items():
   if not mint.startswith('TEST_') or q.get('baseToken',{}).get('address')!=mint: raise ValueError('Synthetic only')
   num(q['priceUsd'],1e-15,1e15)
  def f(s):
   if s['stopped'] or s['mode']=='PRO' or event in s['seen']: return []
   out=[]; audit=[]
   for k,x in s['strategies'].items():
    if x['profile']=='PRO': continue
    st=x['state'];st['cash']=s['cash'];c=dict(BASE,buy_usd=x['buy'],risk_only_mode=not x['enabled'])
    def gate(m,u):
     ok,results=evaluate(x['filters'],quotes[m].get('evidence',{}));audit.append(dict(strategy=k,mint=m,results=results,profile=x['profile']))
     occupied=any(m in y['state']['positions'] for y in s['strategies'].values())
     return ok and x['enabled'] and not occupied,'R60 synthetic policy '+('PASS' if ok else 'VETO')
    ev,_=bot.step(st,c,quotes,risk_checker=gate);s['cash']=num(st['cash'],0,1e12)
    out.extend(dict(strategy=k,mode=x['profile'],event=e,synthetic=True) for e in ev)
   s['history'].extend(out);s['seen'].append(event);s.setdefault('decisions',[]).extend(audit);return out
  try:return self.change(f)
  except Exception:self.stop(True);raise
 def configure(self,k,profile,filters):
  validate(profile,filters)
  def f(s):
   x=s['strategies'][k]
   if x['state']['positions'] and profile!=x['profile']:raise ValueError('Najpierw zamknij pozycje')
   x.update(profile=profile,filters=filters);s.setdefault('policy_audit',[]).append(dict(strategy=k,profile=profile,filters=filters))
  self.change(f)
