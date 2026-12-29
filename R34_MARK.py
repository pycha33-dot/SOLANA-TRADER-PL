"""Market-only indicative observations, separated from executable-size quotes."""
from decimal import Decimal
import time,json
from R61_MARKET_SCHEMA import normalize
def market(db,capture):
    now=time.time();t=capture['received_unix']
    if capture.get('exit_only') or capture.get('source')!='DexScreener' or capture.get('qualification')!='UNVERIFIED_RESEARCH_ONLY' or not 0<=now-t<=30:return
    rows=capture['pairs']
    if len(rows)>3000:return
    def update(s):
        if s['stopped']:return
        held={m:p for x in s['strategies'].values() for m,p in x['state']['positions'].items()}
        for row in rows:
            try:
                m=row['baseToken']['address'];p=held.get(m)
                if not p or s.get('pool_pins',{}).get(m)!=row['pairAddress']:continue
                rt=capture.get('pair_received38',{}).get(row['pairAddress'],t)
                if type(rt) not in (int,float) or not t<=rt<=now or now-rt>30:continue
                q=normalize(json.dumps([row]).encode(),rt,now)[m]
                price=Decimal(str(q['priceUsd']));liquidity=Decimal(str(q['liquidity']['usd']))
                if not price.is_finite() or not liquidity.is_finite() or price<=0 or liquidity<0:continue
                if rt>=p.get('r34_market',{}).get('received',0):
                    p['r34_market']=dict(received=rt,price=str(price),liquidity=str(liquidity),pair=q['pairAddress'])
            except (ValueError,TypeError,KeyError,ArithmeticError,AttributeError):continue
    db.change(update)
def current(p,now):
    try:
        v=p['r33_mark'];r=p['r8'];usd=Decimal(v['usd'])
        if v['raw_qty']==str(r['raw_qty']) and 0<=now-v['received']<=30 and now<v['valid_until'] and usd.is_finite() and usd>0:return usd
    except (ValueError,KeyError,TypeError,ArithmeticError):pass
    return None
