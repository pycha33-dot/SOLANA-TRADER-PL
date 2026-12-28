"""Read-only enrichment, bounded requests, no fabricated evidence."""
import time, threading, urllib.parse, math
from R19_CONNECTION import request, probe, goplus,GoPlusError
from R15_API import candles as candle_url,explain,fallback
from R61_MARKET_SCHEMA import address
from R56_RULES import number
from R6_SETTINGS import eligible, DEFAULT
from R61_MARKET_SCHEMA import normalize
import json
from concurrent.futures import ThreadPoolExecutor
from R19_RESERVE_RPC import verify
from R19_RESERVE_EVIDENCE import persist
from R13_DATA import Bars,normalized_score
class Enricher:
 def __init__(self, keys, fetch=request, evidence_home=None):
  self.evidence_home=evidence_home; self.keys=keys; self.fetch=fetch; self.cache={}; self.last={}; self.lock=threading.Lock(); self.cursor=0; self.reserve_last={}; self.reserve_window=-1e9; self.partial={}; self.reserve_attempt={}; self.provider_cursor={}; self.bars=Bars();self.issues={};self.layout18={};self.route_hint=None;self.route_attempt=-1e9
  from R22_CYCLE import SlotHistory
  self.slot_history=SlotHistory(evidence_home)
  from R50_SCHEDULER import Focus
  self.focus50=Focus()
  self.status50={};self.route55={}
  from R40_SMART import Research as SmartResearch
  self.smart36=SmartResearch()
  from R37_WALLET import Research as WalletResearch
  self.wallet37=WalletResearch(evidence_home) if evidence_home is not None else None
  from R37_TREND import Tracker
  self.trend37=Tracker()
  from R29_RESEARCH import Research
  self.research29=Research(evidence_home) if evidence_home is not None else None
 def read(self, provider, key, url, headers=None):
  now=time.monotonic(); ident=(provider,key)
  with self.lock:
   old=self.cache.get(ident)
   if old and now-old[0]<(55 if provider=='GeckoTerminal' else 20):return old[1],old[2]
   if provider != 'Jupiter' and now-self.last.get(provider,-1e9)<3:return None,None
   self.last[provider]=now
  try:d=self.fetch(url,headers)
  except Exception as exc:
   code=getattr(exc,'code',None)
   self.issues[provider]=explain(exc)
   return None,None
  self.issues.pop(provider,None)
  stamp=time.time()
  with self.lock:
   self.cache[ident]=(now,d,stamp)
   if len(self.cache)>512:self.cache.pop(next(iter(self.cache)))
  return d,stamp
 def collect(self, capture, state, stopped, publish=None, on_reserve=None):
  out={}; cfg=state.get('scanner',DEFAULT); now=time.time()
  with self.keys._lock: keys=dict(self.keys._values)
  rows=[r for r in capture['pairs'] if isinstance(r,dict) and isinstance(r.get('baseToken'),dict)]; offset=self.cursor%max(1,len(rows)); self.cursor+=0
  # Batch token metadata once, shared by every strategy and pool.
  jup={}; jt=None
  from R19_POLICY import may_schedule_buy
  if 'Jupiter' in keys and not stopped() and (not any(x.get('state',{}).get('positions') for x in state.get('strategies',{}).values()) or may_schedule_buy(state) or __import__('R36_SMART').relevant(state)):
   mints=[]
   def priority(row):
    try:
     q=next(iter(normalize(json.dumps([row]).encode(),capture['received_unix'],now).values()))
     return not eligible(q,cfg,now,preliminary=True)
    except Exception:return True
   for row in sorted(rows[offset:]+rows[:offset],key=priority):
    try:
     m=address(row['baseToken']['address'])
     if m not in mints:mints.append(m)
    except (KeyError,TypeError,ValueError):continue
   mints=mints[:100]
   def batch_read(batch):
    if stopped():return {}
    if self.evidence_home is not None and (may_schedule_buy(state) or __import__('R36_SMART').relevant(state)):
     from R33_QUEUE import remaining
     if remaining(self.evidence_home/'budget.sqlite3')<3:
      with self.lock:
       old=self.cache.get(('Jupiter',','.join(batch)))
       if not old or time.monotonic()-old[0]>=20:return {}
    data,stamp=self.read('Jupiter',','.join(batch),'https://api.jup.ag/tokens/v2/search?'+urllib.parse.urlencode({'query':','.join(batch)}),{'x-api-key':keys['Jupiter']['key']})
    return {a['id']:(a,stamp) for a in data if isinstance(a,dict) and a.get('id') in batch} if isinstance(data,list) else {}
   with ThreadPoolExecutor(max_workers=3) as pool:
    for result in pool.map(batch_read,[mints[i:i+100] for i in range(0,len(mints),100)]):jup.update(result)
  # Apply batch metadata to every matching pair before slower per-pool reads.
  for row in rows:
   try:
    mint=address(row['baseToken']['address']);pair=address(row['pairAddress'])
    if mint not in jup:continue
    a,stamp=jup[mint]
    from R26_METADATA import report,observed
    fields=report(a,stamp); updated=observed(a,stamp)
    if type(a.get('decimals')) is int and 0<=a['decimals']<=18:fields['mint_decimals']={'value':a['decimals'],'source':'Jupiter','received':stamp}
    for k,v,hi in [('organic_trend_score',a.get('organicScore'),100),('holders',a.get('holderCount'),1e12),('market_cap_usd',a.get('mcap'),1e12)]:
     if updated is not None and number(v,0,hi):fields[k]={'value':v,'source':'Jupiter','received':updated}
    if updated is not None and number(a.get('organicScore'),0,100):
     trend=self.trend37.observe(mint,a['organicScore'],updated,time.time())
     if trend:fields['trend37_observed']={'value':trend,'source':'Jupiter R37 (obserwacja)','received':updated}
    stats=a.get('stats5m') or {}; hour=a.get('stats1h') or {}
    for name,value,lo,hi in [('token_change_5m_pct',stats.get('priceChange'),-100,1e9),('token_buys5',stats.get('numBuys'),0,1e12),('token_sells5',stats.get('numSells'),0,1e12)]:
     if updated is not None and number(value,lo,hi):fields[name]={'value':value,'source':'Jupiter (token)','received':updated}
    for name,window in [('token_volume5',stats),('token_volume60',hour)]:
     b=window.get('buyVolume'); z=window.get('sellVolume')
     if updated is not None and number(b,0,1e12) and number(z,0,1e12):fields[name]={'value':b+z,'source':'Jupiter (token)','received':updated}
    b,z=stats.get('buyVolume'),stats.get('sellVolume')
    if updated is not None and number(b,0) and number(z,0) and z>0:fields['buy_volume_ratio_5m']={'value':b/z,'source':'Jupiter (token)','received':updated}
    out[pair]={'mint':mint,'fields':fields}
   except (KeyError,TypeError,ValueError):continue
  # Fresh cached reports can participate in the initial scheduling phase.
  # Preserve original source timestamp and never transfer data between mints.
  for row in rows:
   try:
    pair=address(row['pairAddress']);mint=address(row['baseToken']['address'])
    previous=self.partial.get(pair,{})
    if previous.get('mint')!=mint:continue
    dest=out.setdefault(pair,{'mint':mint,'fields':{}})['fields']
    for k,v in previous.get('fields',{}).items():
     if k not in ('effective_wsol','reserve_diagnostic') and k not in dest and number(v.get('received')) and 0<=time.time()-v['received']<=30:dest[k]=v.copy()
   except (ValueError,TypeError,KeyError,AttributeError):continue
  if publish:publish(out)
  from R19_POLICY import may_quote_before_rpc
  if on_reserve and (capture.get('buy_cursor',0)%3==1 or any(x.get('enabled') and may_quote_before_rpc(x) for x in state['strategies'].values())):on_reserve(out)
  candidates=[]; seen=set()
  for row in rows:
   try:
    q=next(iter(normalize(json.dumps([row]).encode(),capture['received_unix'],now).values()))
    if eligible(q,cfg,time.time(),preliminary=True) and q['pairAddress'] not in seen:
     candidates.append(row);seen.add(q['pairAddress'])
   except Exception:continue
  from R41_SCHEDULE import useful,reserve_lane
  candidates=[r for r in candidates if useful(r,state)]
  candidates.sort(key=lambda r:(self.reserve_attempt.get(r['pairAddress'],-1e9),-float(r['liquidity']['usd'])))
  # Revisit at most six promising pools, leave the rest for fair rotation.
  from R15_PRIORITY import prioritize
  priority_data=dict(self.partial)
  for pair,item in out.items():
   old=priority_data.get(pair,{})
   priority_data[pair]={'mint':item['mint'],'fields':{**(old.get('fields',{}) if old.get('mint')==item['mint'] else {}),**item['fields']}}
  candidates=prioritize(candidates,self.reserve_last,priority_data,state,now,self.cursor)
  from R42_SCHEDULE import focus
  candidates=focus(candidates,state,self.reserve_last,priority_data,self.reserve_attempt,now,self.cursor)
  candidates=self.focus50.order(candidates,state,self.reserve_last,priority_data,now)
  offset=0;self.cursor+=1
  history_due=bool(self.wallet37 and 'Helius' in keys and __import__('R36_SMART').relevant(state) and self.wallet37.due(time.time()))
  from R52_ACQUISITION import lane56
  from R50_SCHEDULER import eligible_hint
  task=lane56(self.cursor,history_due,eligible_hint(self.route_hint,candidates,time.time()),any(x.get("state",{}).get("positions") for x in state["strategies"].values()))
  rpc_keys=keys
  rpc_capacity=None
  if self.fetch is request and self.evidence_home is not None:
   from R48_RPC_BUDGET import capacity
   ledger=self.evidence_home/'budget.sqlite3'
   rpc_capacity={k:capacity(ledger,k) for k in ('Helius','Alchemy','Chainstack') if k in keys}
   rpc_keys={k:v for k,v in keys.items() if k not in rpc_capacity or rpc_capacity[k]>0}
  def reserve_job(batch):
   from R19_RESERVE_RPC import verify_batch
   from R14_BRIDGE import sizes
   if self.evidence_home is None:return {}
   import R19_CONNECTION
   if task=='history' and not stopped():
    return self.wallet37.collect(candidates,keys,self.fetch,stopped)
   if task=='research' and self.research29 and state.get("r16") and self.fetch is request and R19_CONNECTION._ledger is not None:
    try:
     research=self.research29.run(candidates[:18],keys,self.fetch,stopped,visible=candidates,layout_cache=self.layout18,mint_priority=bool(state.get("scanner",{}).get("mint_proof")),slot_history=self.slot_history)
     if research is not None:return research
    except Exception:return {}
   if not batch:return {}
   hint=self.route_hint
   if task=='reserve' and sum(k in rpc_keys for k in ('Helius','Alchemy','Chainstack'))>=2 and hint and any(r['pairAddress']==hint['pair'] and r['baseToken']['address']==hint['mint'] for r in batch) and time.monotonic()-self.route_attempt>=60:
    self.route_attempt=time.monotonic()
   else:hint=None
   result=verify_batch([(r['pairAddress'],r['baseToken']['address']) for r in batch],rpc_keys,self.fetch,stopped,lambda record:persist(self.evidence_home,record),extended=True,orders={} if state.get("r16") else sizes(batch,state),layout_cache=self.layout18,slot_history=self.slot_history,route_hint=hint,rpc_capacity=rpc_capacity,route_status=self.route55.update if hint else None)
   if hint and any(result.get(hint['pair'],{}).get('effective_wsol',{}).get(k) for k in ('route28_diagnostic','route57_math')) and self.route_hint==hint:self.route_hint=None
   return result
  reserve_pool=ThreadPoolExecutor(max_workers=1)
  # Reuse fresh verified evidence for every matching candidate, not just the rotating job.
  for row in candidates:
   pair=row['pairAddress'];mint=row['baseToken']['address'];old=self.reserve_last.get((pair,mint))
   if old and 0<=time.time()-old['received']<=30:
    out.setdefault(pair,{'mint':mint,'fields':{}})['fields']['effective_wsol']=old.copy()
  self.reserve_attempt={p:t for p,t in self.reserve_attempt.items() if time.monotonic()-t<900}
  pending=[r for r in candidates[offset:]+candidates[:offset] if time.monotonic()-self.reserve_attempt.get(r['pairAddress'],-1e9)>=10]
  # Alternate discovery with exact-quorum refresh of discovered pools.
  # Cache only layout hints; limit memory, never reuse reserve values.
  while len(self.layout18)>300:self.layout18.pop(next(iter(self.layout18)))
  from R50_SCHEDULER import choose_batch,eligible_hint
  pending=choose_batch(pending,self.layout18,self.cursor,rpc_capacity,rpc_keys)
  # Route is an address hint only, not a quote: focus its candidate in
  # an existing batch while it is still visible; no extra provider calls.
  h=self.route_hint
  if eligible_hint(h,candidates,time.time()) and time.monotonic()-self.route_attempt>=60 and sum(k in rpc_keys for k in ('Helius','Alchemy','Chainstack'))>=2:
   target=[r for r in candidates if (r['pairAddress'],r['baseToken']['address'])==(h['pair'],h['mint'])]
   if target and task=='reserve':pending=target # R51: leave account budget for complete route snapshot
  batch=pending[:18] if time.monotonic()-self.reserve_window>=10 else []
  if batch and task!='history' and not stopped():
   self.reserve_window=time.monotonic()
   if task=='reserve' and sum(k in rpc_keys for k in ('Helius','Alchemy','Chainstack'))>=2:
    for r in batch:self.reserve_attempt[r['pairAddress']]=self.reserve_window
  self.status50={'lane':task,'candidates':len(candidates),'batch':len(batch),'focus_turns':self.focus50.turns,'rpc_capacity':rpc_capacity or {},'route_hint':bool(eligible_hint(self.route_hint,candidates,time.time()))}
  # A confirmed, due history page is independent of reserve batch readiness.
  job_ready=bool(history_due) if task=='history' else bool(candidates) if task=='research' else bool(batch)
  self.status50['job_ready']=job_ready
  self.status50['research_candidates']=len(candidates[:18]) if task=='research' else 0
  reserve_future=reserve_pool.submit(reserve_job,batch) if job_ready and not stopped() else None
  if reserve_future and (publish or on_reserve):
   def publish_reserves(f):
    try:
     result=f.result()
     if not stopped():
      update={r['pairAddress']:{'mint':r['baseToken']['address'],'fields':result.get(r['pairAddress'],{})} for r in candidates if r in batch or r['pairAddress'] in result}
      if publish:publish(update)
      if on_reserve:on_reserve(update)
    except Exception:pass
   reserve_future.add_done_callback(publish_reserves)
  def provider_job(provider):
   local={}
   if provider=='GeckoTerminal' and relevant(state) and candidates and not stopped():
    from R25_RULE_MODES import active_rules
    need_bars=any(x.get('enabled') and x.get('definition') and any(r['field']=='pullback_pct' or r['field'] in __import__('R44_METRICS').BAR_FIELDS for r in active_rules(x)) for x in state.get('strategies',{}).values())
    turn=self.provider_cursor.get('gecko40',0)
    self.provider_cursor['gecko40']=turn+1
    if not need_bars or turn%2==0:
     return self.smart36.collect(candidates,keys,self.read,stopped)
   start=self.provider_cursor.get(provider,0)%max(1,len(candidates))
   ordered=candidates[start:]+candidates[:start]
   self.provider_cursor[provider]=start+1
   # Always prioritize the same head candidate for all independent sources.
   # Remaining candidates rotate under the original per-provider budget.
   if batch or candidates:
    head=(batch or candidates)[0] if task=='reserve' else candidates[0]
    ordered=[head]+[r for r in ordered if r is not head]
   for row in ordered:
    if stopped() or time.time()-capture["received_unix"]>28:break
    try:
     mint=address(row['baseToken']['address']); pair=address(row['pairAddress']); q=normalize(json.dumps([row]).encode(),capture['received_unix'],now)[mint]
    except (ValueError,KeyError,TypeError):continue
    fields=local.setdefault(pair,{})
    def put(k,v,source,stamp,lo=0,hi=1e12):
     if number(v,lo,hi):fields[k]={'value':v,'source':source,'received':stamp}
    if provider=='RugCheck':
     # Replace one existing summary call with the full report on the current
     # priority pool. Use an independent cache ID; never use LP as proof.
     full=bool((batch or candidates) and row is (batch or candidates)[0] and self.cursor%2==0)
     d,t=self.read('RugCheck',mint+('-full48' if full else ''),'https://api.rugcheck.xyz/v1/tokens/'+mint+'/report'+('' if full else '/summary'))
     if isinstance(d,dict):
      put('risk_score',normalized_score(d),'RugCheck',t,0,100)
      if full:
       from R48_LP_REPORT import pool_pct
       put('rugcheck_pool_lp_report48',pool_pct(d,mint,pair),'RugCheck (raport puli)',t,0,100)
      # Aggregate LP percentage is not proof of lock for this specific pool.
      put('rugcheck_lp_report_pct',d.get('lpLockedPct'),'RugCheck',t,0,100)
    if provider=='GoPlus Labs':
     if True:
      try:
       ident=('GoPlus Labs',mint); old=self.cache.get(ident); tick=time.monotonic()
       if old and tick-old[0]<20:gd,gt=old[1:]
       elif tick-self.last.get('GoPlus Labs',-1e9)>=3:
        self.last['GoPlus Labs']=tick
        from R15B_API import automatic
        gd=automatic(self,keys,mint,goplus,GoPlusError,fallback)
        self.issues.pop(provider,None)
        gt=time.time()
        with self.lock:self.cache[ident]=(tick,gd,gt)
       else:gd,gt=None,None
       if isinstance(gd,dict):
        from R16_RISK_REPORT import goplus_negative
        flags=goplus_negative(gd)
        fields['goplus_negative']={'value':flags,'source':'GoPlus Labs','received':gt}
        put('goplus_total_supply',float(gd['total_supply']),'GoPlus Labs',gt)
      except GoPlusError as err:self.gp_mode='NIEDOSTĘPNE';self.issues[provider]=str(err)
      except (ValueError,TypeError,KeyError, OSError):pass
    if provider=='Birdeye':
     if 'Birdeye' in keys and 'pullback_pct' not in fields:
      end=int(time.time())//60*60
      bd,bt=self.read('Birdeye',pair+'-history',candle_url(pair,end),{'X-API-KEY':keys['Birdeye']['key'],'x-chain':'solana'})
      try:
       if bd.get('success') is True:
        candles=[[a.get('unix_time',a.get('unixTime')),a['o'],a['h'],a['l'],a['c'],a.get('v_usd',a.get('v'))] for a in bd['data']['items']]
        peak=self.bars.peak('Birdeye',pair,mint,candles,bt)
        if peak:put('pullback_pct',max(0,100*(1-float(q['priceUsd'])/peak)),'Birdeye',bt,0,100)
      except (AttributeError,TypeError,KeyError,ValueError):pass
     if 'Birdeye' in keys and 'pullback_pct' not in fields and not stopped() and time.time()-now<=60:
      bd,bt=self.read('Birdeye',mint,'https://public-api.birdeye.so/defi/price?address='+mint,{'X-API-KEY':keys['Birdeye']['key'],'x-chain':'solana'})
      if isinstance(bd,dict) and bd.get('success') is True and isinstance(bd.get('data'),dict):
       put('birdeye_price_usd',bd['data'].get('value'),'Birdeye',bt)
    if provider=='GeckoTerminal':
     from R44_METRICS import bars
     from R25_RULE_MODES import active_rules
     hour_due=any(x.get('enabled') and any(r['field'] in ('pullback_24h_pct','pullback_72h_pct','support_1h_min','breakout_1h_pct','volume_ratio_1h') for r in active_rules(x)) for x in state['strategies'].values()) and q['evidence'].get('age_minutes',0)>=1440 and self.cursor%3==0
     need_new=any(x.get('enabled') and any(r['field'] in __import__('R44_METRICS').BAR_FIELDS for r in active_rules(x)) for x in state['strategies'].values())
     if ('pullback_pct' not in fields or need_new) and not stopped() and time.time()-now<=60:
      unit='hour' if hour_due else 'minute'
      d,t=self.read('GeckoTerminal',pair+'-r44-'+unit,'https://api.geckoterminal.com/api/v2/networks/solana/pools/'+pair+'/ohlcv/'+unit+'?aggregate=1&limit='+('73' if hour_due else '61')+'&currency=usd&token=base')
      try:
       candles=d['data']['attributes']['ohlcv_list']
       if not hour_due:
        peak=self.bars.peak('GeckoTerminal',pair,mint,candles,t)
        if peak is not None and 'pullback_pct' not in fields:put('pullback_pct',max(0,100*(1-float(q['priceUsd'])/peak)),'GeckoTerminal',t,0,100)
       for k,v in bars(candles,t,3600 if hour_due else 60,float(q['priceUsd'])).items():
        put(k,v,'GeckoTerminal R44 OHLCV',t)
      except (TypeError,KeyError,ValueError,AttributeError):pass
    if publish and fields and not stopped():publish({pair:{'mint':mint,'fields':fields.copy()}})
   return local
  from R36_SMART import relevant
  deferred_wallet_seeds=[]
  with ThreadPoolExecutor(max_workers=6) as workers:
   jobs=[workers.submit(provider_job,p) for p in ['RugCheck', 'GoPlus Labs', 'Birdeye', 'GeckoTerminal']]
   from concurrent.futures import as_completed
   for job in as_completed(jobs):
    try:result=job.result()
    except Exception:continue
    for pair,fields in result.items():
     if self.wallet37 and 'Helius' in keys and not stopped() and 'smart36_report' in fields:
      # Do not let the observation worker acquire the archive lock just
      # before a scheduled Helius page. Seed after the existing page ends.
      if task=='history' and reserve_future:deferred_wallet_seeds.append(fields['smart36_report'])
      else:self.wallet37.seed_gecko(fields['smart36_report'],time.time())
     target=out.setdefault(pair,{'mint':next(r['baseToken']['address'] for r in candidates if r['pairAddress']==pair),'fields':{}})['fields']
     for k,v in fields.items():
      if k not in target or v.get("received",0)>target[k].get("received",0):target[k]=v
    if publish:publish({pair:{'mint':next(r['baseToken']['address'] for r in candidates if r['pairAddress']==pair),'fields':fields} for pair,fields in result.items()})
  try:
   if reserve_future:
    results=reserve_future.result()
    for row in candidates:
     if row not in batch and row['pairAddress'] not in results:continue
     pair=row['pairAddress'];mint=row['baseToken']['address'];fields=results.get(pair,{})
     out.setdefault(pair,{'mint':mint,'fields':{}})['fields'].update(fields)
     if 'effective_wsol' in fields:
      out[pair]['fields'].pop('reserve_diagnostic',None)
      self.reserve_last[(pair,mint)]=fields['effective_wsol'].copy()
     elif 'reserve_diagnostic' in fields:
      self.reserve_last.pop((pair,mint),None)
      out[pair]['fields'].pop('effective_wsol',None)
      self.partial.get(pair,{}).get('fields',{}).pop('effective_wsol',None)
      if fields['reserve_diagnostic'].get('reason','').startswith('Odroczono: limit 100 kont'):
       self.reserve_attempt.pop(pair,None)
      self.reserve_last.pop((pair,mint),None)
      out[pair]['fields'].pop('effective_wsol',None)
      self.partial.get(pair,{}).get('fields',{}).pop('effective_wsol',None)
    self.reserve_last={k:v for k,v in self.reserve_last.items() if 0<=time.time()-v['received']<=30}
  finally:reserve_pool.shutdown(wait=True)
  for report in deferred_wallet_seeds:
   if not stopped():self.wallet37.seed_gecko(report,time.time())
  # Merge only individually fresh observations; never revive expired evidence.
  tick=time.time()
  for row in rows:
   pair=row.get('pairAddress'); mint=row.get('baseToken',{}).get('address')
   if not pair or not mint:continue
   item=out.setdefault(pair,{'mint':mint,'fields':{}})
   old=self.partial.get(pair,{})
   if old.get('mint')==mint:
    for k,v in old.get('fields',{}).items():
     if k=='effective_wsol' and 'reserve_diagnostic' in item['fields']:continue
     if k not in item['fields'] and number(v.get('received')) and 0<=tick-v['received']<=30:item['fields'][k]=v.copy()
   item['fields']={k:v for k,v in item['fields'].items() if k=='reserve_diagnostic' or (number(v.get('received')) and 0<=tick-v['received']<=30)}
   if 'effective_wsol' not in item['fields'] and 'reserve_diagnostic' not in item['fields']:
    item['fields']['reserve_diagnostic']={'status':'VETO','reason':'Oczekiwanie na świeży zbiorczy odczyt RPC'}
   self.partial[pair]={'mint':mint,'fields':{k:v.copy() for k,v in item['fields'].items() if k!='reserve_diagnostic'}}
  self.partial={k:v for k,v in self.partial.items() if any(number(a.get('received')) and 0<=tick-a['received']<=30 for a in v['fields'].values())}

  return out

def history_peak(rows,now):
 if not isinstance(rows,list) or len(rows)<60:return None
 if any(not isinstance(r,(list,tuple)) or len(r)!=6 or not all(number(x,0,1e15) for x in r) for r in rows):return None
 rows=sorted(rows,key=lambda r:r[0]); rows=[r for r in rows if r[0]+60<=now][-60:]
 if len(rows)!=60 or any(len(r)!=6 or not all(number(x,0,1e15) for x in r) or r[2]<max(r[1],r[3],r[4]) or r[3]>min(r[1],r[4]) for r in rows):return None
 if now-rows[-1][0]>180 or any(b[0]-a[0]!=60 for a,b in zip(rows,rows[1:])):return None
 return max(r[2] for r in rows) or None

def apply(quotes, data, now):
 for mint,q in quotes.items():
  q['evidence'].pop('effective_wsol',None)
  q['provenance']={}
  item=data.get(q['pairAddress'],{})
  if item.get('mint')!=mint:continue
  q['provenance']={}
  q['reserve_diagnostic']=item.get('fields',{}).get('reserve_diagnostic',{})
  for k,a in item.get('fields',{}).items():
   if k=='effective_wsol':
    if a.get('verified') is True and a.get('pair')==q['pairAddress'] and a.get('mint')==mint and a.get('source') in tuple(a+' / '+b for a in ('Helius + Alchemy','Helius + Chainstack','Alchemy + Chainstack') for b in ('CPMM','PumpSwap')) and number(a.get('received')) and 0<=now-a['received']<=30 and number(a.get('value'),0,1e12) and isinstance(a.get('evidence_id'),str) and len(a['evidence_id'])==64:
     q['evidence'][k]=a['value'];q['provenance'][k]=a
    continue
   if k=='trend37_observed':
    if a.get('source')=='Jupiter R37 (obserwacja)' and number(a.get('received')) and 0<=now-a['received']<=30:q['provenance'][k]=a
    continue
   if k=='wallet37_report':
    if a.get('source')=='Helius R37 (próbka)' and number(a.get('received')) and 0<=now-a['received']<=30 and a.get('value',{}).get('mint')==mint and a['value'].get('pair')==q['pairAddress']:q['provenance'][k]=a
    continue
   if k=='smart36_report':
    if __import__('R40_SMART').valid_report(a,now,q['pairAddress'],mint) and a['value']['other']==q.get('quoteToken',{}).get('address'):q['provenance'][k]=a
    continue
   if k in ('census29','history29','lp29','research29_status'):
    if a.get('source')=='R29 RPC' and number(a.get('received')) and 0<=now-a['received']<=30:q['provenance'][k]=a
    continue
   if k=='rugcheck_pool_lp_report48':
    if a.get('source')=='RugCheck (raport puli)' and number(a.get('received'),now-30,now) and number(a.get('value'),0,100):q['provenance'][k]=a
    continue
   if k=='goplus_negative':
    from R16_RISK_REPORT import GP_FLAGS
    v=a.get('value')
    if isinstance(v,list) and all(type(x) is str and x in (*GP_FLAGS,'malicious_creator') for x in v) and a.get('source')=='GoPlus Labs' and number(a.get('received')) and 0<=now-a['received']<=30:q['provenance'][k]=a
    continue
   if k=='mint_created_report':
    if a.get('source')=='Jupiter (report)' and number(a.get('received')) and 0<=now-a['received']<=30 and number(a.get('value'),1,a['received']):q['provenance'][k]=a
    continue
   if k=='mint_decimals':
    if a.get('source')=='Jupiter' and type(a.get('value')) is int and 0<=a['value']<=18 and number(a.get('received')) and 0<=now-a['received']<=30:q['provenance'][k]=a
    continue
   from R44_METRICS import BAR_FIELDS
   if k in BAR_FIELDS or k=='buy_volume_ratio_5m':
    if a.get('source')==('Jupiter (token)' if k=='buy_volume_ratio_5m' else 'GeckoTerminal R44 OHLCV') and number(a.get('received'),now-30,now) and number(a.get('value'),0,1e12):q['provenance'][k]=a
    continue
   if k.startswith('token_'):
    if number(a.get('received')) and 0<=now-a['received']<=30 and number(a.get('value'),-100 if k=='token_change_5m_pct' else 0,1e13):q['provenance'][k]=a
    continue
   if k not in ('risk_score','lp_locked_pct','organic_trend_score','holders','pullback_pct','goplus_total_supply','birdeye_price_usd','rugcheck_lp_report_pct','market_cap_usd') or not number(a.get('received')) or not 0<=now-a['received']<=30 or not number(a.get('value'),0,1e12):continue
   q['evidence'][k]=a['value'];q['provenance'][k]=a
   if k=='pullback_pct':q['r9_metrics'][k]=a['value']
   if k=='market_cap_usd' and not number(q.get('marketCap'),0):q['marketCap']=a['value']


def old_valid(fields):
 return 'effective_wsol' in fields

def reserve_reason(exc):
 from R19_DEX_REGISTRY import UnsupportedPool
 if isinstance(exc,UnsupportedPool):return 'Nieobsługiwany typ puli'
 allowed={'snapshot mismatch':'Niezgodne odczyty lub sloty','STOP/limit':'STOP lub limit RPC','AMM v4 research only':'AMM v4: wersja programu niezatwierdzona','RPC response unavailable':'Brak poprawnej odpowiedzi RPC','owner':'Niezgodny właściciel konta','identity':'Niezgodna tożsamość konta'}
 return allowed.get(str(exc),'Weryfikacja rezerwy nie powiodła się')

def reserve_floor(q,now,minimum=50):
 a=q.get('provenance',{}).get('effective_wsol',{})
 v=q.get('evidence',{}).get('effective_wsol')
 return (a.get('verified') is True and a.get('source') in tuple(a+' / '+b for a in ('Helius + Alchemy','Helius + Chainstack','Alchemy + Chainstack') for b in ('CPMM','PumpSwap')) and a.get('pair')==q.get('pairAddress') and isinstance(a.get('evidence_id'),str) and len(a['evidence_id'])==64 and number(a.get('received')) and 0<=now-a['received']<=30 and number(v,float(minimum),1e12) and v==a.get('value'))
