"""Pure early rejection and fair sell scheduling. No I/O or new API calls."""
def rotate(seq,cursor):
    seq=list(seq)
    if not seq:return seq
    i=cursor%len(seq) if type(cursor) is int else 0
    return seq[i:]+seq[:i]

def rotate_targets(targets,cursor):
    unique=sorted(set(targets))
    # Full size before partial size, irrespective of rotation.
    return rotate([t for t in unique if not t[0]],cursor)+rotate([t for t in unique if t[0]],cursor)

def entry_pool(proof,mint,pool):
    legs=[r['swapInfo'] for r in proof['data']['routePlan'] if r['swapInfo']['outputMint']==mint]
    return bool(legs) and all(leg['ammKey']==pool for leg in legs)

def sell_envelope(state,quotes,now):
    held={m for s in state['strategies'].values() for m in s['state']['positions']}
    held={m for m in held if m in quotes and quotes[m].get('sell')}
    if not held:return None
    # Deliberately discard all BUY proofs and all market observations.
    return dict(source='DexScreener',qualification='UNVERIFIED_RESEARCH_ONLY',
                received_unix=now,profiles=sorted(held),pairs=[],exit_only=True,
                paper_quotes={m:{'sell':quotes[m]['sell']} for m in held if m in quotes and 'sell' in quotes[m]})

class SlotHistory:
    """Scheduling hint only. Actual slot and bytes are still checked."""
    def __init__(self,home=None):
        self.home=home
        self.samples=[]
        if home is not None:
            import time
            from R59_MAX import load_slots
            self.samples=load_slots(home,time.time())['reserve']
        self.turns=len(self.samples)
    def explore(self):
        return self.turns%4==0
    def record(self,slots):
        if len(slots)>=2 and all(type(v) is int and v>0 for v in slots.values()):
            self.samples=(self.samples+[dict(slots)])[-12:]
            self.turns+=1
            if self.home is not None:
                import time
                from R59_MAX import save_slots
                save_slots(self.home,'reserve',slots,time.time())
    def discovery_order(self,providers,rotation):
        providers=list(providers)
        order=providers[rotation:]+providers[:rotation]
        if len(providers)!=3:return order
        def score(discovery):
            a,b=[p for p in providers if p!=discovery]
            comparable=[s for s in self.samples if a in s and b in s]
            if len(comparable)<2:return -1
            return sum(s[a]==s[b] for s in comparable)/len(comparable)
        # Keep a periodic exploration cycle; do not permanently exclude one.
        return order if self.explore() else sorted(order,key=score,reverse=True)
