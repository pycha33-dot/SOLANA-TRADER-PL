"""Validate the exact 113-byte prefix of legacy SPL accounts, not invented bytes."""
from collections import Counter
from R13_PROOFS import mint_info,u
from R19_RESERVE_RPC import account,TOKEN
from R19_RESERVE import b58,WSOL
from R61_MARKET_SCHEMA import address

def compact(mint,mint_row,slot,replies,*,observe_bounded=False):
    address(mint)
    info=mint_info(mint_row,mint)
    if mint==WSOL or mint_row['owner']!=TOKEN or len(account(mint_row,TOKEN))!=82 or type(slot) is not int or slot<=0:raise ValueError('legacy mint')
    if len(replies)!=2 or not set(replies)<={'Helius','Alchemy','Chainstack'}:raise ValueError('providers')
    inv=[]; slots={p:r['context']['slot'] for p,r in replies.items()}
    all_slots=[slot,*slots.values()]
    if any(type(s) is not int or s<=0 for s in all_slots):raise ValueError('inventory slot/size')
    skew=max(all_slots)-min(all_slots)
    if skew and (not observe_bounded or skew>2):raise ValueError('inventory slot/size')
    for result in replies.values():
        rows=result['value']
        if not isinstance(rows,list) or not 0<len(rows)<=5000:raise ValueError('inventory slot/size')
        seen={}; owners=Counter()
        for rec in rows:
            key=address(rec['pubkey']);row=rec['account'];raw=account(row,TOKEN)
            if key in seen or len(raw)!=113 or row.get('space',165)!=165 or b58(raw[:32])!=mint or raw[108] not in (1,2) or u(raw,109,4):raise ValueError('account prefix')
            # Prefix suffices for amount/owner coverage, not delegate/close authority.
            for field in ('lamports','rentEpoch'):
                if field in row and (type(row[field]) is not int or row[field]<0):raise ValueError(field)
            seen[key]=(raw,row.get('lamports'),row.get('rentEpoch'))
            qty=u(raw,64)
            if qty:owners[b58(raw[32:64])]+=qty
        if sum(owners.values())!=info['supply']:raise ValueError('incomplete supply')
        inv.append((seen,owners))
    if inv[0]!=inv[1]:raise ValueError('inventory disagreement')
    owners=inv[0][1]
    return dict(slot=slot,mint=mint,supply=info['supply'],holders=len(owners),top10_raw=sum(sorted(owners.values(),reverse=True)[:10]),ownership_attribution=False,format='slice113',accounts=len(inv[0][0]),exact_slot=(skew==0),observed_slots=slots,slot_skew=skew),owners
