"""Pure PAPER filter policy. Safe to import in the read-only market process."""
from R61_MARKET_SCHEMA import num
import json, math
# key, default, comparison, upper bound
SPEC={}
for k,v,op,hi in [('effective_wsol',50,'min',1e12),('insider_pct',5,'max',100),('lp_locked_pct',95,'min',100),('lp_days',30,'min',1e6),('developer_pct',5,'max',100),('top10_pct',25,'max',100),('holders',100,'min',1e12),('age_minutes',5,'min',1e12),('max_age_minutes',None,'max',1e12),('volume5',1000,'min',1e15),('volume60',10000,'min',1e15),('buys5',10,'min',1e12),('sells5',5,'min',1e12),('buy_slippage',2,'max',100),('sell_slippage',3,'max',100),('price_impact',2,'max',100),('fee_pct',2,'max',100),('data_age',30,'max',1e9),('sources',2,'min',100),('slot_skew',0,'max',1e12)]: SPEC[k]=(v,op,hi)
for k in 'mint_authority freeze_authority token2022 honeypot linked_wallets rug_pull native_buy native_sell full_sell crash_guard ai suspicious_tx'.split(): SPEC[k]=(True,'bool',None)
def defaults(profile):
 return {k:{'value':v,'mode':'required' if profile=='PRO' or k=='effective_wsol' else 'warning'} for k,(v,_,_) in SPEC.items()}
def validate(p,filters):
 if p not in ('STANDARD','PRO','CUSTOM') or set(filters)!=set(SPEC):raise ValueError('profile/schema')
 for k,f in filters.items():
  v,op,hi=SPEC[k]; m=f['mode']; x=f['value']
  if m not in ('required','warning','off') or (p=='PRO' and m!='required'):raise ValueError(k)
  if op=='bool':
   if x is not True:raise ValueError(k+' use mode')
  elif x is None and k=='max_age_minutes':pass
  else:
   if isinstance(x,bool):raise ValueError(k)
   num(x,0,hi)
def evaluate(filters,evidence):
 results={}; blocked=False
 for k,f in filters.items():
  if f['mode']=='off' or f['value'] is None:results[k]='OFF';continue
  x=evidence.get('age_minutes' if k=='max_age_minutes' else k); op=SPEC[k][1]
  if op=='bool': ok=x is True
  else:
   try:
    if isinstance(x,bool):raise ValueError()
    x=num(x,0,SPEC[k][2]); v=float(f['value']);ok=x>=v if op=='min' else x<=v
   except (TypeError,ValueError,OverflowError):ok=False
  results[k]='PASS' if ok else ('VETO' if f['mode']=='required' else 'WARNING');blocked |= results[k]=='VETO'
 return not blocked,results
