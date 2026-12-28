"""PRO PAPER migration and fail-closed evidence assembly. No network or real orders."""
import json,time,math,hashlib
from typing import Optional
from decimal import Decimal
from R20_FILTERS import SPEC,defaults,validate,evaluate
from R12_CONTROL import Snapshot
from R11_PAPER_QUOTES import validate as quote_validate,USDC

def enforce(x):
    """Keep numeric thresholds. Make all configured controls mandatory."""
    original=x.get('filters',{})
    filters=defaults('PRO')
    for key in SPEC:
        if key in original:
            filters[key]['value']=original[key]['value']
            if x.get('r19_choices') is True and original[key]['mode']=='off':filters[key]['mode']='off'
    from R19_POLICY import validate_choices
    validate_choices('PRO',filters)
    x.update(profile='PRO',filters=filters)

def migrate(runtime):
    def apply(s):
        w=s.pop('observe',None)
        if w is not None:
            # One frozen snapshot, including unclosed observational positions, no invented SELL.
            # The existing append-only observation15 journal stays in this database.
            runtime.db.execute('CREATE TABLE IF NOT EXISTS observation16_archive(id INTEGER PRIMARY KEY CHECK(id=1), archived REAL NOT NULL, payload TEXT NOT NULL, sha256 TEXT NOT NULL)')
            payload=json.dumps(w,sort_keys=True,separators=(',',':'),allow_nan=False)
            runtime.db.execute('INSERT INTO observation16_archive VALUES(1,?,?,?)',(time.time(),payload,hashlib.sha256(payload.encode()).hexdigest()))
            s['r16_archive']=dict(operations=w.get('seq',0),open_positions=len(w.get('positions',{})),frozen=True)
        for x in s['strategies'].values():enforce(x)
        s.update(mode='PRO',r16=True,stopped=True)
        # Clear old decisions and market data; preserve balances, settings, positions and journal.
        s.pop('status15',None);s['scanner_rows']=[]
    runtime.change(apply)

def valid_number(x,lo,hi):
    return type(x) in (int,float) and math.isfinite(x) and lo<=x<=hi

def derive(q,received,now,reserve_valid,*,lock=None,ownership=None,simulation=None,transactions=None):
    """Derive only facts justified by the already replayed RPC evidence.

    A custody account or ATA is not a lock-terms or insider attribution proof.
    A WSOL simulation is not a stateful USDC round trip. No report can create
    a trusted Snapshot. This function intentionally returns partial evidence.
    """
    e=q['evidence']; a=q.get('provenance',{}).get('effective_wsol',{})
    for k in ('sources','slot_skew','data_age','mint_authority','freeze_authority','token2022'):
        e.pop(k,None)
    diag={}
    if reserve_valid:
        slots=a.get('rpc_slots',{})
        if len(slots)>=2 and all(type(v) is int and v>0 for v in slots.values()):
            e['sources']=len(slots);e['slot_skew']=max(slots.values())-min(slots.values())
            diag['receipt_age_sec']=max(now-received,now-a['received'])
            # Clock is verified by replay; bounded freshness uses the oldest timestamp.
            stamp=a.get('chain_time')
            if type(stamp) is int and 0<=now-stamp<=30:
                e['data_age']=max(now-stamp,diag['receipt_age_sec'])
                diag['chain_age_sec']=now-stamp
        structure=a.get('structure',{})
        if structure.get('mint') and not structure.get('veto'):
            e.update(mint_authority=True,freeze_authority=True,token2022=True)
        if structure.get('veto'):
            diag['mint']='Odrzucone konto mint lub struktura puli'
        if structure.get('pump_lp56'):diag['pump_lp56']=structure['pump_lp56']
        if type(structure.get('lp_supply')) is int and structure['lp_supply']>0:
            diag['lp_custody_pct']=100*structure['locked_raw']/structure['lp_supply']
        info=structure.get('mint',{})
        if info.get('supply') and 'outside_vault_raw' in structure:
            diag['outside_vault_pct']=100*structure['outside_vault_raw']/info['supply']
        ata=structure.get('ata14')
        if ata and ata.get('supply'):diag['single_ata_pct']=100*ata['raw']/ata['supply']
        if a.get('route28_diagnostic') and q.get('_r28_route_audited'):
            diag['route28_diagnostic']=a['route28_diagnostic']
            diag['route59']=__import__('R59_MAX').route_status(q,now)
        if a.get('route57_math'):diag['route57_math_not_pass']=a['route57_math']
        if a.get('roundtrip15'):
            diag['native_roundtrip']='WSOL: wynik diagnostyczny, brak potwierdzenia pełnej trasy USDC'
    else:diag['rpc']='Brak świeżego, odtwarzalnego dowodu rezerwy'
    diag['proof_status']={'LP':'BRAK WARUNKÓW BLOKADY','OWNERSHIP':'BRAK PEŁNEJ ATRYBUCJI','USDC':'BRAK SYMULACJI CAŁEJ TRASY'}
    q['r16_diagnostic']=diag
    # The assembly refuses missing or mismatched components. Producers are
    # not supplied by the existing market collector for these proof types.
    if reserve_valid and simulation is None and q.get('_r29_route_bundle'):
        from R29_ROUTE_PROOF import verify
        simulation=verify(q,now)
        if simulation is not None:now=__import__('time').time()
    snap=assemble(q,now,lock,ownership,simulation) if reserve_valid else None
    if snap is not None:q['_decoded_snapshot']=snap
    else:
        q.pop('_decoded_snapshot',None);q.pop('_r16_binding',None)
    q.pop('_r26_simulation',None);q.pop('_r26_proof_received',None);q.pop('_r26_lp_until',None)
    gp=q.get('provenance',{}).get('goplus_negative',{}).get('value',[])
    if gp:diag['goplus_negative']=gp
    # Reports are hints only; remove any field with a security implication not
    # established by the runtime. Never convert percentages to a lock proof.
    for k in ('lp_locked_pct','lp_days','developer_pct','insider_pct','top10_pct','linked_wallets','rug_pull','honeypot','native_buy','native_sell','full_sell','ai','suspicious_tx','crash_guard','buy_slippage','sell_slippage','price_impact','fee_pct'):
        e.pop(k,None)
    # Independent verified proofs may populate their own fields. They never
    # substitute for other mandatory controls or make a partial Snapshot.
    if reserve_valid:
        from R26_PROOFS import project
        project(q,now,lock,ownership,simulation,transactions)
        if simulation is not None and simulation.fee_usdc_raw is None and diag['proof_status']['USDC']=='ZWERYFIKOWANO':diag['proof_status']['USDC']='WYKONANIE ZWERYFIKOWANE; BRAK PEŁNYCH OPŁAT'
    q.pop('_r27_coverage_received',None)
    if reserve_valid and q.get('_r28_lp'):diag['lp28']=q['_r28_lp']
    c=q.get('_r27_owner_coverage') if reserve_valid else None
    if c:
        diag['owner_coverage']=c
        if c['complete'] and 'top10_pct' not in e:
            e['holders']=c['holders_lower']
            e['top10_pct']=100*c['top10_raw_lower']/c['supply']
            q['_r27_coverage_received']=min(a['received'],a.get('chain_time',a['received']))
    c29=q.get('_r29_census29')
    q.pop('_r29_census_received',None)
    if c29:
        e['holders']=c29['holders'];e['top10_pct']=100*c29['top10_raw']/c29['supply']
        q['_r29_census_received']=c29['received'];diag['census29']=c29
    if q.get('_r31_mint_age'):diag['mint_age31']=q['_r31_mint_age']
    if q.get('_r29_lp29'):diag['lp29']=q['_r29_lp29']
    if q.get('_r29_history29'):diag['history29']=q['_r29_history29']
    if q.get('_r30_history_summary'):diag['history30_sample']=q['_r30_history_summary']
    if q.get('_r57_historical'):diag['historical57_not_pass']=q['_r57_historical']
    if q.get('provenance',{}).get('research29_status'):diag['research29_status']=q['provenance']['research29_status']
    if reserve_valid:
        from R28_ROUTE_HINT import hint
        for n,proof in q.get('paper_quotes',{}).get('buy',{}).items():
            try:
                h=hint(q['baseToken']['address'],q['pairAddress'],proof,int(n),now)
                diag['route28']=h
                break
            except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError):continue
    if snap is not None:
        e.update(rug_pull=snap.rug_safe,honeypot=True,native_buy=True,native_sell=True,full_sell=True)
        diag['proof_status']={'LP':'ZWERYFIKOWANO','OWNERSHIP':'ZWERYFIKOWANO','USDC':'ZWERYFIKOWANO'}

def quote_leg(q,now):
    d=q['data']
    if d.get('swapMode')!='ExactIn' or d.get('error') or d.get('errorMessage') or d.get('taker'):raise ValueError('Nieprawidłowa trasa')
    # Since 2026-12-21 Jupiter /order may contain a synthetic DynamicSwap
    # venue. It cannot be treated as an account in a fixed-state route proof.
    if any(isinstance(route,dict) and isinstance(route.get('swapInfo'),dict) and route['swapInfo'].get('ammKey')=='DynamicSwap11111111111111111111111111111112' for route in (d.get('routePlan') or [])):
        raise ValueError('Dynamic Swap: brak dowodu stałej trasy')
    from R21_QUALIFY import route_ok
    if not route_ok(d):raise ValueError('Brak spójnej trasy')
    from R61_MARKET_SCHEMA import address
    for route in d['routePlan']:
        swap=route['swapInfo']
        for k in ('ammKey','inputMint','outputMint'):address(swap[k])
    if d.get('expireAt'):
        from datetime import datetime
        expiry=datetime.fromisoformat(d['expireAt'].replace('Z','+00:00'))
        if expiry.tzinfo is None or expiry.timestamp()<=now:raise ValueError('Kwotowanie wygasło')
    for k,lim in [('slippageBps',10000),('feeBps',10000),('priceImpact',100)]:
        if not valid_number(d.get(k),-100 if k=='priceImpact' else 0,lim):raise ValueError('Brak metryki '+k)
    return d['slippageBps']/100,abs(d['priceImpact']),d['feeBps']/100

def exit_value(proof,mint,raw_qty,now):
    out=quote_validate(proof,mint,USDC,raw_qty,now)
    quote_leg(proof,now)
    return out

def quote_fields(proof,mint,n,now):
    """Read-only quote pair. Valid request IDs/amounts do not constitute a simulation."""
    buy=proof['buy'];sell=proof['sell']
    qty=quote_validate(buy,USDC,mint,n,now)
    back=quote_validate(sell,mint,USDC,qty,now)
    if sell['received']<buy['received'] or sell['received']-buy['received']>10:raise ValueError('Niespójny czas kwotowań')
    a,b=quote_leg(buy,now),quote_leg(sell,now)
    return dict(buy_slippage=a[0],sell_slippage=b[0],price_impact=max(a[1],b[1]),quote_fee_pct=a[2]+b[2],roundtrip_loss_pct=float(100*(Decimal(n)-Decimal(back))/Decimal(n)),raw_qty=qty,back=back)

def pinned_pair(proof,mint,pool):
    # This is a quote-path check only, NOT a simulation. All legs touching
    # the purchased mint must use the same verified pool. A route using a
    # different pool cannot borrow the LP evidence of the selected pool.
    for side,key in (('buy','outputMint'),('sell','inputMint')):
        legs=[r['swapInfo'] for r in proof[side]['data']['routePlan'] if r['swapInfo'][key]==mint]
        if not legs or any(r['ammKey']!=pool for r in legs):return False
    return True

def evidence_for(x,q,now):
    """Per-strategy quote diagnostics, never reuse another USD amount."""
    e=dict(q['evidence']); n=int(Decimal(str(x['buy']))*1000000)
    from R26_PROOFS import fresh_fields
    fresh_fields(q,e,n,now)
    for key in ('buy_slippage','sell_slippage','price_impact'):e.pop(key,None)
    try:
        p=q['paper_quotes']['buy'][str(n)]
        f=quote_fields(p,q['baseToken']['address'],n,now)
        from R19_POLICY import flexible
        if not flexible(x) and not pinned_pair(p,q['baseToken']['address'],q['pairAddress']):raise ValueError('Kwotowanie dotyczy innej puli')
        for k in ('buy_slippage','sell_slippage','price_impact'):e[k]=f[k]
        # feeBps excludes some costs and is NOT total fees. Keep fee_pct unset
        # unless a complete execution proof supplies the total.
    except (ValueError,TypeError,KeyError,ArithmeticError):pass
    return e

def check(x,q,now):
    """Full PRO policy plus locally constructed stateful Snapshot, never JSON."""
    if x.get('profile')!='PRO':return False
    validate('PRO',x['filters'])
    snap=q.get('_decoded_snapshot')
    if type(snap) is not Snapshot or snap.usdc_in!=int(Decimal(str(x['buy']))*1000000) or q.get('r16_diagnostic',{}).get('goplus_negative'):return False
    try:
        a=q['provenance']['effective_wsol']
        if not 0<=now-a['received']<=30 or (snap.pair,snap.mint,snap.slot)!=(q['pairAddress'],q['baseToken']['address'],a['slot']):return False
        p=q['paper_quotes']['buy'][str(snap.usdc_in)]
        if q.get('_r16_binding')!=(p['buy']['sha256'],p['sell']['sha256']):return False
        f=quote_fields(p,snap.mint,snap.usdc_in,now)
        if not pinned_pair(p,snap.mint,snap.pair) or (f['raw_qty'],f['back'])!=(snap.tokens_out,snap.usdc_back):return False
    except (KeyError,TypeError,ValueError,ArithmeticError):return False
    return evaluate(x['filters'],evidence_for(x,q,now))[0]

# These types are internal verifier results (not a JSON schema or user input).
# Until each independent producer is available, no market Snapshot is created.
from dataclasses import dataclass
@dataclass(frozen=True)
class Lock:
    pair:str; mint:str; slot:int; supply:int; locked:int; until:int
@dataclass(frozen=True)
class Ownership:
    pair:str; mint:str; slot:int; supply:int; developer:int; insiders:int
    top10_raw:Optional[int]=None; holders:Optional[int]=None; linked_wallets:Optional[bool]=None
@dataclass(frozen=True)
class Simulation:
    pair:str; mint:str; slot:int; in_usdc:int; bought:int; sold:int; back_usdc:int
    decimals:int; rug_safe:bool
    post_buy_hash:str; pre_sell_hash:str; rollback:bool
    buy_sha:str; sell_sha:str
    fee_usdc_raw:Optional[int]=None

def assemble(q,now,lock=None,ownership=None,simulation=None):
    """Complete only from internal verifiers; no construction from dictionaries."""
    a=q.get('provenance',{}).get('effective_wsol',{})
    if not all(type(v) is t for v,t in ((lock,Lock),(ownership,Ownership),(simulation,Simulation))):return None
    if not a.get('structure',{}).get('mint') or a['structure'].get('veto'):return None
    from R12_CONTROL import reserve_ok
    if not reserve_ok(a,0) or not 0<=now-a['received']<=30:return None
    if any((v.pair,v.mint,v.slot)!=(q['pairAddress'],q['baseToken']['address'],a['slot']) for v in (lock,ownership,simulation)):return None
    integers=(lock.supply,lock.locked,lock.until,ownership.supply,ownership.developer,ownership.insiders,simulation.in_usdc,simulation.bought,simulation.sold,simulation.back_usdc,simulation.decimals)
    if not all(type(v) is int and 0<=v<2**64 for v in integers):return None
    info=a['structure']['mint']
    if (lock.supply!=a['structure'].get('lp_supply') or lock.locked!=a['structure'].get('locked_raw')
        or not 0<lock.locked<=lock.supply or lock.until<=now
        or not 0<=ownership.developer<=ownership.insiders<=ownership.supply==info['supply']
        or not 0<simulation.bought==simulation.sold or min(simulation.in_usdc,simulation.back_usdc)<=0
        or simulation.decimals!=info['decimals'] or simulation.rug_safe is not True):return None
    if not (simulation.rollback is True and simulation.post_buy_hash==simulation.pre_sell_hash and len(simulation.post_buy_hash)==64):return None
    try:
        int(simulation.post_buy_hash,16)
        p=q['paper_quotes']['buy'][str(simulation.in_usdc)]
        f=quote_fields(p,lock.mint,simulation.in_usdc,now)
        if not pinned_pair(p,lock.mint,lock.pair):return None
        if (f['raw_qty'],f['back'])!=(simulation.bought,simulation.back_usdc) or (p['buy']['sha256'],p['sell']['sha256'])!=(simulation.buy_sha,simulation.sell_sha):return None
    except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError):return None
    q['_r16_binding']=(simulation.buy_sha,simulation.sell_sha)
    return Snapshot(lock.mint,lock.pair,lock.slot,ownership.supply,ownership.developer,ownership.insiders,lock.supply,lock.locked,lock.until,True,True,simulation.in_usdc,simulation.bought,simulation.sold,simulation.back_usdc,simulation.decimals)

from R16_RISK_REPORT import goplus_negative


def strict_rules(x,q,now):
    if x.get("r24_rules_enabled",True) is False:return []
    from R71_R2_RULES import inspect_rules
    from R27_FLOW import rule_input
    checked=rule_input(q,evidence_for(x,q,now),now)
    p=checked['provenance'].get('pullback_pct',{})
    if not (p.get('source') in ('Birdeye','GeckoTerminal') and valid_number(p.get('received'),now-30,now) and valid_number(p.get('value'),0,100) and p['value']==checked['r9_metrics'].get('pullback_pct')):
        checked['r9_metrics'].pop('pullback_pct',None)
    from R25_RULE_MODES import select_results
    return select_results(x,inspect_rules(x['definition'],checked))
