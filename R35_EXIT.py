"""Exact raw units for profit targets; never invent a fill."""
from decimal import Decimal
def target_raw(r,i):
    remaining=r['raw_qty']
    targets=r['exit']['take_profit']
    # A final configured target with 100% allocation consumes rounding remainder
    # only if earlier targets actually completed (or were rounded to zero).
    if sum(Decimal(str(t['sell_pct'])) for t in targets[:i+1])>=100 and all(j in r['done'] or int(Decimal(r['initial_raw'])*Decimal(str(targets[j]['sell_pct']))/100)==0 for j in range(i)):
        return remaining
    return min(remaining,int(Decimal(r['initial_raw'])*Decimal(str(targets[i]['sell_pct']))/100))
def residual(r):
    targets=r['exit']['take_profit']
    return r['raw_qty']>0 and bool(targets) and sum(Decimal(str(t['sell_pct'])) for t in targets)>=100 and all(i in r['done'] for i in range(len(targets)))
