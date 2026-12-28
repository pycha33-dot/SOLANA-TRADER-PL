"""Conservative supply coverage from already replayed SPL accounts.
No identity attribution, no new requests, no inference for Token-2022.
"""
from collections import Counter
from R13_PROOFS import mint_info,u
from R19_RESERVE_RPC import account,TOKEN
from R19_RESERVE import b58
from R61_MARKET_SCHEMA import address

def coverage(mint,rows):
    try:
        mr=rows[mint]
        if mr['owner']!=TOKEN:return None
        info=mint_info(mr,mint)
        if len(account(mr,TOKEN))!=82:return None
        supply=info['supply']; owners=Counter()
        for key,row in rows.items():
            if not isinstance(row,dict) or row.get('owner')!=TOKEN:continue
            raw=account(row,TOKEN)
            if len(raw)!=165 or b58(raw[:32])!=mint:continue
            address(key)
            if raw[108] not in (1,2) or u(raw,109,4):return None
            if u(raw,64):owners[b58(raw[32:64])]+=u(raw,64)
        total=sum(owners.values())
        if total>supply:return None
        return dict(supply=supply,observed_raw=total,holders_lower=len(owners),
                    top10_raw_lower=sum(sorted(owners.values(),reverse=True)[:10]),
                    complete=total==supply)
    except (ValueError,TypeError,KeyError,AttributeError,IndexError):return None
