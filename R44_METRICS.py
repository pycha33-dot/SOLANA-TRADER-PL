"""Market signals, not security evidence. All missing values remain unknown."""
from R56_RULES import number
BAR_FIELDS={'consolidation_5m_pct','candle_breakout_1m_pct','higher_low_breakout','pullback_24h_pct','pullback_72h_pct','support_1h_min','breakout_1h_pct','volume_ratio_1h','support_hold_min','support_breakout_pct'}
def market_metrics(q):
    m={}
    for period,key in [('h1','volume_1h_usd'),('h24','volume_24h_usd')]:
        v=(q.get('volume') or {}).get(period)
        if number(v,0):m[key]=v
    for period,key in [('h1','txns_1h'),('h24','txns_24h')]:
        row=(q.get('txns') or {}).get(period) or {}
        if all(type(row.get(k)) is int and number(row[k],0) for k in ('buys','sells')):m[key]=row['buys']+row['sells']
    v=(q.get('boosts') or {}).get('active')
    if type(v) is int and number(v,0):m['boost_active']=v
    dex=q.get('dexId')
    if isinstance(dex,str) and dex:
        m['dex_scalp_allowed']=int(dex in ('raydium','pumpswap'))
        m['dex_swing_allowed']=int(dex in ('raydium','meteora'))
    return m

def bars(rows,stamp,period,price):
    """Only contiguous completed candles, no inferred zero-volume bars."""
    if period not in (60,3600) or not number(stamp,0) or not number(price,1e-15,1e12) or not isinstance(rows,list) or len(rows)>500:return {}
    index={}
    for row in rows:
        if not isinstance(row,(list,tuple)) or len(row)!=6 or not all(number(v,0,1e15) for v in row):return {}
        ts,o,h,l,c,v=row
        if ts%period or not 0<l<=min(o,c)<=max(o,c)<=h or ts>stamp:return {}
        if ts+period>stamp:continue
        if ts in index and index[ts]!=row:return {}
        index[ts]=row
    if not index:return {}
    last=max(index)
    if not 0<=stamp-last-period<period:return {}
    ordered=[]
    while last in index:
        ordered.append(index[last]);last-=period
    ordered.reverse();m={}
    if period==60 and len(ordered)>=6:
        prior=ordered[-6:-1];hi=max(x[2] for x in prior);lo=min(x[3] for x in prior)
        m['consolidation_5m_pct']=100*(hi/lo-1)
        m['candle_breakout_1m_pct']=max(0,100*(ordered[-1][4]/hi-1))
        base=[]
        for x in reversed(ordered[:-1][-30:]):
            attempt=[x]+base
            if max(y[2] for y in attempt)/min(y[3] for y in attempt)>1.05:break
            base=attempt
        if base:
            m['support_hold_min']=len(base)
            m['support_breakout_pct']=max(0,100*(ordered[-1][4]/max(x[2] for x in base)-1))
        if len(ordered)>=12:
            a,b,c=ordered[-12:-8],ordered[-8:-4],ordered[-4:-1]
            m['higher_low_breakout']=int(min(x[3] for x in c)>min(x[3] for x in a) and ordered[-1][4]>max(x[2] for x in b+c))
    if period==3600:
        for n,key in [(24,'pullback_24h_pct'),(72,'pullback_72h_pct')]:
            if len(ordered)>=n:m[key]=max(0,100*(1-price/max(x[2] for x in ordered[-n:])))
        # Count contiguous completed base candles before breakout. A base is
        # explicitly defined as a <=15% high/low range; provisional PAPER metric.
        prior=ordered[:-1];base=[]
        for x in reversed(prior[-24:]):
            attempt=[x]+base
            if max(y[2] for y in attempt)/min(y[3] for y in attempt)>1.15:break
            base=attempt
        if base:
            m['support_1h_min']=60*len(base)
            m['breakout_1h_pct']=max(0,100*(ordered[-1][4]/max(x[2] for x in base)-1))
        if len(ordered)>=13:
            v=sum(x[5] for x in ordered[-13:-1])/12
            if v>0:m['volume_ratio_1h']=ordered[-1][5]/v
    return m
