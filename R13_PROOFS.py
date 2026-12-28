"""Structural checks from account bytes. No external approval flags."""
from R19_RESERVE import b58
from R19_RESERVE_RPC import account, TOKEN,CPMM,authority
from R19_PUMPSWAP import TOKEN22
from LAB.LP_CUSTODY import raydium_lock_vault,RAYDIUM_CPMM_LOCK_AUTHORITY
from R61_MARKET_SCHEMA import address
from collections import Counter

def u(b,o,n=8):return int.from_bytes(b[o:o+n],'little')

def mint_info(row,mint=None):
    owner=row['owner']
    if owner not in (TOKEN,TOKEN22):raise ValueError('mint owner')
    b=account(row,owner)
    if len(b)<82 or b[45]!=1 or not u(b,36) or b[44]>18:raise ValueError('mint layout')
    if u(b,0,4)!=0 or u(b,46,4)!=0:raise ValueError('mint / freeze authority')
    if len(b)!=82:
        if owner!=TOKEN22 or len(b)<166 or b[165]!=1 or any(b[82:165]):raise ValueError('mint padding')
        if any(b[166:]):
            from R15B_METADATA import verify
            verify(b,mint)
    return dict(supply=u(b,36),decimals=b[44],token2022=owner==TOKEN22)

def extra(pool,mint):
    if pool['owner']!=CPMM:
        from R19_PUMPSWAP import PROGRAM
        if pool['owner']==PROGRAM:
            from R56_PUMP_LP import extra as pump_extra
            return [mint]+pump_extra(pool,mint)
        return [mint]
    lp=b58(account(pool,CPMM)[136:168])
    return [mint,lp,raydium_lock_vault(lp)]

def structural(pool,mint,rows):
    ids=extra(pool,mint)
    info=mint_info(rows[mint],mint)
    result=dict(mint=info,lp_custody=False,terms_verified=False)
    from R14_CREATOR import inspect
    probe=inspect(pool,mint,rows)
    if probe:result['ata14']=probe
    if pool['owner']!=CPMM:
        from R19_PUMPSWAP import PROGRAM
        if pool['owner']==PROGRAM:
            from R56_PUMP_LP import observe
            observation=observe(pool,mint,rows)
            if observation is not None:result['pump_lp56']=observation
        return result
    if len(ids)==1:return result
    _,lp,vault=ids
    if not rows.get(vault) or not rows.get(lp):return result
    l=account(rows[lp],TOKEN);v=account(rows[vault],TOKEN)
    if len(l)!=82 or l[45]!=1 or u(l,0,4)!=1 or b58(l[4:36])!=authority() or u(l,46,4):raise ValueError('LP mint')
    if len(v)!=165 or b58(v[:32])!=lp or b58(v[32:64])!=RAYDIUM_CPMM_LOCK_AUTHORITY or v[108]!=1 or any(u(v,k,4) for k in (72,109,129)):raise ValueError('LP vault')
    if not 0<u(l,36) or u(v,64)>u(l,36):raise ValueError('LP supply')
    result.update(lp_custody=u(v,64)==u(l,36),locked_raw=u(v,64),lp_supply=u(l,36))
    return result

def census(mint,mint_row,records,dev,insiders):
    info=mint_info(mint_row)
    address(dev);address(mint)
    if not insiders:raise ValueError('insider identities missing')
    ids={address(i) for i in insiders}|{dev}
    sums=Counter();seen=set()
    for r in records:
        key=address(r['pubkey'])
        if key in seen:raise ValueError('duplicate')
        seen.add(key)
        raw=account(r['account'],mint_row['owner'])
        if len(raw)!=165 or b58(raw[:32])!=mint or raw[108] not in (1,2):raise ValueError('holder')
        sums[b58(raw[32:64])]+=u(raw,64)
    if sum(sums.values())!=info['supply']:raise ValueError('incomplete census')
    return dict(supply=info['supply'],identified_raw=sum(sums[i] for i in ids),developer_raw=sums[dev],coverage_verified=False)

def dex_diagnostic(row,mint):
    """Fingerprint only. Concentrated and bin liquidity require separate price paths."""
    from R19_DEX_REGISTRY import recognize
    from R19_RESERVE_RPC import un58
    from R19_RESERVE import WSOL
    import hashlib
    kind=recognize(row)
    variants={'Raydium CLMM':('PoolState','ticki i aktywna płynność'),
              'Orca Whirlpool':('Whirlpool','ticki i aktywna płynność'),
              'Meteora DLMM':('LbPair','aktywne przedziały bin'),
              'Meteora DAMM v1':('Pool','udziały skarbców'),
              'Meteora DAMM v2':('Pool','zakres ceny i opłaty')}
    if kind not in variants:return None
    name,need=variants[kind]
    b=account(row,row['owner'])
    if len(b)<72 or b[:8]!=hashlib.sha256(('account:'+name).encode()).digest()[:8]:
        return kind+' – nieznana wersja konta'
    if un58(mint) not in b[8:] or un58(WSOL) not in b[8:]:
        return kind+' – brak potwierdzenia pary z WSOL'
    return kind+' – wymagane dane do wyceny: '+need
