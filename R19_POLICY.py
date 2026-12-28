"""Explicit, persistent PAPER filter choices. Never a real execution permission."""
from R20_FILTERS import SPEC, validate, evaluate
from R16_PRO import evidence_for, quote_fields, pinned_pair
from R12_CONTROL import reserve_ok, audit
from R71_R2_RULES import inspect_rules
from decimal import Decimal
from R25_RULE_MODES import select_results

def validate_choices(profile, filters):
    if profile != 'PRO' or any(f['mode'] not in ('required','off') for f in filters.values()):
        raise ValueError('R19: tylko Obowiązkowy lub Wyłączony')
    validate('CUSTOM',filters)

def custom(x):
    return any(f['mode']=='off' for f in x['filters'].values())

def flexible(x):
    return x.get('r24_flexible_route') is True and all(f['mode']=='off' for f in x['filters'].values())

def may_quote_before_rpc(x):
    """Only scheduling: required evidence is still checked at commit."""
    from R25_RULE_MODES import active_rules
    rpc_fields={'effective_wsol','sources','slot_skew','data_age','mint_authority','freeze_authority','token2022','lp_locked_pct','lp_days','developer_pct','insider_pct','top10_pct','linked_wallets','rug_pull','native_buy','native_sell','full_sell','honeypot','fee_pct'}
    return custom(x) and not any(x['filters'][k]['mode']=='required' for k in rpc_fields) and not any(r['field'] in ('effective_wsol','dev_pct','top10_pct','insider_pct') for r in active_rules(x))

def capacity(state,k,x,now=None):
    import time,datetime
    now=time.time() if now is None else now
    if not x.get('enabled') or not x.get('definition'):return 'Strategia wyłączona'
    if not (x.get('daily_loss_usd') or 0)>0:return 'Dzienny limit straty: BUY STOP'
    if len(x['state']['positions'])>=x['definition']['execution']['max_positions']:return 'Limit pozycji strategii osiągnięty'
    if not 0<x.get('buy',0)<=state.get('cash',0):return 'Brak dostępnego salda USD'
    if x.get('r44_cap_pct') is not None:
        from R44_PROFILES import size_ok
        if not size_ok(state,x):return 'Limit udziału w kapitale PAPER R44'
    day=datetime.datetime.fromtimestamp(now,datetime.timezone.utc).date().isoformat()
    daily=sum((Decimal(str(e['event'][5])) for e in state.get('history',[]) if e.get('strategy')==k and e.get('day')==day and (e['event'][0].startswith('SELL') or e['event'][0]=='WRITE_OFF_PAPER')),Decimal(0))
    if daily<=-Decimal(str(x['daily_loss_usd'])):return 'Dzienny limit straty osiągnięty'
    return None

def may_buy(state):
    from R34_MANUAL import pending
    return not pending(state) and any(capacity(state,k,x) is None for k,x in state['strategies'].items())

def may_schedule_buy(state):
    from R25_RULE_MODES import active_rules
    from R34_MANUAL import pending
    # R36 public reports are partial; no qualified wallet evidence yet. Do not reserve quotes for impossible entries.
    fields={'wallet_roi_30d_pct','wallet_win_rate_pct','wallet_closed_trades','wallet_max_drawdown_pct','smart_wallets','signal_age_sec','entry_price_drift_pct'}
    return not pending(state) and any(capacity(state,k,x) is None and not any(r['field'] in fields for r in active_rules(x)) for k,x in state['strategies'].items())

def disabled(x):
    return [k for k,f in x['filters'].items() if f['mode']=='off']

# Same metric under a strategy alias; other entry rules remain independent.
ALIASES={'effective_wsol':'effective_wsol','holders':'holders','volume_5m_usd':'volume5','insider_pct':'insider_pct','dev_pct':'developer_pct','top10_pct':'top10_pct','price_impact_pct':'price_impact'}
def rules(x,q):
    if x.get("r24_rules_enabled",True) is False:return []
    # The per-strategy price impact is derived from the exact USD quote,
    # never from a different strategy or a reported pool price.
    import time
    from R27_FLOW import rule_input
    now=time.time();candidate=rule_input(q,evidence_for(x,q,now),now)
    return select_results(x,inspect_rules(x['definition'],candidate))

def decimals(q,now):
    a=q.get('provenance',{}).get('effective_wsol',{})
    j=q.get('provenance',{}).get('mint_decimals',{})
    r=a.get('structure',{}).get('mint',{}).get('decimals') if 0<=now-a.get('received',0)<=30 else None
    d=j.get('value') if j.get('source')=='Jupiter' and 0<=now-j.get('received',0)<=30 else None
    if r is not None and d is not None and r!=d:raise ValueError('Rozbieżne decimals')
    v=r if r is not None else d
    if type(v) is not int or not 0<=v<=18:raise ValueError('Brak decimals mintu')
    return v

def quote_check(x,q,now):
    n=int(Decimal(str(x['buy']))*1000000)
    if n<=0:raise ValueError('Kwota BUY')
    p=q['paper_quotes']['buy'][str(n)]
    m=q['baseToken']['address']
    f=quote_fields(p,m,n,now)
    if not flexible(x) and not pinned_pair(p,m,q['pairAddress']):raise ValueError('Kwotowanie innej puli')
    d=decimals(q,now)
    ex=x['definition']['execution']
    # Risk settings are separate from configurable filters.
    if f['price_impact']>ex['max_price_impact_pct'] or max(f['buy_slippage'],f['sell_slippage'],f['roundtrip_loss_pct'])>ex['max_slippage_pct']:
        raise ValueError('Limit kosztu/poślizgu lub wpływu na cenę')
    return f,d

def assessment(x,q,now):
    validate_choices(x['profile'],x['filters'])
    e=evidence_for(x,q,now)
    ok,checks=evaluate(x['filters'],e)
    reasons=[k for k,v in checks.items() if v=='VETO']
    if x['filters']['effective_wsol']['mode']=='required' and not reserve_ok(q.get('provenance',{}).get('effective_wsol',{}),x['filters']['effective_wsol']['value']):
        reasons.append('Brak zgodnego dowodu rezerwy')
    # Explicit known danger remains a technical veto; a missing report is not a danger flag.
    if not flexible(x) and q.get('provenance',{}).get('effective_wsol',{}).get('structure',{}).get('veto'):reasons.append('Potwierdzony problem struktury puli/mintu')
    if not flexible(x) and q.get('r16_diagnostic',{}).get('goplus_negative'):reasons.append('GoPlus: wykryta flaga ryzyka')
    try:quote_check(x,q,now)
    except (ValueError,KeyError,TypeError,ArithmeticError,AttributeError) as exc:
        known=('Kwotowanie innej puli','Brak decimals mintu','Rozbieżne decimals','Limit kosztu/poślizgu lub wpływu na cenę','Kwotowanie wygasło','Nieprawidłowa trasa','Brak spójnej trasy','stale quote','Dynamic Swap: brak dowodu stałej trasy')
        reasons.append(str(exc) if str(exc) in known else q.get('paper_quotes',{}).get('diagnostic','Brak aktualnej pary kwotowań BUY→SELL'))
    return list(dict.fromkeys(reasons)),checks

def audit_choices(x,q,now):
    # Preserve observation detail, replace blockers with actual policy.
    a=audit(q,x['filters'],now)
    if custom(x):
        a['blockers']=assessment(x,q,now)[0]
        a['reserve_required']=x['filters']['effective_wsol']['mode']=='required'
        a['observations']+=['PAPER – wyłączone: '+', '.join(disabled(x))]
        a['blockers'] += ['Reguła strategii: '+r['field'] for r in rules(x,q) if r['status']!='PASS']
    elif x.get('profile')=='PRO' and 'r16_diagnostic' in q and 'definition' in x:
        from R16_PRO import strict_rules,check
        a['blockers']+=assessment(x,q,now)[0]
        a['blockers']+=['Reguła strategii: '+r['field'] for r in strict_rules(x,q,now) if r['status']!='PASS']
        if not check(x,q,now) and not a['blockers']:a['blockers'].append('Brak kompletnego aktualnego dowodu wykonania PRO')
        a['blockers']=list(dict.fromkeys(a['blockers']))
    return a
