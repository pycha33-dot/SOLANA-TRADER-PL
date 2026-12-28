"""Read-only Jupiter V2 quote evidence. No wallet, signing or execution."""
import time, urllib.parse, hashlib, json
from decimal import Decimal
from R61_MARKET_SCHEMA import address
USDC='EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v'
def raw(x):
 if not isinstance(x,str) or not x.isascii() or not x.isdigit() or not 0<int(x)<2**64:raise ValueError('amount')
 return int(x)
def validate(q,a,b,n,now):
 if not isinstance(q,dict) or not 0<=now-q['received']<=30:raise ValueError('stale quote')
 d=q['data']
 if q['sha256']!=hashlib.sha256(json.dumps(d,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest():raise ValueError('quote digest')
 if d.get('inputMint')!=a or d.get('outputMint')!=b or raw(d['inAmount'])!=n or d.get('transaction') not in (None,'') or d.get('errorCode') or not d.get('router'):raise ValueError('quote identity')
 return raw(d['outAmount'])
def get(fetch,key,a,b,n,stopped,slippage_bps=None,metis_only=False):
 address(a);address(b)
 if stopped():raise ValueError('STOP')
 params=dict(inputMint=a,outputMint=b,amount=str(n))
 if metis_only:params.update(excludeRouters='jupiterz,dflow,okx',swapMode='ExactIn')
 if slippage_bps is not None:
  if type(slippage_bps) is not int or not 0<=slippage_bps<=10000:raise ValueError('slippage')
  params['slippageBps']=slippage_bps
 d=fetch('https://api.jup.ag/swap/v2/order?'+urllib.parse.urlencode(params),{'x-api-key':key})
 if stopped():raise ValueError('STOP')
 from R39_DIAGNOSTIC import classify
 label=classify(d)
 if label:raise ValueError(label)
 q=dict(data=d,received=time.time(),sha256=hashlib.sha256(json.dumps(d,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest())
 validate(q,a,b,n,time.time());return q

def collect(capture,state,keys,fetch,stopped,side="both",on_attempt=None,available=None,max_calls=None,schedule=None,on_sell=None):
 out={}; calls=0; key=keys.get('Jupiter',{}).get('key'); start=time.monotonic()
 if not key:return out
 def one(a,b,n,slippage_bps=None,partial=False,metis_only=False):
  nonlocal calls
  if time.monotonic()-start>(16 if side=='sell' and available is not None and available()>10 else 8) or stopped() or (max_calls is not None and calls>=max_calls) or (available is not None and available()<1):raise ValueError('budget')
  calls+=1
  if side=='sell' and schedule is not None:schedule.sell_attempt(a,partial)
  if metis_only:return get(fetch,key,a,b,n,stopped,slippage_bps=slippage_bps,metis_only=True)
  return get(fetch,key,a,b,n,stopped) if slippage_bps is None else get(fetch,key,a,b,n,stopped,slippage_bps=slippage_bps)
 # Open positions first. Only exact quantities are quoted; no linear extrapolation.
 targets=[]
 for x in state['strategies'].values():
  if side=='buy':break
  for m,p in x['state']['positions'].items():
   r=p.get('r8',{}); n=r.get('raw_qty')
   if not isinstance(n,int) or n<=0:continue
   sizes={n}
   if state.get('r16'):
    # First get the full-position quote; next TP is calculated from that
    # quote even when the pinned pool is absent from discovery.
    pass
   else:
    for i,t in enumerate(r['exit']['take_profit']):
     if i not in r['done']:sizes.add(min(n,int(Decimal(r['initial_raw'])*Decimal(str(t['sell_pct']))/100)))
   for size in sizes:
    if size>0:targets.append((size!=n,m,size))
 from R22_CYCLE import rotate_targets
 manual={m for x in state['strategies'].values() for m,p in x['state']['positions'].items() if p.get('r34_close_requested')}
 ordered=rotate_targets(targets,capture.get('exit_cursor',0))
 if schedule is not None:ordered.sort(key=lambda t:(t[0],t[1] not in manual,schedule.sell_last.get(t[1],-1)))
 else:ordered.sort(key=lambda t:(t[0],t[1] not in manual))
 positions={m:p for x in state['strategies'].values() for m,p in x['state']['positions'].items()}
 def partial_tp(m,p):
  try:
   from R16_PRO import exit_value
   r=p['r8'];n=r['raw_qty'];ex=r['exit'];entry=Decimal(str(p['entry']))
   full=out[m]['sell'][str(n)]
   from R17_EXIT import pinned_route
   pin=state.get('pool_pins',{}).get(m)
   if pin and not p.get('r24_flexible_route') and not pinned_route(full,m,pin):return
   price=Decimal(exit_value(full,m,n,time.time()))/1000000/Decimal(r['qty'])
   peak=max(Decimal(r['peak']),price);gain=(price/entry-1)*100
   emergency=(gain<=-Decimal(str(ex['stop_loss_pct'])) or
    ((peak/entry-1)*100>=Decimal(str(ex['trailing_activation_pct'])) and price<=peak*(1-Decimal(str(ex['trailing_distance_pct']))/100)) or
    time.time()-r['opened']>=ex['max_hold_min']*60)
   if emergency or m in manual:return
   from R35_EXIT import target_raw,residual
   if residual(r):return
   for i,t in enumerate(ex['take_profit']):
    if i not in r['done'] and gain>=Decimal(str(t['gain_pct'])):
     size=target_raw(r,i)
     if size<=0:continue
     if size<n:out[m]['sell'][str(size)]=one(m,USDC,size,partial=True)
     break
  except (ValueError,KeyError,TypeError,ArithmeticError,OSError):return
 for partial,m,size in ordered:
  if stopped():return out
  if max_calls is not None and calls>=max_calls:break
  if available is not None and available()<1:break
  p=positions[m]
  if on_sell and schedule and not partial and not schedule.eligible_sell(m,p):continue
  try:
   proof=one(m,USDC,size,partial=partial)
   if on_sell and state.get('r16'):
    from R16_PRO import exit_value
    from R17_EXIT import pinned_route
    exit_value(proof,m,size,time.time())
    pin=state.get('pool_pins',{}).get(m)
    if not pin or (not p.get('r24_flexible_route') and not pinned_route(proof,m,pin)):raise ValueError('Inna pula SELL')
   out.setdefault(m,{}).setdefault('sell',{})[str(size)]=proof
   if state.get('r16') and not partial and m not in manual:partial_tp(m,p)
   if on_sell and not partial:
    on_sell(m,out[m])
    if schedule:schedule.feedback(m,p,'Poprawne kwotowanie pełnej ilości',True)
  except Exception as exc:
   if on_sell and schedule and not partial:
    from R38_EXIT import diagnostic
    schedule.feedback(m,p,diagnostic(exc),False)
   continue
 if side=='sell' or targets:return out
 # At most one eligible reserve-backed candidate per cycle, exact configured USD amount.
 from R22_CYCLE import rotate
 items=rotate(capture.get('enrichment',{}).items(),capture.get('buy_cursor',0))
 held={m for x in state['strategies'].values() for m in x['state']['positions']}
 # Diagnostic quotes may precede lock proof. Admission still requires it.
 # Prioritize actual matching reserves and the best known strategy metrics.
 from R17_PRIORITY import counts
 if state.get('r16'):
  by_pair={r['pairAddress']:r for r in capture.get('pairs',[])}
  def rank(item):
   pair,info=item;fields=info['fields']; reserve=fields.get('effective_wsol',{})
   bad,neg=counts(by_pair.get(pair,{}),state,time.time(),reserve,fields)
   return (not __import__('R59_MAX').replay_ready(reserve,time.time()),bad,not reserve.get('structure',{}).get('lp_custody'),neg)
  from R50_SCHEDULER import eligible_hint
  h=capture.get('route_hint54');h=h if eligible_hint(h,capture.get('pairs',[]),time.time()) else None
  items.sort(key=lambda item:((not __import__('R59_MAX').replay_ready(item[1]['fields'].get('effective_wsol',{}),time.time())),(not h or (item[0],item[1]['mint'])!=(h['pair'],h['mint'])),(schedule.buy_attempts.get(item[1]['mint'],-1) if schedule else -1),rank(item)))
 for pair,item in items:
  m=item['mint']
  if m in held:continue
  reserve=item['fields'].get('effective_wsol',{})
  replay=state.get('r16') and __import__('R59_MAX').replay_ready(reserve,time.time())
  if state.get('r16') and (pair not in by_pair or by_pair[pair]['baseToken']['address']!=m):continue
  if side=='buy' and not state.get('r16') and not reserve.get('structure',{}).get('lp_custody'):continue
  from R12_CONTROL import reserve_ok
  strategies=list(state['strategies'].items())
  if state.get('r16') and h and (pair,m)==(h['pair'],h['mint']):
   def amount_match(kv):
    try:return int(Decimal(str(kv[1]['buy']))*1000000)!=h['amount']
    except (ValueError,TypeError,KeyError,ArithmeticError):return True
   strategies.sort(key=amount_match)
  for k,x in strategies:
   if not x['enabled'] or 'definition' not in x:continue
   from R19_POLICY import custom,flexible
   replay_only=replay and not flexible(x)
   if replay_only and int(Decimal(str(x['buy']))*1000000)!=reserve['route28_diagnostic']['in_usdc']:continue
   if state.get('r16') and reserve.get('structure',{}).get('veto') and not flexible(x):continue
   relaxed=state.get('r16') and custom(x)
   if not relaxed or x['filters']['effective_wsol']['mode']=='required':
    if not 0<=time.time()-reserve.get('received',0)<=30 or not reserve_ok(reserve,x['filters']['effective_wsol']['value']):continue
   if state.get('r16'):
    from R61_MARKET_SCHEMA import normalize
    from R19_ENRICH import apply as apply_enrichment
    from R19_POLICY import rules
    from R6_SETTINGS import eligible,DEFAULT
    try:
     row=by_pair[pair];q=normalize(json.dumps([row]).encode(),capture['received_unix'],time.time())[m]
     from R9_METRICS import enrich
     from copy import deepcopy
     enrich({'r9_samples':{pair:deepcopy(state.get('r9_samples',{}).get(pair,[]))}},{m:q},capture['received_unix'])
     apply_enrichment({m:q},{pair:item},time.time())
     if not eligible(q,state.get('scanner',DEFAULT),time.time()):continue
     if not replay_only and any(a['status']=='VETO' or (a['status']=='MISSING' and a['field'] in {'risk_score','wallet_roi_30d_pct','wallet_win_rate_pct','wallet_closed_trades','wallet_max_drawdown_pct','smart_wallets','signal_age_sec','entry_price_drift_pct'}) for a in rules(x,q)):continue
     from R21_QUALIFY import known_veto
     if not replay_only and known_veto(x,q,time.time()):continue
     md=item['fields'].get('mint_decimals',{}).get('value',reserve.get('structure',{}).get('mint',{}).get('decimals'))
     if type(md) is not int or not 0<=md<=18:continue
    except (KeyError,ValueError,TypeError):continue
   from R19_POLICY import capacity
   if m in x['state'].get('seen',[]) or (state.get('r16') and capacity(state,k,x) is not None):continue
   n=int(Decimal(str(x['buy']))*1000000)
   if n<=0:continue
   if available is not None and available()<2:
    out.setdefault(m,{})['diagnostic']='Jupiter: oczekiwanie na budżet dwóch kwotowań';return out
   if on_attempt:on_attempt()
   if schedule is not None:schedule.buy_attempt(m)
   try:
    from R21_QUALIFY import slippage_cap
    cap=slippage_cap(x) if state.get('r16') else None
    strict_route=bool(state.get('r16') and not flexible(x))
    buy=one(USDC,m,n,cap,metis_only=strict_route); qty=validate(buy,USDC,m,n,time.time())
    if state.get('r16'):
     from R16_PRO import quote_leg
     from R22_CYCLE import entry_pool
     quote_leg(buy,time.time())
     if not flexible(x) and not entry_pool(buy,m,pair):
      out.setdefault(m,{})['diagnostic']='Jupiter: kwotowanie BUY innej puli';return out
    sell=one(m,USDC,qty,cap,metis_only=strict_route)
    out.setdefault(m,{}).setdefault('buy',{})[str(n)]=dict(buy=buy,sell=sell)
   except Exception as exc:
    from R15_API import explain
    out.setdefault(m,{})['diagnostic']='Jupiter: '+explain(exc)
   return out
 return out
