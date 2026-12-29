"""Offline evidence screening. Never grants market execution authority.
All inputs remain unqualified; no transport, credentials or ledger writes.
"""
import base64, hashlib, json, struct
SPL='TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA'
PIN='48e356c7a1fabf9c045c624965b5c932b5befdac364c7b6370c5b41a4bb2d05e'
ELF='3bcf0828cf38e5f703adbf31dc1bf81f0a1254dcb176ca950ae52231c20e6d14'
POOL='4AZRPNEfCJ7iw28rJu5aUyeQhYcvdcNm8cswyL51AY9i'
MINT='2qEHjDLDLbuBgRYvsxhc5D6uDWAivNFZGan56P1tpump'
LP='DuNqDLvNEoiiXByykKnHBJYjPZ4xREqqJKzXfBznYPKP'
VAULT='AEwsZFbKVzf2MqADSHHhwqyWmTWYzruTG1HkMw8Mjq5'
PD='A7ZG7ByDi8DpzT9Ab7CiXhvgYTJQmaDPJkMDoPitaCQV'
CLOCK='SysvarC1ock11111111111111111111111111111111'
def need(b,msg):
    if not b: raise ValueError(msg)
def sha(b):return hashlib.sha256(b).hexdigest()
def uint(x):return type(x) is int and 0<=x<2**64
def raw(a,n=None):
    need(a['data'][1]=='base64','ENCODING');b=base64.b64decode(a['data'][0],validate=True)
    need((n is None or len(b)==n) and a.get('space',len(b))==len(b),'SIZE');return b
def u(b,i):return struct.unpack_from('<Q',b,i)[0]
def inventory(rows,mint_bytes,supply):
    """Aggregate actual SPL owner balances; not beneficial ownership attribution."""
    need(uint(supply) and supply>0 and len(mint_bytes)==32,'SUPPLY')
    owners={};seen=set();delegated=0
    for k,a in rows:
        need(k not in seen and a['owner']==SPL and a['executable'] is False,'INVENTORY_ACCOUNT');seen.add(k)
        b=raw(a,165);need(b[:32]==mint_bytes and b[108] in (1,2),'MINT_OR_STATE')
        d=struct.unpack_from('<I',b,72)[0];need(d in (0,1),'DELEGATE');amount=u(b,64);o=b[32:64].hex()
        owners[o]=owners.get(o,0)+amount
        if d:delegated+=min(amount,u(b,121))
    total=sum(owners.values());need(total==supply,'INVENTORY_INCOMPLETE')
    return {'owners':owners,'supply':supply,'delegated_raw':delegated,'top10_raw':sum(sorted(owners.values(),reverse=True)[:10])}
def insider_bounds(inv,identified,proven_noninsiders=()):
    # Only independently established attribution can justify the upper bound.
    # The caller labels are research assumptions, never production proof.
    o=inv['owners'];a=set(identified);b=set(proven_noninsiders);need(not a&b and a|b<=set(o),'ATTRIBUTION')
    lo=sum(o[k] for k in a);hi=inv['supply']-sum(o[k] for k in b)
    return dict(lower_raw=lo,upper_raw=hi,known_exceeds_5pct=lo*100>inv['supply']*5,conditional_upper_within_5pct=hi*100<=inv['supply']*5,insiders_complete=False,decision='VETO')
def lp_review(program,supply,observed_custody):
    need(uint(supply) and (observed_custody is None or (uint(observed_custody) and observed_custody<=supply)),'LP_AMOUNT')
    return dict(program=program,supply_raw=supply,custody_raw=observed_custody,lock_terms_verified=False,required='BURN_HISTORY_OR_QUALIFIED_LOCK' if program=='AMM_V4' else 'QUALIFIED_LOCK_PROGRAM_AND_RECORD',decision='VETO')
def freshness(slots,chain_times,now):
    need(len(slots)==len(chain_times)==2 and all(uint(x) for x in [*slots,*chain_times,now]),'CLOCK_INPUT')
    ages=[now-t for t in chain_times]
    return dict(same_slot=slots[0]==slots[1],ages_seconds=ages,within_30_seconds=all(0<=a<=30 for a in ages),clock_trusted=False,decision='VETO')
def historical(blob):
    need(sha(blob)==PIN,'EXPORT_PIN');x=json.loads(blob);a=x['snapshots']['52021'];b=x['snapshots']['52022'];aa=a['accounts'];bb=b['accounts']
    elf=raw(aa[PD])[45:];need(sha(elf)==ELF and elf==raw(bb[PD])[45:],'ELF_PIN')
    supply=u(raw(aa[MINT],82),36);lp=u(raw(aa[LP],82),36);res=u(raw(aa[VAULT],165),64)-u(raw(aa[POOL],752),192)
    clocks=[struct.unpack_from('<q',raw(s['accounts'][CLOCK],40),32)[0] for s in (a,b)]
    return dict(schema='RC23_R54_HISTORICAL_GATES',mint=MINT,pool=POOL,source_sha256=PIN,elf_sha256=ELF,code_equal=True,programdata_slot=u(raw(aa[PD]),4),upgrade_authority_present=bool(raw(aa[PD])[12]),account_equal=sum(aa[k]==bb[k] for k in aa),account_total=len(aa),slots=[a['slot'],b['slot']],chain_times=clocks,supply_raw=supply,diagnostic_wsol_raw=res,minimum_50_met=res>=50_000_000_000,insiders_complete=False,lp=lp_review('AMM_V4',lp,None),origin_verified=False,clock_trusted=False,same_slot=False,decision='VETO',paper_qualified=False,live=False,actual_trades=0,rpc_new=0,get_new=0)
def scan_continue(candidates,review):
    """Candidate failure is local; unexpected operational failure propagates STOP."""
    need(len(candidates)<=20,'CAP');out=[];seen=set()
    for c in candidates:
        k=c['pool'];need(k not in seen,'DUPLICATE_POOL');seen.add(k)
        try:r=review(c)
        except ValueError as exc:r={'reason':str(exc),'decision':'VETO'}
        out.append(dict(pool=k,review=r,decision='VETO',paper_qualified=False,live=False))
    return out

def related_candidates(owners, edges, seeds):
    """Connected components of supplied transfer/funding indicators, not proof of control.
    Edge provenance must be supplied by a separate historical collector.
    """
    need(len(owners)<=100000 and len(edges)<=200000,'GRAPH_CAP')
    nodes=set(owners);need(set(seeds)<=nodes,'SEEDS');adj={k:set() for k in nodes}
    for a,b,kind in edges:
        need(a in nodes and b in nodes and a!=b and kind in ('shared_funder','early_transfer'),'EDGE')
        adj[a].add(b);adj[b].add(a)
    found=set(seeds);queue=list(found)
    while queue:
        for k in adj[queue.pop()]:
            if k not in found:found.add(k);queue.append(k)
    return dict(candidate_addresses=sorted(found),candidate_balance_raw=sum(owners[k] for k in found),attribution_proven=False,decision='VETO')
