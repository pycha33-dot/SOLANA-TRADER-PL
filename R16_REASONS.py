from R59 import evaluate,SPEC
from R71_R2_RULES import inspect_rules
from R6_SETTINGS import eligible
from R56_RULES import number

def scanner_reason(q,c,now,permitted):
 from R26_METADATA import mint_reason
 reason=mint_reason(q,c,now)
 if reason:return reason
 if q['liquidity']['usd']<c['liquidity']:return f"Płynność pary {q['liquidity']['usd']:.2f} USD; minimum {c['liquidity']} USD"
 if 'pairCreatedAt' not in q:return 'Brak wieku pary'
 age=now-q['pairCreatedAt']/1000
 if not c['min_pair']<=age<=c['max_pair']:return f"Wiek pary {age/3600:.2f} h; wymagany {c['min_pair']/3600:.2f}–{c['max_pair']/3600:.2f} h"
 return 'Wstępny filtr PASS' if permitted else 'Limit wyników cyklu'

def details(x,q,pro=False):
 from R16_PRO import evidence_for
 import time
 e=evidence_for(x,q,time.time()) if pro else q['evidence']; out=[]
 from R19_ENRICH import reserve_floor
 minimum=float(x['filters']['effective_wsol']['value'])
 if x['filters']['effective_wsol']['mode']!='off' and not reserve_floor(q,time.time(),minimum):
  out.append(dict(field='effective_wsol',value=e.get('effective_wsol'),op='>=',threshold=minimum,status='MISSING' if e.get('effective_wsol') is None else 'VETO',reason=q.get('reserve_diagnostic',{}).get('reason','Brak aktualnego dowodu rezerwy')))
 for k,status in evaluate(x['filters'],e)[1].items():
  if status!='VETO':continue
  v=e.get('age_minutes' if k=='max_age_minutes' else k); op=SPEC[k][1]
  out.append(dict(field=k,value=v,op={'min':'>=','max':'<=','bool':'=='}[op],threshold=x['filters'][k]['value'],status='MISSING' if v is None else 'VETO'))
 if 'definition' in x:
  from R19_POLICY import rules,custom
  from R16_PRO import strict_rules
  result=rules(x,q) if custom(x) else strict_rules(x,q,time.time()) if pro else inspect_rules(x['definition'],q)
  out.extend(a for a in result if a['status']!='PASS')
 for a in out:
  if a['field']=='effective_wsol' and a['status']=='MISSING':a['reason']=q.get('reserve_diagnostic',{}).get('reason','Oczekiwanie na aktualny dowód RPC')
  elif a['status']=='MISSING' and a['field'] in ('lp_locked_pct','lp_days'):
   a['reason']='Brak dowodu warunków blokady LP tej puli (depozyt nie wystarcza)'
   lp=q.get('r16_diagnostic',{}).get('lp29',{})
   if lp.get('custody_observed') is True and type(lp.get('custody_pct_issued')) in (int,float):
    a['reason']+='; zaobserwowany depozyt %.4f%% emisji LP, nie zweryfikowany okres blokady'%lp['custody_pct_issued']
  elif a['status']=='MISSING' and a['field'] in ('insider_pct','developer_pct','linked_wallets','top10_pct'):
   a['reason']='Brak kompletnej atrybucji właścicieli; pojedyncze ATA nie wystarcza'
   c=q.get('r16_diagnostic',{}).get('census29',{})
   if type(c.get('supply')) is int and c['supply']>0 and type(c.get('creation_roles_union_raw')) is int:
    a['reason']+='; znane adresy ról utworzenia: %.6f%% podaży (nie pełna identyfikacja insiderów)'%(100*c['creation_roles_union_raw']/c['supply'])
  elif a['status']=='MISSING' and a['field'] in ('native_buy','native_sell','full_sell','honeypot','fee_pct'):
   a['reason']='Brak zweryfikowanej całej trasy USDC→token→USDC; quote nie jest symulacją'
   if a['field']=='fee_pct' and q.get('r16_diagnostic',{}).get('proof_status',{}).get('USDC')=='WYKONANIE ZWERYFIKOWANE; BRAK PEŁNYCH OPŁAT':
    a['reason']='Wykonano lokalny roundtrip CPMM; brak pełnego dowodu opłat w USD'
  elif a['status']=='MISSING' and a['field']=='ai':
   a['reason']='AI R23: '+q.get('r16_diagnostic',{}).get('ai',{}).get('reason','Brak pełnych metryk / model niezweryfikowany')
  elif a['status']=='MISSING' and a['field']=='crash_guard':
   a['reason']='Crash Guard: oczekiwanie na pełne okna obserwacji i wymaganych sąsiadów'
  elif a['status']=='MISSING' and a['field']=='suspicious_tx':
   a['reason']='Brak kompletnej analizy transakcji'
  elif a['status']=='MISSING' and a['field']=='data_age':
   a['reason']='Brak zweryfikowanego świeżego Clock z odczytów RPC'
  elif a['status']=='MISSING' and a['field']=='risk_score':a['reason']='Brak aktualnej oceny RugCheck'
  elif a['status']=='MISSING' and a['field'] in ('wallet_roi_30d_pct','wallet_win_rate_pct','wallet_closed_trades','wallet_max_drawdown_pct','smart_wallets','signal_age_sec','entry_price_drift_pct','unique_buyers_15m'):
   from R36_SMART import buyer_bound
   v=q.get('provenance',{}).get('smart36_report',{}).get('value',{})
   n=buyer_bound(q,time.time())
   a['reason']=('GeckoTerminal: brak potwierdzonych wierszy transakcji / pełnej kwalifikacji portfeli' if v else 'GeckoTerminal: oczekiwanie na świeży odczyt danych portfeli') if n is None else f'GeckoTerminal: co najmniej {n} adresów BUY/15 min; brak pełnej kwalifikacji Smart Money'
   h=q.get('provenance',{}).get('wallet37_report',{}).get('value',{})
   if h:a['reason']+=' • Helius R37: '+str(len(h.get('events',[])))+' zaobserwowanych zakupów (bez kwalifikacji)'
  elif a['status']=='MISSING' and a['field']=='migration_age_min':a['reason']='Brak zweryfikowanego zdarzenia migracji tej puli'
  elif a['status']=='MISSING' and a['field']=='trend_age_min':a['reason']='Brak historii początku trendu; organic score nie jest jego wiekiem'
  if a['field']=='trend_age_min' and a['status']=='MISSING':
   obs=q.get('provenance',{}).get('trend37_observed',{}).get('value',{})
   if obs:a['reason']+=' • zaobserwowany próg organic score: maks. %.2f min (nie wiek narracji)'%obs['age_upper_min']
  elif a['status']=='MISSING' and a['field']=='pullback_pct':a['reason']='Brak kompletnej historii świec Birdeye/GeckoTerminal'
 return list({(a['field'],a['op'],a['threshold'],a['status']):a for a in out}.values())
