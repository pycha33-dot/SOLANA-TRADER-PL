"""Pure entry scheduling and route validation. No approval or I/O."""
from decimal import Decimal
from R20_FILTERS import evaluate
from R11_PAPER_QUOTES import raw

def slippage_cap(x):
    limits=[Decimal(str(x['definition']['execution']['max_slippage_pct']))]
    for k in ('buy_slippage','sell_slippage'):
        f=x['filters'][k]
        if f['mode']=='required':limits.append(Decimal(str(f['value'])))
    return int(min(limits)*100)

def known_veto(x,q,now):
    # Unknown evidence is a reason to acquire it, not to discard the candidate.
    # This function is scheduling only; admission still requires all controls.
    e=q['evidence']
    fields=('volume5','volume60','buys5','sells5','age_minutes','max_age_minutes','holders')
    for k in fields:
        if e.get('age_minutes' if k=='max_age_minutes' else k) is None:continue
        if evaluate({k:x['filters'][k]},e)[1][k]=='VETO':return True
    gp=q.get('provenance',{}).get('goplus_negative',{})
    from R19_POLICY import flexible
    return not flexible(x) and bool(gp.get('value') and 0<=now-gp.get('received',0)<=30)

def route_ok(data):
    """Every leg must lie on a source-to-destination directed acyclic route.
    Aggregated split routes allowed. No disconnected legs or circular swaps."""
    try:
        start,end=data['inputMint'],data['outputMint']
        legs=[r['swapInfo'] for r in data['routePlan']]
        if start==end or not 1<=len(legs)<=32:return False
        edges={}
        for leg in legs:
            a,b=leg['inputMint'],leg['outputMint']
            if a==b or b==start or a==end:return False
            edges.setdefault(a,set()).add(b)
            if 'inAmount' in leg or 'outAmount' in leg:
                raw(leg['inAmount']);raw(leg['outAmount'])
        visited=set();active=set()
        def visit(a):
            if a in active:raise ValueError('cycle')
            if a in visited:return
            if a!=end and a not in edges:raise ValueError('dead end')
            active.add(a)
            for b in edges.get(a,()):visit(b)
            active.remove(a);visited.add(a)
        visit(start)
        return end in visited and set(edges)<=visited
    except (ValueError,TypeError,KeyError,AttributeError):return False
