"""Declarative PAPER execution; missing evidence never becomes a signal."""
from decimal import Decimal, ROUND_HALF_UP
from copy import deepcopy
import datetime
from R56_RULES import validate, OPS, number
from R71_R2_RULES import inspect_rules
from R59 import evaluate
from R19_ENRICH import reserve_floor
from R58 import BASE, bot
from R11_PAPER_QUOTES import validate as quote_validate, USDC
D=lambda x: Decimal(str(x))
def money(x): return D(x).quantize(D('.000001'),rounding=ROUND_HALF_UP)
def step(s,k,x,quotes,permitted,now,*,process_exits=True):
 day=datetime.datetime.fromtimestamp(now,datetime.timezone.utc).date().isoformat()
 d=validate(x['definition']); st=x['state']; positions=st['positions']; events=[]
 def emit(kind,m,p,price,value,pnl,reason):
  events.append(dict(strategy=k,day=day,event=[kind,p['symbol'],m,float(price),float(value),float(pnl),reason],market_verified=False,paper=True,pair=p.get('r33_pool') or s.get('pool_pins',{}).get(m),entry_pool=p.get('r33_entry_pool'),entry_price=p.get('entry'),entry_time=p.get('r8',{}).get('opened')))
 def cost(q,notional,side):
  return bot.paper_execution_cost(BASE,q['liquidity']['usd'],float(notional),side=side,price_usd=float(q['priceUsd']))
 for m,p in (list(positions.items()) if process_exits else []):
  if m not in quotes or 'r8' not in p:continue
  q=quotes[m]
  if s.get('r16') and s.get('pool_pins',{}).get(m)!=q['pairAddress']:continue
  r=p['r8']; ex=r['exit']; entry=D(p['entry'])
  if s.get('r16'):
   # Exit trigger uses executable-size net quote, never indicative scanner price.
   try:
    from R16_PRO import exit_value
    from R17_EXIT import pinned_route
    full_proof=q['paper_quotes']['sell'][str(r['raw_qty'])]
    if not p.get('r24_flexible_route') and not pinned_route(full_proof,m,q['pairAddress']):continue
    full=exit_value(full_proof,m,r['raw_qty'],__import__('time').time())
    price=D(full)/1000000/D(r['qty'])
    if not price.is_finite() or price<=0:continue
    from R33_MARK import record
    record(p,full_proof,full)
   except (ValueError,KeyError,TypeError,ArithmeticError):continue
  else:price=D(q['priceUsd'])
  peak=max(D(r['peak']),price);r['peak']=str(peak);p['last_price']=float(price)
  gain=(price/entry-1)*100
  from R35_EXIT import target_raw,residual
  reason=None
  if p.get('r34_close_requested') and (not s.get('r16') or full_proof['received']>=p['r34_close_requested']):reason='MANUAL'
  elif s.get('r16') and residual(r):reason='DUST'
  elif gain<=-D(ex['stop_loss_pct']):reason='SL'
  elif ex.get('break_even_after_tp',0)>0 and all(i in r['done'] for i in range(ex['break_even_after_tp'])) and price<=entry:reason='BREAK_EVEN'
  elif (peak/entry-1)*100>=D(ex['trailing_activation_pct']) and price<=peak*(1-D(ex['trailing_distance_pct'])/100):reason='TRAILING'
  elif now-r['opened']>=ex['max_hold_min']*60:reason='TIME'
  targets=[(None,D(r['qty']),reason)] if reason else [(i,min(D(r['qty']),D(r['initial_qty'])*D(t['sell_pct'])/100),'TP'+str(i+1)) for i,t in enumerate(ex['take_profit']) if i not in r['done'] and gain>=D(t['gain_pct'])]
  if s.get('r16'):targets=[t for t in targets if t[0] is None or target_raw(r,t[0])>0][:1]
  for i,qty,why in targets:
   remaining=D(r['qty']);qty=min(qty,remaining)
   if qty<=0:continue
   if 'raw_qty' not in r:break # legacy estimates require explicit migration
   raw_qty=target_raw(r,i) if s.get('r16') and i is not None else r['raw_qty'] if qty==remaining else int(D(r['raw_qty'])*qty/remaining)
   if raw_qty<=0:continue
   try:
    proof=q['paper_quotes']['sell'][str(raw_qty)]
    if s.get('r16'):
     from R16_PRO import exit_value
     from R17_EXIT import pinned_route
     if not p.get('r24_flexible_route') and not pinned_route(proof,m,q['pairAddress']):break
     output=exit_value(proof,m,raw_qty,__import__('time').time())
    else:output=quote_validate(proof,m,USDC,raw_qty,__import__('time').time())
   except (ValueError,KeyError,TypeError,ArithmeticError):break
   qty=remaining if raw_qty==r['raw_qty'] else remaining*D(raw_qty)/D(r['raw_qty'])
   basis=D(r['basis']) if qty==remaining else min(D(r['basis']),money(D(r['initial_basis'])*qty/D(r['initial_qty'])))
   proceeds=money(D(output)/1000000);pnl=proceeds-basis
   r['raw_qty']-=raw_qty
   s['cash']=float(money(s['cash'])+proceeds);r['qty']=str(remaining-qty);r['basis']=str(D(r['basis'])-basis);p['qty']=float(D(r['qty']));p['spent']=float(D(r['basis']))
   if i is not None:r['done'].append(i)
   emit('SELL_'+why,m,p,D(output)/1000000/qty,proceeds,pnl,('PAPER ograniczona weryfikacja • ' if p.get('paper_policy')=='LIMITED_VERIFICATION' else '')+'Jupiter PAPER quote '+proof['sha256'])
   if r['raw_qty']==0:del positions[m];break
 # Original SOL risk budget cannot silently be converted to USD. Explicit USD limit required.
 from R34_MANUAL import pending
 if pending(s):return events
 limit=x.get('daily_loss_usd')
 if not x['enabled'] or not number(limit,.01,1e9):return events
 pro=s.get('r16') is True
 if not pro and (x['profile']=='PRO' or s['mode']=='PRO'):return events
 if pro and (s['mode']!='PRO' or x.get('profile')!='PRO'):return events
 day=datetime.datetime.fromtimestamp(now,datetime.timezone.utc).date().isoformat()
 daily=sum((D(e['event'][5]) for e in s['history']+events if e.get('strategy')==k and e.get('day')==day and (e['event'][0].startswith('SELL') or e['event'][0]=='WRITE_OFF_PAPER')),D(0))
 if daily<=-D(limit):return events
 for m,q in quotes.items():
  if q.get('exit_only') or m not in permitted or len(positions)>=d['execution']['max_positions'] or any(m in y['state']['positions'] for y in s['strategies'].values()) or m in st.get('seen',[]):continue
  from R19_POLICY import custom,assessment,rules,quote_check,flexible
  relaxed=pro and custom(x)
  from R12_CONTROL import audit
  if not relaxed and audit(q,x['filters'],now)['blockers']:continue
  if not relaxed and not reserve_floor(q,now,x['filters']['effective_wsol']['value']):continue
  if relaxed:
   if assessment(x,q,__import__('time').time())[0]:continue
  elif pro:
   from R16_PRO import check
   if not check(x,q,__import__('time').time()):continue
  elif not evaluate(x['filters'],q['evidence'])[0]:continue
  if pro and not relaxed:
   from R16_PRO import strict_rules
   rule_results=strict_rules(x,q,now)
  else:rule_results=rules(x,q) if relaxed else inspect_rules(d,q)
  if not all(a['status']=='PASS' for a in rule_results):continue
  if x.get('r44_cap_pct') is not None:
   from R44_PROFILES import size_ok
   if not size_ok(s,x):continue
  spent=money(x['buy']);price=D(q['priceUsd']);fee=cost(q,spent,'buy')
  if spent<=0 or spent>money(s['cash']) or fee is None:continue
  impact=spent/max(D(q['liquidity']['usd'])/2,D(1)) *100
  if impact>D(d['execution']['max_price_impact_pct']) or (not relaxed and D(fee)*100>D(d['execution']['max_slippage_pct'])):continue
  n=int(spent*1000000)
  try:
   proof=q['paper_quotes']['buy'][str(n)]; raw_qty=quote_validate(proof['buy'],USDC,m,n,__import__('time').time()); back=quote_validate(proof['sell'],m,USDC,raw_qty,__import__('time').time())
   if (D(n)-D(back))*100/D(n)>D(d['execution']['max_slippage_pct']):continue
   if pro:
    from R16_PRO import quote_fields
    f=quote_fields(proof,m,n,__import__('time').time())
    if max(f['buy_slippage'],f['sell_slippage'])>d['execution']['max_slippage_pct'] or f['price_impact']>d['execution']['max_price_impact_pct']:continue
  except (ValueError,KeyError,TypeError):continue
  snap=q.get('_decoded_snapshot')
  from R12_CONTROL import Snapshot
  if relaxed:
   try: _,dec=quote_check(x,q,__import__('time').time())
   except (ValueError,KeyError,TypeError,ArithmeticError):continue
  else:
   if type(snap) is not Snapshot:continue
   if (snap.usdc_in,snap.tokens_out,snap.usdc_back)!=(n,raw_qty,back):continue
   dec=snap.decimals
  from R12_CONTROL import price_usd
  qty=D(raw_qty)/(10**dec)
  execution=price_usd(n,raw_qty,dec)
  if not flexible(x) and abs(execution/price-1)*100>D(d['execution']['max_slippage_pct']):continue
  price=execution
  if pro:
   commit_now=__import__('time').time()
   if 'scanner' in s:
    from R6_SETTINGS import eligible
    if not eligible(q,s['scanner'],commit_now):continue
   if relaxed:
    if assessment(x,q,commit_now)[0] or not all(a['status']=='PASS' for a in rules(x,q)):continue
   else:
    from R16_PRO import check,strict_rules
    if not check(x,q,commit_now) or not all(a['status']=='PASS' for a in strict_rules(x,q,commit_now)):continue
  if '_capture_received' in q and not 0<=__import__('time').time()-q['_capture_received']<=30:continue
  p=dict(symbol=q['baseToken']['symbol'],entry=float(price),last_price=float(price),qty=float(qty),spent=float(spent),r8=dict(raw_qty=raw_qty,initial_raw=raw_qty,qty=str(qty),initial_qty=str(qty),basis=str(spent),initial_basis=str(spent),peak=str(price),opened=now,exit=deepcopy(d['exit']),done=[]))
  p['r33_pool']=q['pairAddress']
  from R33_MARK import record,entry_pool
  p['r33_entry_pool']=entry_pool(proof['buy'],m)
  record(p,proof['sell'],back)
  from R25_RULE_MODES import disabled_indices
  if relaxed or disabled_indices(x):
   from R19_POLICY import disabled
   p['paper_policy']='LIMITED_VERIFICATION';p['disabled_filters']=disabled(x);p['r24_flexible_route']=flexible(x);p['r24_rules_enabled']=x.get('r24_rules_enabled',True);p['disabled_rules']=[dict(index=i,**d['rules'][i]) for i in disabled_indices(x)]
  positions[m]=p;s['cash']=float(money(s['cash'])-spent);st.setdefault('seen',[]).append(m);emit('BUY',m,p,price,spent,0,('PAPER ograniczona weryfikacja • '+','.join(p['disabled_filters'])+' • ' if p.get('paper_policy')=='LIMITED_VERIFICATION' else '')+'Jupiter PAPER quote '+proof['buy']['sha256']+' / '+proof['sell']['sha256']);break
 return events
