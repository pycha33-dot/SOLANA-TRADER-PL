"""Per-method synchronization from observed slots. No synthetic slot or extra RPC."""
from statistics import median

def delays(samples,providers):
    observations=[s for s in samples[-12:] if set(providers)<=set(s)]
    if not observations:return {}
    offsets={}
    for p in providers:
        relative=[max(s[q] for q in providers)-s[p] for s in observations[-5:]]
        mid=median(relative)
        if max(relative)-min(relative)>2:return {}
        offsets[p]=min(.35,(.12 if len(observations)==1 else .18)*mid)
    return offsets
