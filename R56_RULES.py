"""Deklaratywny silnik; import nie uruchamia kodu ani nie zmienia polityki bezpieczeństwa."""
import math, re, operator, copy
FIELDS = set('effective_wsol liquidity_usd market_cap_usd age_hours wallet_roi_30d_pct wallet_win_rate_pct wallet_closed_trades wallet_max_drawdown_pct signal_age_sec entry_price_drift_pct smart_wallets pullback_pct volume_ratio_5m change_5m_pct buy_sell_ratio unique_buyers_15m organic_trend_score trend_age_min migration_age_min support_hold_min breakout_pct liquidity_drop_pct risk_score holders dev_pct top10_pct sniper_pct insider_pct volume_5m_usd price_impact_pct volume_1h_usd volume_24h_usd txns_1h txns_24h boost_active dex_scalp_allowed dex_swing_allowed consolidation_5m_pct candle_breakout_1m_pct higher_low_breakout buy_volume_ratio_5m pullback_24h_pct pullback_72h_pct support_1h_min breakout_1h_pct volume_ratio_1h'.split())
OPS={'>=':operator.ge,'<=':operator.le,'>':operator.gt,'<':operator.lt,'==':operator.eq}
GATES=('mint_revoked','freeze_revoked','token2022_safe','liquidity_verified','sell_route','roundtrip_simulated','fresh_data','transaction_verified','risk_limits_ok')
def number(x, lo=-1e12,hi=1e12):
    return type(x) in (int,float) and math.isfinite(x) and lo<=x<=hi

def require(test,msg):
    if not test: raise ValueError(msg)

def validate(s):
    require(isinstance(s,dict) and set(s)=={'version','id','name','enabled','mode','rules','execution','exit'},'Niepoprawny schemat strategii')
    require(type(s['version']) is int and s['version']==1 and isinstance(s['id'],str) and re.fullmatch('[a-z0-9_-]{1,48}',s['id']) and isinstance(s['name'],str) and 0<len(s['name'].strip())<=120 and type(s['enabled']) is bool and s['mode']=='paper','Niepoprawne metadane; import tylko paper')
    require(isinstance(s['rules'],list) and 1<=len(s['rules'])<=100,'Niepoprawna liczba reguł')
    for r in s['rules']:
        require(isinstance(r,dict) and set(r)=={'field','op','value'} and isinstance(r['field'],str) and r['field'] in FIELDS and isinstance(r['op'],str) and r['op'] in OPS and number(r['value']),'Nieobsługiwana reguła')
    e=s['execution']; bounds={'amount_sol':(.000001,1000),'max_slippage_pct':(0,100),'max_price_impact_pct':(0,100),'max_positions':(1,1000),'max_daily_loss_sol':(.000001,1000)}
    require(isinstance(e,dict) and set(e)==set(bounds) and all(number(e[k],*b) for k,b in bounds.items()) and type(e['max_positions']) is int,'Niepoprawne limity')
    x=s['exit']; bounds={'stop_loss_pct':(.01,100),'trailing_activation_pct':(0,100000),'trailing_distance_pct':(.01,100),'max_hold_min':(1,1000000)}
    require(isinstance(x,dict) and set(x) in (set(bounds)|{'take_profit'},set(bounds)|{'take_profit','break_even_after_tp'}) and all(number(x[k],*b) for k,b in bounds.items()),'Niepoprawne wyjście')
    require(isinstance(x['take_profit'],list) and len(x['take_profit'])<=20,'Niepoprawne TP')
    prev=total=0
    for t in x['take_profit']:
        require(isinstance(t,dict) and set(t)=={'gain_pct','sell_pct'} and number(t['gain_pct'],.01,100000) and t['gain_pct']>prev and number(t['sell_pct'],.01,100),'Niepoprawny poziom TP')
        prev=t['gain_pct'];total+=t['sell_pct']
    require(total<=100+1e-9,'TP przekracza 100%')
    if 'break_even_after_tp' in x:
        require(type(x['break_even_after_tp']) is int and 0<=x['break_even_after_tp']<=len(x['take_profit']),'Niepoprawny Break Even')
    return s

def evaluate(s,metrics,security,ignore_enabled=False):
    validate(s); failed=[]; missing=[]
    if not ignore_enabled and not s['enabled']: failed.append('Strategia wyłączona')
    for k in GATES:
        if security.get(k) is not True: failed.append('Blokada: '+k)
    for r in s['rules']:
        v=metrics.get(r['field'])
        if not number(v): missing.append(r['field'])
        elif not OPS[r['op']](v,r['value']): failed.append(f"{r['field']}: {v} nie spełnia {r['op']} {r['value']}")
    return {'status':'SYGNAŁ TESTOWY' if not failed and not missing else 'ODRZUCONO','passed':not failed and not missing,'failed':failed,'missing':missing,'live':False}

def imported(s):
    s=copy.deepcopy(validate(s));s['enabled']=False;return s
