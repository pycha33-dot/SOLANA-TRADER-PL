"""Third-party observation of LP for one exact pool; never a lock proof."""
import math
from R61_MARKET_SCHEMA import address
def pool_pct(report,mint,pair):
    try:
        address(mint);address(pair)
        # Some providers return mint as an object; reject incorrect identity
        # rather than assuming any token-level result applies to this pool.
        if not isinstance(report,dict):return None
        declared=report.get('mint')
        if declared is not None and declared!=mint:return None
        markets=report.get('markets')
        if not isinstance(markets,list) or len(markets)>1000:return None
        matches=[]
        for row in markets:
            if not isinstance(row,dict):continue
            keys=[row.get(x) for x in ('pubkey','address','pairAddress')]
            if isinstance(row.get('market'),dict):keys.extend(row['market'].get(x) for x in ('pubkey','address'))
            if pair in keys:matches.append(row)
        if len(matches)!=1:return None
        market=matches[0];lp=market.get('lp',{})
        if not isinstance(lp,dict):return None
        values=[x for x in (lp.get('lpLockedPct'),lp.get('lockedPct'),market.get('lpLockedPct')) if x is not None]
        if not values:return None
        if any(isinstance(v,bool) for v in values):return None
        vals=[float(v) for v in values]
        if any(not math.isfinite(v) or not 0<=v<=100 or abs(v-vals[0])>1e-8 for v in vals):return None
        return vals[0]
    except (ValueError,TypeError,KeyError,AttributeError,OverflowError):return None
