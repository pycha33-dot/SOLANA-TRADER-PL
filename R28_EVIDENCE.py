"""Same-slot account evidence only. No RPC, guessed identities or admission flags."""
from collections import Counter
from R19_RESERVE_RPC import account, TOKEN, CPMM, authority
from R19_RESERVE import b58
from R13_PROOFS import mint_info,u,extra
from R14_CREATOR import accounts
from LAB.LP_CUSTODY import RAYDIUM_CPMM_LOCK_AUTHORITY
from R61_MARKET_SCHEMA import address


def mint_rows(mint,rows):
    """Select all legacy SPL account rows for a mint from an existing batch."""
    result={}
    for key,row in rows.items():
        if key==mint:result[key]=row;continue
        if not isinstance(row,dict) or row.get('owner')!=TOKEN:continue
        raw=account(row,TOKEN)
        if len(raw)==165 and b58(raw[:32])==mint:result[key]=row
    return result


def ownership(mint,pool,rows):
    info=mint_info(rows[mint],mint)
    if rows[mint]['owner']!=TOKEN or len(account(rows[mint],TOKEN))!=82:raise ValueError('legacy SPL only')
    balances=Counter(); count=0
    for key,row in mint_rows(mint,rows).items():
        if key==mint:continue
        address(key); raw=account(row,TOKEN)
        if raw[108] not in (1,2) or u(raw,109,4):raise ValueError('token account state')
        amount=u(raw,64)
        if amount:balances[b58(raw[32:64])]+=amount;count+=1
    supply=info['supply']; observed=sum(balances.values()); unseen=supply-observed
    if unseen<0:raise ValueError('supply conflict')
    top=sum(sorted(balances.values(),reverse=True)[:10])
    result=dict(supply=supply,observed_raw=observed,unobserved_raw=unseen,holders_lower=len(balances),positive_accounts=count,top10_raw_lower=top,top10_raw_upper=min(supply,top+unseen),complete=unseen==0)
    roles={}
    for _,owner,program,role in accounts(pool,mint):
        if program==TOKEN:
            roles[role]=dict(owner=owner,lower_raw=balances[owner],upper_raw=min(supply,balances[owner]+unseen),complete=unseen==0)
    result['onchain_roles']=roles
    result['insider_attribution_complete']=False
    return result


def lp(pool,mint,rows):
    """CPMM supply accounting, not an attestation of locker conditions."""
    if pool.get('owner')!=CPMM:return None
    raw=account(pool,CPMM); _,lp_mint,vault=extra(pool,mint)
    if not rows.get(lp_mint):return None
    l=account(rows[lp_mint],TOKEN)
    if len(raw)!=637 or len(l)!=82 or l[45]!=1 or l[44]!=raw[330] or u(l,0,4)!=1 or b58(l[4:36])!=authority() or u(l,46,4):raise ValueError('LP mint')
    internal=u(raw,333); issued=u(l,36)
    if not internal or issued>internal:raise ValueError('LP supply contradiction')
    custody=None if vault not in rows else 0
    if rows.get(vault) is not None:
        v=account(rows[vault],TOKEN)
        if len(v)!=165 or b58(v[:32])!=lp_mint or b58(v[32:64])!=RAYDIUM_CPMM_LOCK_AUTHORITY or v[108]!=1 or any(u(v,k,4) for k in (72,109,129)):raise ValueError('LP vault')
        custody=u(v,64)
        if custody>issued:raise ValueError('LP custody contradiction')
    return dict(lp_mint=lp_mint,internal_raw=internal,issued_raw=issued,unissued_gap_raw=internal-issued,custody_raw=custody,custody_observed=vault in rows,issued_outside_custody_raw=None if custody is None else issued-custody,terms_verified=False)


def batch_rows(mint,reads,slots):
    if set(reads)!=set(slots) or len(reads)<2 or len(set(slots.values()))!=1:return None
    selected=[mint_rows(mint,r) for r in reads.values()]
    if any(v!=selected[0] for v in selected[1:]):return None
    return {p:r for p,r in zip(reads,selected)}
