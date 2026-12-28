"""Read-only rule diagnostics. Unknown metrics never pass."""
from R56_RULES import validate, number, OPS

def inspect_rules(definition, quote):
    validate(definition)
    e=quote.get('evidence',{})
    m={'liquidity_usd':quote.get('liquidity',{}).get('usd'), 'market_cap_usd':quote.get('marketCap'), 'change_5m_pct':quote.get('priceChange',{}).get('m5'), 'volume_5m_usd':e.get('volume5'), 'effective_wsol':e.get('effective_wsol')}
    from R44_METRICS import market_metrics, BAR_FIELDS
    m.update(market_metrics(quote))
    now=quote.get('_r36_eval_now')
    for k in BAR_FIELDS:
        a=quote.get('provenance',{}).get(k,{})
        if number(now) and number(a.get('received'),now-30,now) and a.get('source')=='GeckoTerminal R44 OHLCV' and number(a.get('value'),0,1e12):
            m[k]=a['value']
    a=quote.get('provenance',{}).get('buy_volume_ratio_5m',{})
    if number(now) and number(a.get('received'),now-30,now) and a.get('source')=='Jupiter (token)' and number(a.get('value'),0):m['buy_volume_ratio_5m']=a['value']
    for k in ('risk_score','organic_trend_score','holders','insider_pct','top10_pct','sniper_pct'):
        if number(e.get(k)):m[k]=e[k]
    if number(e.get('developer_pct')):m['dev_pct']=e['developer_pct']
    if number(e.get('price_impact')):m['price_impact_pct']=e['price_impact']
    if number(e.get('age_minutes')):m['age_hours']=e['age_minutes']/60
    if number(e.get('buys5')) and number(e.get('sells5')) and e['sells5']>0:m['buy_sell_ratio']=e['buys5']/e['sells5']
    for k in ('volume_ratio_5m','pullback_pct','breakout_pct','liquidity_drop_pct'):
        if number(quote.get('r9_metrics',{}).get(k)):m[k]=quote['r9_metrics'][k]
    # Original migration strategy: same completed-candle base for support
    # and breakout, rather than a sampled quote spike.
    if any(r['field']=='support_hold_min' for r in definition['rules']) and number(m.get('support_breakout_pct')):
        m['breakout_pct']=m['support_breakout_pct']
        quote.setdefault('provenance',{})['breakout_pct']=quote['provenance']['support_breakout_pct']
    # Token-wide stats are fallback for strategy momentum only, never pool liquidity or security.
    provenance=quote.setdefault('provenance',{})
    def fallback(field,keys,fn):
        if number(m.get(field)):return
        vals=[provenance.get(k,{}) for k in keys]
        if not all(number(a.get('value')) and number(a.get('received')) for a in vals):return
        if len({a['received'] for a in vals})!=1:return
        v=fn(*[a['value'] for a in vals])
        if number(v):m[field]=v;provenance[field]={'source':'Jupiter (token, nie pula)','received':vals[0]['received']}
    fallback('change_5m_pct',['token_change_5m_pct'],lambda x:x)
    fallback('volume_5m_usd',['token_volume5'],lambda x:x)
    fallback('buy_sell_ratio',['token_buys5','token_sells5'],lambda b,s:b/s if s>0 else None)
    fallback('volume_ratio_5m',['token_volume5','token_volume60'],lambda a,b:11*a/(b-a) if b>a>=0 else None)
    # Only the replayed finalized migration event, never pair/mint age.
    migration=quote.get('_r37_migration',{})
    now=quote.get('_r36_eval_now')
    if number(now) and number(migration.get('received')) and 0<=now-migration['received']<=30 and number(migration.get('block_time'),1,now) and migration.get('pair')==quote.get('pairAddress') and migration.get('mint')==quote.get('baseToken',{}).get('address') and migration.get('source')=='Helius + Alchemy / Pump migrate':
        m['migration_age_min']=(now-migration['block_time'])/60
        provenance['migration_age_min']={'source':migration['source'],'received':migration['received']}
    result=[dict(field=r['field'],value=m.get(r['field']),op=r['op'],threshold=r['value'],source=quote.get('provenance',{}).get(r['field'],{}).get('source'),received=quote.get('provenance',{}).get(r['field'],{}).get('received'),status=('MISSING' if not number(m.get(r['field'])) else 'PASS' if OPS[r['op']](m[r['field']],r['value']) else 'VETO')) for r in definition['rules']]

    # A partial page can prove a LOWER bound, never a complete count.
    from R40_SMART import buyer_bound
    import time
    bound=buyer_bound(quote,quote.get('_r36_eval_now',time.time()))
    if bound is not None:
        for r in result:
            if r['field']=='unique_buyers_15m' and r['op'] in ('>=','>') and OPS[r['op']](bound,r['threshold']):
                r.update(value=bound,status='PASS',source='GeckoTerminal: dolna granica unikalnych kupujących',received=provenance['smart36_report']['received'])
    return result
