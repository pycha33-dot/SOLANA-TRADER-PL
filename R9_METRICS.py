"""Observed sample metrics, not on-chain proofs. No extra network requests."""
from R56_RULES import number

def enrich(state, quotes, received):
    histories=state.setdefault('r9_samples',{})
    for mint,q in quotes.items():
        key=q['pairAddress']; old=histories.get(key,[])
        old=[r for r in old if 0 < received-r[0] <= 3600]
        price=float(q['priceUsd']); liq=q['liquidity']['usd']; e=q['evidence']; m={}
        # Ratio to mean five-minute volume over the preceding 55 minutes.
        v5=e.get('volume5'); v60=e.get('volume60')
        if number(v5,0) and number(v60,0) and v60>v5:
            m['volume_ratio_5m']=11*v5/(v60-v5)
        # Sample-based drawdown; require at least ten minutes of observations.
        if len(old)>=3 and received-old[0][0]>=600 and all(b[0]-a[0]<=180 for a,b in zip(old,old[1:])) and received-old[-1][0]<=180:
            peak=max([r[1] for r in old]+[price]);m['pullback_pct']=100*(1-price/peak)
            recent=[r for r in old if received-r[0]<=900]
            if recent and received-recent[0][0]>=600:
                high=max(r[1] for r in recent);m['breakout_pct']=100*(price/high-1)
                base=recent[0][2]
                if base>0:m['liquidity_drop_pct']=max(0,100*(1-liq/base))
        q['r9_metrics']=m
        histories[key]=(old+[[received,price,liq]])[-241:]
    for k in list(histories):
        if not histories[k] or received-histories[k][-1][0]>3600:del histories[k]
    if len(histories)>2000:
        for k in sorted(histories,key=lambda k:histories[k][-1][0])[:-2000]:del histories[k]
