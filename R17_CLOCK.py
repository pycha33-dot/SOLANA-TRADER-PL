"""Freshness from finalized Clock accounts already collected; no extra RPC."""
CLOCK='SysvarC1ock11111111111111111111111111111111'
OWNER='Sysvar1111111111111111111111111111111111111'
def chain_time(slots,reads):
    from R19_RESERVE_RPC import account
    import struct
    try:
        if len(slots)<2 or set(slots)!=set(reads):return None
        if any(type(s) is not int or s<=0 for s in slots.values()) or max(slots.values())-min(slots.values())>2:return None
        clocks={};same_slot={}
        for provider,row in reads.items():
            raw=account(row,OWNER)
            if len(raw)!=40:return None
            slot,epoch_start,epoch,leader,stamp=struct.unpack('<QqQQq',raw)
            if slot!=slots[provider] or not 0<epoch_start<=stamp:return None
            if slot in same_slot and row!=same_slot[slot]:return None
            same_slot[slot]=row
            clocks[slot]=(epoch_start,epoch,leader,stamp)
        ordered=[clocks[s] for s in sorted(clocks)]
        # No guess across epoch changes, contradictory clocks or excess skew.
        if len({c[:3] for c in ordered})!=1:return None
        stamps=[c[3] for c in ordered]
        if stamps!=sorted(stamps) or stamps[-1]-stamps[0]>2:return None
        # The oldest timestamp is the conservative data age. The separate
        # slot_skew filter still enforces the user's configured exact match.
        return stamps[0]
    except (ValueError,TypeError,KeyError,AttributeError,struct.error):return None
