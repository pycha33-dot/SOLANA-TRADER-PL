"""Offline consensus decoder for complete SPL owner inventories.
No RPC calls. It does NOT identify insiders, infer developer identity or
qualify a trade. Inputs are two independently acquired account inventories.
"""
from collections import Counter
from R13_PROOFS import mint_info,u
from R19_RESERVE_RPC import account,TOKEN
from R19_RESERVE import b58
from R61_MARKET_SCHEMA import address

def census(mint,mint_row,slot,replies):
    info=mint_info(mint_row,mint)
    if mint_row['owner']!=TOKEN or type(slot) is not int or slot<=0:raise ValueError('mint/slot')
    if set(replies) not in ({'Helius','Alchemy'},{'Helius','Chainstack'},{'Alchemy','Chainstack'}):raise ValueError('independent pair')
    inventories=[]
    for result in replies.values():
        if result['context']['slot']!=slot or not isinstance(result['value'],list):raise ValueError('slot/schema')
        records=result['value']
        if not 0<len(records)<=5000:raise ValueError('inventory budget')
        owners=Counter(); seen=set(); exact={}
        for record in records:
            key=address(record['pubkey']); row=record['account']
            if key in seen:raise ValueError('duplicate account')
            seen.add(key)
            raw=account(row,TOKEN)
            if len(raw)!=165 or b58(raw[:32])!=mint or raw[108] not in (1,2):raise ValueError('account identity')
            amount=u(raw,64);owner=b58(raw[32:64])
            if amount:owners[owner]+=amount
            exact[key]=row
        if sum(owners.values())!=info['supply']:raise ValueError('incomplete supply')
        inventories.append((owners,exact))
    if inventories[0]!=inventories[1]:raise ValueError('conflicting inventories')
    owners=inventories[0][0]
    return dict(slot=slot,mint=mint,supply=info['supply'],holders=len(owners),
                top10_raw=sum(sorted(owners.values(),reverse=True)[:10]),
                ownership_attribution=False)
