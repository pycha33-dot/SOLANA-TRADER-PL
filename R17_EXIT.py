"""Sell-only fallback when discovery has no pinned pool row.
An exact, fresh, read-only quote must actually traverse the pinned pool.
Never inserted into scanner results or the BUY candidate set.
"""
from decimal import Decimal
from R16_PRO import exit_value
from R11_PAPER_QUOTES import USDC
def pinned_route(proof,mint,pin):
    first=[z['swapInfo'] for z in proof['data']['routePlan'] if z['swapInfo']['inputMint']==mint]
    return bool(first) and all(leg['ammKey']==pin for leg in first)
def fallback(mint,pin,pos,proofs,now):
    try:
        if not pin:return None
        r=pos['r8'];raw=r['raw_qty'];qty=Decimal(r['qty'])
        if type(raw) is not int or raw<=0 or not qty.is_finite() or qty<=0:return None
        proof=proofs['sell'][str(raw)]
        amount=exit_value(proof,mint,raw,now)
        # Exact mint and full size already validated. Ensure the first hop
        # of the pinned pool is selling this mint, not a coincidental route.
        if not pos.get("r24_flexible_route") and not pinned_route(proof,mint,pin):return None
        # Only expose quotes which independently traverse the same pool.
        sell={}
        for key,p in proofs['sell'].items():
            try:
                if not pos.get("r24_flexible_route") and not pinned_route(p,mint,pin):continue
                exit_value(p,mint,int(key),now);sell[key]=p
            except (KeyError,ValueError,TypeError,AttributeError,ArithmeticError):continue
        return dict(pairAddress=pin,baseToken=dict(address=mint,symbol=pos['symbol']),priceUsd=str(Decimal(amount)/1000000/qty),paper_quotes=dict(sell=sell),exit_only=True)
    except (KeyError,ValueError,TypeError,AttributeError,ArithmeticError):return None
