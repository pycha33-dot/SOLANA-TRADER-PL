"""Fair strategy lane for scarce read requests, never grants admission."""
from R17_PRIORITY import counts

def focus(rows, state, previous, partial, served, now, turn):
    held={m for s in state.get('strategies',{}).values() for m in s.get('state',{}).get('positions',{})}
    active=[(k,v) for k,v in state.get('strategies',{}).items() if v.get('enabled') and v.get('definition')]
    if not active:return rows
    n=turn%len(active)
    first=[]
    for k,s in active[n:]+active[:n]:
        candidates=[r for r in rows if r not in first and r['baseToken']['address'] not in held and r['baseToken']['address'] not in s.get('state',{}).get('seen',[])]
        def rank(r):
            p=r['pairAddress'];m=r['baseToken']['address'];item=partial.get(p,{})
            f=item.get('fields',{}) if item.get('mint')==m else {}
            bad,neg=counts(r,{'strategies':{k:s}},now,previous.get((p,m),{}),f)
            return bad,served.get(p,-1e9),neg
        if candidates:first.append(min(candidates,key=rank))
    return first+[r for r in rows if r not in first]
