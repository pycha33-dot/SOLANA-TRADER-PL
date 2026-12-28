"""Fresh dual-RPC LP custody and supply reconciliation, not lock terms."""
from R19_RESERVE_RPC import account,CPMM,require_cpmm
from R19_RESERVE import decode_pool
from R13_PROOFS import extra
from R28_EVIDENCE import lp
from R17_CLOCK import CLOCK,chain_time
from R26_METADATA import canonical_account
from R61_MARKET_SCHEMA import address

def ids(pair,mint,pool):
    require_cpmm(pool)
    if decode_pool(account(pool,CPMM))['other_mint']!=mint:raise ValueError('pool mint')
    _,lp_mint,vault=extra(pool,mint)
    return [pair,lp_mint,vault,CLOCK]

def verify(record,now):
    pair,mint=address(record['pair']),address(record['mint'])
    keys=record['ids'];reads=record['reads']
    if not 0<=now-record['received']<=30 or len(keys)!=4 or len(set(keys))!=4 or len(reads)!=2 or not set(reads)<={'Helius','Alchemy','Chainstack'}:raise ValueError('scope')
    slots={p:r['context']['slot'] for p,r in reads.items()}
    if len(set(slots.values()))!=1 or any(type(s) is not int or s<=0 for s in slots.values()):raise ValueError('slot')
    rows={p:dict(zip(keys,map(canonical_account,r['value']))) for p,r in reads.items() if len(r['value'])==4}
    left,right=sorted(reads)
    if set(rows)!=set(reads) or rows[left]!=rows[right]:raise ValueError('account consensus')
    a=rows[left]
    if keys!=ids(pair,mint,a[pair]):raise ValueError('identity')
    stamp=chain_time(slots,{p:r[CLOCK] for p,r in rows.items()})
    if stamp is None or not 0<=now-stamp<=30:raise ValueError('clock')
    out=lp(a[pair],mint,a)
    if out is None or not out['custody_observed']:raise ValueError('custody unavailable')
    return dict(out,slot=slots[left],received=min(stamp,record['received']),custody_pct_issued=(100*out['custody_raw']/out['issued_raw'] if out['issued_raw'] else None),terms_verified=False)
