"""PumpSwap LP mint supply reconciliation, using existing quorum accounts.
Source: pump-public-docs/docs/PUMP_SWAP_README.md, Pool state and lp_supply.
This is not a lock contract, withdrawal restriction or approval.
"""
from R19_PUMPSWAP import PROGRAM,TOKEN22,plan
from R19_RESERVE_RPC import account, TOKEN,un58
from R19_RESERVE import b58
from R19_R11_PDA import pda

def identity(pool,mint):
    raw=account(pool,PROGRAM)
    if len(raw)<211:raise ValueError('pool')
    pair=pda([b'pool',raw[9:11],raw[11:43],raw[43:75],raw[75:107]],PROGRAM)[0]
    plan(pair,mint,pool)
    lp=b58(raw[107:139])
    if lp!=pda([b'pool_lp_mint',un58(pair)],PROGRAM)[0]:raise ValueError('lp PDA')
    return pair,lp,int.from_bytes(raw[203:211],'little')
def extra(pool,mint):
    try:return [identity(pool,mint)[1]]
    except (ValueError,TypeError,KeyError,AttributeError,IndexError):return []
def observe(pool,mint,rows):
    try:
        pair,lp,issued=identity(pool,mint)
        item=rows[lp];owner=item['owner']
        if owner not in (TOKEN,TOKEN22):return None
        raw=account(item,owner)
        if len(raw)!=82 or raw[45]!=1 or raw[44]>18 or int.from_bytes(raw[:4],'little')!=1 or b58(raw[4:36])!=pair or int.from_bytes(raw[46:50],'little')!=0:return None
        supply=int.from_bytes(raw[36:44],'little')
        if not 0<=supply<=issued or issued==0:return None
        return dict(lp_mint=lp,pool_supply_raw=issued,mint_supply_raw=supply,difference_raw=issued-supply,terms_verified=False)
    except (ValueError,TypeError,KeyError,AttributeError,IndexError):return None
