"""Export only explicit diagnostic metadata, never API keys or raw payloads."""
import math,time
from collections import Counter
from R20_FILTERS import SPEC
from R11_API_LEDGER import LIMITS
from R19_KEYS import PROVIDERS
from R61_MARKET_SCHEMA import address

def num(x):
    return x if type(x) in (int,float) and math.isfinite(x) else None

def metric(x):
    return x if type(x) is bool else num(x)

def status(v):
    # Never copy provider messages, URLs, credentials or arbitrary text.
    if not isinstance(v,str):return 'UNKNOWN'
    if v=='JSON':return 'JSON'
    if 'limit lokalny' in v.lower():return 'LIMIT_LOCAL'
    if '429' in v or 'przerwa po limicie' in v.lower():return 'LIMIT_PROVIDER'
    if 'limit' in v.lower() or 'przerwa' in v.lower():return 'LIMIT_OTHER'
    if '400' in v:return 'HTTP_400'
    if '401' in v:return 'HTTP_401'
    if '403' in v:return 'HTTP_403'
    if 'DNS' in v:return 'DNS'
    if v=='POŁĄCZONO':return 'CONNECTED'
    if v=='BRAK KLUCZA':return 'NO_KEY'
    if v=='NIESPRAWDZONE':return 'UNTESTED'
    return 'OTHER'

def reason_code(v):
    if not isinstance(v,str):return None
    t=v.lower()
    for words,code in [(('brak odpowiedzi',),'RPC_NO_RESPONSE'),(('slot',),'SLOT'),(('limit',),'LIMIT'),(('oczekiwanie','kolej'),'WAIT'),(('wygas','aktualn'),'FRESHNESS'),(('nieobsługiwan','nieobsługiw'),'UNSUPPORTED'),(('symulac','trasy'),'ROUTE_PROOF'),(('atrybucji',),'OWNERSHIP'),(('blokady lp',),'LP_PROOF'),(('migracji',),'MIGRATION'),(('trendu',),'TREND'),(('portfel',),'WALLET')]:
        if any(w in t for w in words):return code
    return 'OTHER'

from R56_RULES import FIELDS as STRATEGY_FIELDS
FIELDS=set(SPEC)|STRATEGY_FIELDS
OPS={'>=','<=','>','<','==','!='}
def report(state,keys,usage,transport,pauses,wallet,gecko,cycles,new,unique):
    if state.get('stopped') is not True:raise ValueError('Najpierw STOP')
    active=list(state.get('strategies',{}).items())
    strategies=[]; counts=Counter(); samples=[]; by_strategy=Counter(); index={k:i+1 for i,(k,x) in enumerate(active)}
    for i,(ident,x) in enumerate(active):
        filters={k:{'mode':v.get('mode') if v.get('mode') in ('required','off') else 'UNKNOWN','value':metric(v.get('value'))} for k,v in x.get('filters',{}).items() if k in SPEC}
        rules=[{'field':r['field'],'op':r['op'],'value':metric(r.get('value'))} for r in x.get('definition',{}).get('rules',[]) if r.get('field') in FIELDS and r.get('op') in OPS]
        strategies.append({'index':i+1,'enabled':x.get('enabled') is True,'filters':filters,'rules':rules,'rules_off':[n for n in x.get('r25_rules_off',[]) if type(n) is int],'rules_enabled':x.get('r24_rules_enabled') is not False,'security_off_count':sum(f['mode']=='off' for f in filters.values()),'open_positions':len(x.get('state',{}).get('positions',{})),'buy_usd':num(x.get('buy')),'daily_loss_usd':num(x.get('daily_loss_usd')),'position_cap_pct':num(x.get('r44_cap_pct'))})
    for row in state.get('scanner_rows',[])[:100]:
        try:mint=address(row['mint']);pair=address(row['pair'])
        except (ValueError,TypeError,KeyError):continue
        # Public blockchain addresses only; token symbols are untrusted free text.
        item={'mint':mint,'pair':pair,'liquidity':num(row.get('liquidity')),'risk':num(row.get('security',{}).get('rugcheck')),'wsol':num(row.get('security',{}).get('wsol')),'details':[], 'rpc_slots':{k:v for k,v in row.get('security',{}).get('slots',{}).items() if k in ('Helius','Alchemy','Chainstack') and type(v) is int and v>0}}
        route=row.get('security',{}).get('route59')
        if route in {'NO_VM_RESULT','VM_REPLAY_UNBOUND','VM_REPLAY_EXPIRED','VM_REPLAY_NEEDS_QUOTE','QUOTE_INVALID_OR_ROUTE_UNSUPPORTED','QUOTE_BRIDGE_MISMATCH','QUOTE_BUY_AMOUNT_MISMATCH','QUOTE_SELL_STATE_MISMATCH','VM_AND_QUOTES_MATCH_LP_OWNERSHIP_FEES_REQUIRED','VM_RECEIPT_INVALID'}:item['route59']=route
        item['rpc_attempt_slots']={k:v for k,v in row.get('security',{}).get('attempt_slots',{}).items() if k in ('Helius','Alchemy','Chainstack') and type(v) is int and v>0}
        for s in row.get('strategies',[]):
            for d in s.get('details',[]):
                f=d.get('field');st=d.get('status')
                if f not in FIELDS or st not in ('PASS','FAIL','MISSING','VETO','OFF'):continue
                counts[(f,st)]+=1
                idx=index.get(s.get('id'))
                if idx is not None:by_strategy[(idx,f,st)]+=1
                item['details'].append({'strategy_index':idx,'reason_code':reason_code(d.get('reason')),'field':f,'status':st,'value':metric(d.get('value')),'threshold':metric(d.get('threshold')),'op':d.get('op') if d.get('op') in OPS else None})
        samples.append(item)
    security_counts=Counter()
    for checks in state.get('r16_filter_results',{}).values():
        for filters in checks.values():
            for k,v in filters.items():
                if k in SPEC and v in ('PASS','VETO','OFF','WARNING'):security_counts[(k,v)]+=1
    sample=wallet.get('last_sample') or {}
    return {'version':'R43','mode':'PAPER','live':False,'stopped':True,'created_utc_unix':time.time(),'cycle_count':num(cycles),'new_mints':num(new),'unique_mints':num(unique),
      'providers':{p:{'key_configured':keys.get('GoPlus Labs' if p=='GoPlus' else p,{}).get('configured') is True,'key_test':status(keys.get('GoPlus Labs' if p=='GoPlus' else p,{}).get('state')),'used_60s':num((usage.get(p) or [None,None])[0]),'cap_60s':num((usage.get(p) or [None,None])[1]),'transport':status((transport.get(p) or [''])[0]),'pause_seconds':num(pauses.get(p,0))} for p in sorted(set(LIMITS)| (set(PROVIDERS)-{'GoPlus Labs'}))},
      'scanner':{k:metric(state.get('scanner',{}).get(k)) for k in ('results','liquidity','interval','candidates','extra','retry','mint_proof','automatic','min_pair','max_pair','min_mint','max_mint')},
      'strategies':strategies,'history':{k:num(wallet.get(k)) for k in ('used_pages','remaining_pages','config_pages','qualifying_wallets','archived_pages','leading_pending_pages','history_credit_estimate')},
      'archive_status':{k:num(wallet.get('wallets',{}).get(k,0)) for k in ('PENDING','PAGES_COMPLETE','TRUNCATED')},
      'gecko_sample':{k:num(gecko.get(k)) for k in ('buyers','events','received')},
      'wallet_realized_sample':{k:metric(sample.get(k)) for k in ('observed_closed_usdc_cycles','gross_usdc_raw','gross_positive_cycles','unclassified_transactions','pages','archive_complete','archive_truncated','analysis_version','observed_closed_wsol_cycles','gross_wsol_raw','gross_positive_wsol_cycles','classified_usdc','classified_wsol','failed_transactions','continuity_resets','observed_fee_lamports','fee_attribution_missing','fee_other_payer','open_observed_cycles','neutral_spl_transactions','partial_unchanged_mint_cycles')},
      'wallet_samples_total':{k:num(wallet.get('samples_total',{}).get(k)) for k in ('wallets_with_sample','classified_usdc','classified_wsol','observed_closed_usdc_cycles','observed_closed_wsol_cycles','unclassified_transactions','failed_transactions','observed_fee_lamports','fee_attribution_missing','fee_other_payer','open_observed_cycles','neutral_spl_transactions','partial_unchanged_mint_cycles')},
      'security_counts':[{'field':k[0],'status':k[1],'count':v} for k,v in sorted(security_counts.items())],
      'per_strategy_counts':[{'strategy_index':k[0],'field':k[1],'status':k[2],'count':v} for k,v in sorted(by_strategy.items())], 'blocker_counts':[{'field':k[0],'status':k[1],'count':v} for k,v in sorted(counts.items())],'last_scanner_rows':samples}
