from R12_CONTROL import audit as security_audit
from R6_SETTINGS import DEFAULT,eligible
"""Fresh public observations into existing PAPER engine; no verified evidence inferred."""
import json,time,hashlib
from R71 import ResearchRuntime
from R61 import normalize,address
from R59 import evaluate
from R58 import BASE,bot,num
from R71_R1_MANAGER import seed,rules_pass
from R71_R2_RULES import inspect_rules
from R8_EXEC import step as strategy_step
from R9_METRICS import enrich
from R16_REASONS import scanner_reason,details
class Active(ResearchRuntime):
 def __init__(self,*a,**kw):
  super().__init__(*a,**kw);seed(self)
  from pathlib import Path
  self.evidence_home=Path(self.db.execute("PRAGMA database_list").fetchone()[2]).resolve().parent
 def balance(self,amount):
  from R46_BALANCE import change
  return change(self,amount)
 def consume(self,o):
  now=time.time(); received=float(o['received_unix'])
  if o['source']!='DexScreener' or o['qualification']!='UNVERIFIED_RESEARCH_ONLY' or not 0<=now-received<=30: raise ValueError('stale or invalid capture')
  allowed=set(map(address,o['profiles'])); rows=o['pairs']
  if not 1<=len(allowed)<=300 or len(rows)>3000 or (o.get('exit_only') and rows):raise ValueError('batch')
  event=hashlib.sha256(json.dumps([received,rows,o.get('enrichment',{}),o.get('paper_quotes',{}),bool(o.get('r28r1_early'))],sort_keys=True,allow_nan=False).encode()).hexdigest()
  def apply(s):
   if s['stopped']:return []
   if event in s['seen']:
    s['active_status']=dict(s.get('active_status',{}),received=received,duplicate=True,events=0);return []
   # Early and final stages share one capture budget. Early BUY never
   # processes exits; final may buy only for strategies not already filled.
   if not o.get('exit_only'):
    ledger=s.get('r28r1_capture',{})
    if ledger.get('received',0)>received:return []
    if ledger.get('received')!=received:
     ledger={'received':received,'bought':[]}
     s['r28r1_capture']=ledger
   else:ledger={'bought':[]}
   preserved={k:s[k] for k in ('scanner_rows','rule_diagnostics','r16_filter_results','active_status') if k in s} if o.get('exit_only') else {}
   pins=s.setdefault('pool_pins',{}); quotes={}; rejected=0
   from R15B_OBSERVE import held,step as observe_step
   obs_pins={} if s.get('r16') else held(s);obs_prices={}
   # Choose one pool per mint, prefer fresh exact-slot evidence. This is a
   # scheduling hint only: selected evidence is replayed before qualification.
   def rank(q):
    from R12_CONTROL import reserve_ok
    item=o.get('enrichment',{}).get(q['pairAddress'],{})
    a=item.get('fields',{}).get('effective_wsol',{})
    valid=(item.get('mint')==q['baseToken']['address'] and reserve_ok(a,0) and 0<=now-a.get('received',0)<=30 and not a.get('structure',{}).get('veto'))
    from R27_FLOW import matching_quote
    matched=matching_quote(o.get('paper_quotes',{}),q,s,now)
    requires_reserve=all(x['filters']['effective_wsol']['mode']=='required' for x in s['strategies'].values() if x.get('enabled'))
    return (matched and valid,valid if requires_reserve else matched,matched if requires_reserve else valid, bool(valid and a.get('structure',{}).get('lp_custody')),q['liquidity']['usd'])
   for row in rows:
    if not isinstance(row,dict) or not row.get("chainId"):rejected+=1;continue
    try:
     for m,q in normalize(json.dumps([row],allow_nan=False).encode(),received,now).items():
      if m in allowed and m in obs_pins and obs_pins[m]['pair']==q['pairAddress']:
       ident=(m,q['pairAddress'])
       obs_prices[ident]=q if ident not in obs_prices else None
      if m not in allowed or (m in pins and pins[m]!=q['pairAddress']):continue
      if m not in quotes or (rank(q)>rank(quotes[m]) if s.get('r16') else q['liquidity']['usd']>quotes[m]['liquidity']['usd']):quotes[m]=q
    except (ValueError,TypeError,KeyError,AttributeError,OverflowError):rejected+=1
   enrich(s,quotes,received)
   from R19_ENRICH import apply as apply_enrichment, reserve_floor
   apply_enrichment(quotes,o.get('enrichment',{}),now)
   from R19_RESERVE_EVIDENCE import validate_quote
   for m,q in quotes.items():
    q['paper_quotes']=o.get('paper_quotes',{}).get(m,{})
    q['_capture_received']=received
    reserve_valid=validate_quote(self.evidence_home,q,time.time())
    if not reserve_valid:
     if 'effective_wsol' in q['evidence']:q['reserve_diagnostic']={'reason':'Dowód rezerwy odrzucony przez silnik'}
     q['evidence'].pop('effective_wsol',None)
     q['provenance'].pop('effective_wsol',None)
    if s.get('r16'):
     from R16_PRO import derive
     from R29_RESEARCH import project as replay_research
     replay_research(q,self.evidence_home,time.time())
     from R31_MINT_AGE import bind
     q.pop('_r31_mint_age',None)
     if reserve_valid:
      age=bind(q,time.time())
      if age:q['_r31_mint_age']=age
     derive(q,received,time.time(),reserve_valid)
   if s.get('r16') and not o.get('exit_only'):
    from R23_RISK import observe as risk_observe,project as risk_project
    risk_observe(s,quotes,received,time.time(),BASE)
    if 0<=time.time()-received<=30:
     for q in quotes.values():risk_project(s,q,BASE)
   cfg=s.get('scanner',DEFAULT)
   qualifying=[m for m,q in quotes.items() if eligible(q,cfg,time.time())]
   # A candidate already quoted for this capture should not lose its display/
   # entry slot to unquoted rows solely because discovery returned them first.
   qualifying.sort(key=lambda m:not bool(quotes[m].get('paper_quotes',{}).get('buy')))
   permitted=set(qualifying[:cfg['results']]);events=[]; audit=[]
   if not o.get('exit_only'):
    # Count the actual first-stage rejections, even when the displayed table
    # is empty. No extra reads; do not alter the selection or entry logic.
    counts=dict(normalized=len(quotes),passed=len(permitted),liquidity=0,pair_age=0,mint_age=0,result_limit=0,other=0)
    for m,q in quotes.items():
     if m in permitted:continue
     reason=scanner_reason(q,cfg,now,False)
     if reason.startswith(('Wiek mintu','Oczekiwanie na dowód RPC','Brak aktualnego raportu wieku mintu')):k='mint_age'
     elif reason.startswith('Płynność'):k='liquidity'
     elif reason.startswith(('Wiek pary','Brak wieku pary')):k='pair_age'
     elif m in qualifying:k='result_limit'
     else:k='other'
     counts[k]+=1
    s['scanner45_counts']=counts

   from R19_POLICY import custom,rules
   def rule_results(x,q):
    if custom(x):return rules(x,q)
    if s.get('r16'):
     from R16_PRO import strict_rules
     return strict_rules(x,q,time.time())
    return inspect_rules(x['definition'],q)
   s['rule_diagnostics']={k:{m:rule_results(x,q) for m,q in quotes.items()} for k,x in s['strategies'].items() if 'definition' in x}
   if s.get('r16'):
    from R16_PRO import evidence_for
    s['r16_filter_results']={k:{m:evaluate(x['filters'],evidence_for(x,q,time.time()))[1] for m,q in quotes.items() if m in permitted} for k,x in s['strategies'].items() if x.get('enabled')}
   from R59 import defaults
   audit_filters=defaults('PRO')
   audit_filters['effective_wsol']['value']=min((float(x['filters']['effective_wsol']['value']) for x in s['strategies'].values() if x['enabled']),default=50)
   from R19_POLICY import audit_choices,custom,rules
   def current_audit(q):
    active=[x for x in s['strategies'].values() if x['enabled']]
    if not active:return security_audit(q,audit_filters,now)
    from R19_POLICY import capacity
    from R34_MANUAL import pending
    m=q['baseToken']['address']
    reports=[]
    held=any(m in x['state']['positions'] for x in s['strategies'].values())
    for k,x in s['strategies'].items():
     if not x['enabled']:continue
     a=audit_choices(x,q,time.time());reason=('Pozycja już otwarta – monitor SELL' if held else 'Token już kupowany przez tę strategię' if m in x['state'].get('seen',[]) else 'Ręczne SELL w kolejce – nowe BUY wstrzymane' if pending(s) else capacity(s,k,x))
     if reason:a['blockers'].insert(0,reason)
     elif not q.get('paper_quotes',{}).get('buy') and not q.get('paper_quotes',{}).get('diagnostic'):
      a['blockers']=[('Oczekiwanie w kolejce na świeże kwotowania BUY→SELL' if b=='Brak aktualnej pary kwotowań BUY→SELL' else b) for b in a['blockers']]
     reports.append(a)
    return min(reports,key=lambda a:len(a['blockers']))
   s['scanner_rows']=[dict(security=current_audit(q),mint=m,pair=q['pairAddress'],symbol=q['baseToken']['symbol'],price=q['priceUsd'],liquidity=q['liquidity']['usd'],quote_wsol=q['liquidity'].get('quote'),eligible=m in permitted,reason=scanner_reason(q,cfg,time.time(),m in permitted),strategies=[dict(id=k,name=x['name'],enabled=True,details=details(x,q,s.get('r16',False))) for k,x in s['strategies'].items() if x['enabled']]) for m,q in sorted(quotes.items(),key=lambda item:item[0] not in permitted) if m in permitted or (cfg['mint_proof'] and eligible(q,cfg,now,preliminary=True))][:cfg['results']]
   # A held mint may disappear from discovery. Use an exact sell quote
   # only if it traverses its pinned pool. Never allow this into BUY.
   execution_quotes=dict(quotes)
   if s.get('r16'):
    from R17_EXIT import fallback
    for x in s['strategies'].values():
     for m,pos in x['state']['positions'].items():
      if m not in execution_quotes:
       candidate=fallback(m,pins.get(m),pos,o.get('paper_quotes',{}).get(m,{}),time.time())
       if candidate:execution_quotes[m]=candidate
   for k,x in s['strategies'].items():
    if 'definition' in x:
     ev=strategy_step(s,k,x,execution_quotes,permitted if not o.get('exit_only') and k not in ledger['bought'] and 0<=time.time()-received<=30 else set(),time.time(),process_exits=not (o.get('r27_exit_processed') or o.get('r28r1_early')))
     events.extend(ev)
     if any(e['event'][0]=='BUY' for e in ev):ledger['bought'].append(k)
     for m in x['state']['positions']:
      if m in quotes:pins[m]=quotes[m]['pairAddress']
     continue
    st=x['state'];st['cash']=s['cash']; c=dict(BASE,execution_mode='PAPER',buy_usd=x['buy'],risk_only_mode=not x['enabled'] or x['profile']=='PRO' or s['mode']=='PRO')
    c.update(x.get('risk',{})); c.update(execution_mode='PAPER',require_swap_risk_gate=True)
    def gate(m,u):
     ok,checks=evaluate(x['filters'],quotes[m]['evidence']);audit.append(dict(strategy=k,mint=m,results=checks))
     return False and m in permitted and reserve_floor(quotes[m],now) and ok and rules_pass(x,quotes[m]) and 'definition' not in x and x['enabled'] and x['profile']!='PRO' and s['mode']!='PRO' and not any(m in y['state']['positions'] for y in s['strategies'].values()),'PAPER estimate only'
    ev,_=bot.step(st,c,quotes,risk_checker=gate);s['cash']=num(st['cash'],0,1e12)
    for m in st['positions']:
     if m in quotes:pins[m]=quotes[m]['pairAddress']
    events.extend(dict(strategy=k,event=e,market_verified=False,paper=True) for e in ev)
   if not s.get('r16'):observe_step(s,quotes,obs_prices,cfg,received,time.time(),self.db)
   from R14_PORTFOLIO import mark
   mark(s,execution_quotes,received,events)
   from R15_STATUS import report
   s['status15']=report(s,execution_quotes,events,time.time())
   s['history'].extend(events);s['seen'].append(event);s.setdefault('decisions',[]).extend(audit);s['active_status']=dict(received=received,quotes=len(quotes),admitted=len(permitted),rejected=rejected,events=len(events))
   if o.get('exit_only'):
    for key in ('scanner_rows','rule_diagnostics','r16_filter_results','active_status'):
     if key in preserved:s[key]=preserved[key]
     else:s.pop(key,None)
   return events
  return self.change(apply)
 def risk(self,k,values):
  keys={'quick_take_profit_net_pct','stop_loss_pct','trailing_activation_net_pct','trailing_drop_pct','trailing_min_net_profit_pct','max_open_positions','max_new_buys_per_scan'}
  if set(values)!=keys:raise ValueError('risk schema')
  v={a:num(b,0.01,100) for a,b in values.items()}
  for a in ('max_open_positions','max_new_buys_per_scan'):
   if v[a]!=int(v[a]):raise ValueError(a)
   v[a]=int(v[a])
  self.change(lambda s:s['strategies'][k].update(risk=v))
