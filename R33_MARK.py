"""Exact observed PAPER valuations only; never used to qualify a trade."""
from decimal import Decimal
def entry_pool(proof,mint):
    try:
        from R61_MARKET_SCHEMA import address
        pools={address(r['swapInfo']['ammKey']) for r in proof['data']['routePlan'] if r['swapInfo']['outputMint']==mint}
        return next(iter(pools)) if len(pools)==1 else None
    except (TypeError,KeyError,ValueError):return None
def record(p,proof,amount):
    r=p['r8']; t=proof['received']; usd=Decimal(amount)/1000000
    price=usd/Decimal(r['qty'])
    if price<=0:return
    old=p.get('r33_mark',{})
    if t<old.get('received',0):return
    expiry=t+30
    if proof['data'].get('expireAt'):
        from datetime import datetime
        expiry=min(expiry,datetime.fromisoformat(proof['data']['expireAt'].replace('Z','+00:00')).timestamp())
    p['r33_mark']=dict(received=t,valid_until=expiry,raw_qty=str(r['raw_qty']),usd=str(usd),price=str(price),fee_bps=proof['data'].get('feeBps'),price_impact=proof['data'].get('priceImpact'))
    samples=p.setdefault('r33_marks',[])
    if not samples or samples[-1][0]!=t:samples.append([t,float(price)])
    del samples[:-120]
