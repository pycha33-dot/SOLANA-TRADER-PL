"""Internal typed proof projection, not a JSON input or a data provider.
A verified component is allowed to supply only its own metrics.
"""
from dataclasses import dataclass
from decimal import Decimal
import math
@dataclass(frozen=True)
class TransactionReview:
    pair:str
    mint:str
    slot:int
    complete:bool
    safe:bool

def uint(n):return type(n) is int and 0<=n<2**64

def fresh(stamp,now):return type(stamp) in (float,int) and math.isfinite(stamp) and 0<=now-stamp<=30

def project(q,now,lock,ownership,simulation,transactions):
    from R16_PRO import Lock,Ownership,Simulation,quote_fields,pinned_pair
    from R12_CONTROL import reserve_ok
    e=q['evidence'];a=q.get('provenance',{}).get('effective_wsol',{});s=a.get('structure',{})
    if not reserve_ok(a,0) or not fresh(a.get('received'),now) or s.get('veto') or not s.get('mint'):return
    binding=(q['pairAddress'],q['baseToken']['address'],a['slot'])
    def match(v,t):return type(v) is t and (v.pair,v.mint,v.slot)==binding
    diag=q['r16_diagnostic']['proof_status']
    if match(lock,Lock) and all(map(uint,(lock.supply,lock.locked,lock.until))) and lock.supply==s.get('lp_supply') and lock.locked==s.get('locked_raw') and 0<lock.locked<=lock.supply and lock.until>now:
        e.update(lp_locked_pct=100*lock.locked/lock.supply,lp_days=(lock.until-now)/86400)
        diag['LP']='ZWERYFIKOWANO'
        q['_r26_lp_until']=lock.until
    if match(ownership,Ownership) and all(map(uint,(ownership.supply,ownership.developer,ownership.insiders))) and 0<=ownership.developer<=ownership.insiders<=ownership.supply==s['mint']['supply'] and ownership.supply>0:
        e.update(developer_pct=100*ownership.developer/ownership.supply,insider_pct=100*ownership.insiders/ownership.supply)
        if uint(ownership.top10_raw) and 0<ownership.top10_raw<=ownership.supply:e['top10_pct']=100*ownership.top10_raw/ownership.supply
        if uint(ownership.holders) and 0<ownership.holders<=ownership.supply:e['holders']=ownership.holders
        if type(ownership.linked_wallets) is bool:e['linked_wallets']=ownership.linked_wallets
        diag['OWNERSHIP']='ZWERYFIKOWANO PODSTAWOWE UDZIAŁY'
    if match(transactions,TransactionReview) and transactions.complete is True and type(transactions.safe) is bool:e['suspicious_tx']=transactions.safe
    if match(simulation,Simulation):
        try:
            vals=(simulation.in_usdc,simulation.bought,simulation.sold,simulation.back_usdc,simulation.decimals)
            if not all(map(uint,vals)) or min(vals[:4])<=0 or simulation.bought!=simulation.sold or simulation.decimals!=s['mint']['decimals'] or simulation.rollback is not True:raise ValueError()
            if simulation.post_buy_hash!=simulation.pre_sell_hash or len(simulation.post_buy_hash)!=64:raise ValueError()
            int(simulation.post_buy_hash,16)
            p=q['paper_quotes']['buy'][str(simulation.in_usdc)]
            f=quote_fields(p,simulation.mint,simulation.in_usdc,now)
            if not pinned_pair(p,simulation.mint,simulation.pair) or (f['raw_qty'],f['back'])!=(simulation.bought,simulation.back_usdc) or (p['buy']['sha256'],p['sell']['sha256'])!=(simulation.buy_sha,simulation.sell_sha):raise ValueError()
            e.update(native_buy=True,native_sell=True,full_sell=True,honeypot=True)
            if type(simulation.rug_safe) is bool:e['rug_pull']=simulation.rug_safe
            if uint(simulation.fee_usdc_raw):e['fee_pct']=float(100*Decimal(simulation.fee_usdc_raw)/Decimal(simulation.in_usdc))
            q['_r26_simulation']=(simulation.in_usdc,simulation.buy_sha,simulation.sell_sha)
            diag['USDC']='ZWERYFIKOWANO'
        except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError):pass
    q['_r26_proof_received']=a['received']

def fresh_fields(q,e,n,now):
    """Commit-time ages; never revive a cached market or a wrong-sized proof."""
    source=q.get('provenance',{})
    for k in ('risk_score','holders','organic_trend_score','market_cap_usd','pullback_pct'):
        a=source.get(k)
        if a is not None and not fresh(a.get('received'),now):e.pop(k,None)
    if '_r27_coverage_received' in q:
        if fresh(q['_r27_coverage_received'],now):e['holders']=q['evidence']['holders']
        else:e.pop('holders',None);e.pop('top10_pct',None)
    a=source.get('effective_wsol',{})
    if a and (not fresh(a.get('received'),now) or ('chain_time' in a and not fresh(a['chain_time'],now))):
        for k in ('effective_wsol','sources','slot_skew','data_age','mint_authority','freeze_authority','token2022','lp_locked_pct','lp_days','developer_pct','insider_pct','top10_pct','linked_wallets','rug_pull','honeypot','native_buy','native_sell','full_sell','fee_pct','suspicious_tx'):e.pop(k,None)
    if '_r29_census_received' in q:
        if fresh(q['_r29_census_received'],now):
            e['holders']=q['evidence']['holders'];e['top10_pct']=q['evidence']['top10_pct']
        else:e.pop('holders',None);e.pop('top10_pct',None)
    if q.get('_capture_received') is not None and not fresh(q['_capture_received'],now):e.clear();return
    if 'data_age' in e and a and ('chain_time' in a or '_capture_received' in q):
        stamp=a.get('chain_time')
        if not fresh(stamp,now):e.pop('data_age',None)
        else:e['data_age']=max(now-stamp,now-a['received'],now-q.get('_capture_received',a['received']))
    if '_r26_lp_until' in q and 'lp_days' in e:e['lp_days']=max(0,(q['_r26_lp_until']-now)/86400)
    if '_r26_simulation' in q:
        try:
            from R16_PRO import quote_fields
            p=q['paper_quotes']['buy'][str(n)]
            quote_fields(p,q['baseToken']['address'],n,now)
            if q['_r26_simulation']!=(n,p['buy']['sha256'],p['sell']['sha256']):raise ValueError()
        except (KeyError,ValueError,TypeError,ArithmeticError):
            for k in ('native_buy','native_sell','full_sell','honeypot','fee_pct','rug_pull'):e.pop(k,None)
