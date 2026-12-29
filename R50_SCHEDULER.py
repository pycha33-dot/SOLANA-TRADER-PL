"""Read scheduling only, does not grant BUY permission or change provider budgets."""
from R17_PRIORITY import counts
PROVIDERS=('Helius','Alchemy','Chainstack')

def research_providers(kind,keys,cap):
    # Census preserves the original two enumerators plus independent point.
    if kind=='census':
        return PROVIDERS[:2] if all(p in keys for p in PROVIDERS) and all(cap(p,10)>0 for p in PROVIDERS[:2]) and cap('Chainstack',1)>0 else None
    units=1 if kind=='lp' else 2
    available=[p for p in PROVIDERS if p in keys and cap(p,units)>0]
    return tuple(available[:2]) if len(available)>=2 else None

class Focus:
    """Hold a promising pair for <=3 cycles; never transfer evidence."""
    def __init__(self):self.current=None;self.turns=0
    def order(self,rows,state,last,partial,now):
        if not rows:self.current=None;self.turns=0;return rows
        def identity(r):return r['pairAddress'],r['baseToken']['address']
        def rank(r):
            p,m=identity(r);item=partial.get(p,{})
            return counts(r,state,now,last.get((p,m),{}),item.get('fields',{}) if item.get('mint')==m else {})
        best=min(rows,key=rank)
        current=next((r for r in rows if identity(r)==self.current),None)
        if current is not None and self.turns<3 and rank(current)[0]<=rank(best)[0]:
            head=current;self.turns+=1
        else:
            remaining=[r for r in rows if identity(r)!=self.current and rank(r)[0]==rank(best)[0]]
            head=min(remaining,key=rank) if remaining else best
            self.current=identity(head);self.turns=1
        return [head]+[r for r in rows if r is not head]

def eligible_hint(h,rows,now):
    if not h or not 0<=now-h['received']<=180:return False
    for r in rows:
        if isinstance(r,dict) and isinstance(r.get('baseToken'),dict) and (r.get('pairAddress'),r['baseToken'].get('address'))==(h['pair'],h['mint']):return True
    return False

def choose_batch(pending,layouts,cursor,rpc_capacity,rpc_keys):
    cached=[r for r in pending if (r['pairAddress'],r['baseToken']['address']) in layouts]
    # Alternate uncached discovery, with exact-quorum refresh on other cycles.
    if cached and len([p for p in PROVIDERS if p in rpc_keys])>=2 and (cursor%3!=0 or rpc_capacity is not None and sum(rpc_capacity.values())<3):
        return cached
    return pending
