"""Research acquisition only. No entry proof, signing, or new API endpoint."""
import json,sqlite3,time
from pathlib import Path
from decimal import Decimal
from R11_PAPER_QUOTES import USDC,get,validate
from R19_RESERVE import WSOL
from R61_MARKET_SCHEMA import normalize,address
from R6_SETTINGS import eligible,DEFAULT
from R17_PRIORITY import counts
from R19_POLICY import capacity
from R25_RULE_MODES import active_rules
WALLET_RULES={'wallet_roi_30d_pct','wallet_win_rate_pct','wallet_closed_trades','wallet_max_drawdown_pct','smart_wallets','signal_age_sec','entry_price_drift_pct'}

class RouteRejected(ValueError):
    pass

def route_addresses(mint,proof,amount,now):
    """Fixed two-hop address hint only, without any execution inference."""
    try:validate(proof,USDC,mint,amount,now)
    except (ValueError,TypeError,KeyError,ArithmeticError):raise RouteRejected('ROUTE_INVALID_QUOTE') from None
    d=proof['data']
    if d.get('router')!='metis':raise RouteRejected('ROUTE_NON_METIS')
    if d.get('taker') or d.get('swapMode')!='ExactIn':raise RouteRejected('ROUTE_MODE')
    steps=d.get('routePlan')
    if d.get('candidateSwaps'):raise RouteRejected('ROUTE_DYNAMIC')
    if not isinstance(steps,list):raise RouteRejected('ROUTE_SCHEMA')
    if any(isinstance(x,dict) and isinstance(x.get('swapInfo'),dict) and (x['swapInfo'].get('ammKey')=='DynamicSwap11111111111111111111111111111112' or x.get('candidateSwaps') or x['swapInfo'].get('candidateSwaps')) for x in steps):raise RouteRejected('ROUTE_DYNAMIC')
    if len(steps)!=2:raise RouteRejected('ROUTE_ONE_HOP' if len(steps)==1 else 'ROUTE_HOP_COUNT')
    try:
        for x in steps:
            if ('percent' in x and x['percent']!=100) or ('bps' in x and x['bps']!=10000):raise RouteRejected('ROUTE_SPLIT')
        a,b=[x['swapInfo'] for x in steps]
        if (a['inputMint'],a['outputMint'],b['inputMint'],b['outputMint'])!=(USDC,WSOL,WSOL,mint):raise RouteRejected('ROUTE_DIRECTION')
        bridge,target=address(a['ammKey']),address(b['ammKey'])
        if bridge==target:raise RouteRejected('ROUTE_SAME_POOL')
        return bridge,target
    except RouteRejected:raise
    except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError):raise RouteRejected('ROUTE_SCHEMA') from None

def buy_hint(mint,pair,proof,amount,now):
    bridge,target=route_addresses(mint,proof,amount,now)
    if target!=pair:raise RouteRejected('ROUTE_POOL_NOT_VISIBLE')
    return dict(mint=mint,pair=pair,bridge=bridge,amount=amount,received=proof['received'])

def probe(capture,state,keys,fetch,stopped,available,on_attempt,schedule,layouts=None,on_detail=None,prefer_local=False,allow_unknown=False,on_discovery=None):
    if stopped():return None,'STOP'
    now=time.time()
    if not 0<=now-capture.get('received_unix',0)<=22:return None,'STALE_CAPTURE'
    if any(x['state']['positions'] for x in state['strategies'].values()):return None,'SELL_PRIORITY'
    key=keys.get('Jupiter',{}).get('key')
    # A cached layout can supply an address-only hint without any quote.
    candidates=[]
    for row in capture.get('pairs',[]):
        try:
            if not isinstance(row,dict) or row.get('chainId')!='solana' or row.get('dexId')!='raydium':continue
            normalized=normalize(json.dumps([row]).encode(),capture['received_unix'],now)
            q=next(iter(normalized.values()),None)
            if q is None:continue
            if not eligible(q,state.get('scanner',DEFAULT),now,preliminary=True):continue
            m,p=q['baseToken']['address'],q['pairAddress']
            layout=(layouts or {}).get((p,m))
            if layout:
                from R19_RESERVE_RPC import CPMM
                if layout.get('owner')!=CPMM:continue
            for k,x in state['strategies'].items():
                if capacity(state,k,x,now) is not None or m in x['state'].get('seen',[]):continue
                wallet_only=any(r['field'] in WALLET_RULES for r in active_rules(x))
                bad,neg=counts(q,{'strategies':{k:x}},now)
                if wallet_only:bad+=1000  # lowest-priority diagnostic hint, never a PASS
                n=int(Decimal(str(x['buy']))*1000000)
                if 0<n<=50_000_000:candidates.append((bad,not bool(layout),schedule.buy_attempts.get(m,-1) if schedule else -1,neg,p,m,n,x))
        except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError):continue
    if not candidates:return None,'NO_SUPPORTED_CANDIDATE'
    from R55_ACQUISITION import local_hint
    local=local_hint(candidates,layouts or {},time.time(),allow_unknown=allow_unknown)
    if stopped():return None,'STOP'
    if local and (prefer_local or not key or available()<1):
        if schedule:schedule.buy_attempt(local['mint'])
        if on_detail:on_detail('CPMM_LOCAL_ADDRESS_ONLY' if (local['pair'],local['mint']) in (layouts or {}) else 'RAYDIUM_LAYOUT_UNVERIFIED')
        return local,'LOCAL_ADDRESS_HINT'
    if not key:return None,'NO_JUPITER_KEY'
    _,_,_,_,p,m,n,x=min(candidates,key=lambda t:t[:7])
    if stopped():return None,'STOP'
    if available()<1:return None,'QUOTE_BUDGET'
    on_attempt()
    if schedule:schedule.buy_attempt(m)
    try:
        from R21_QUALIFY import slippage_cap
        quote=get(fetch,key,USDC,m,n,stopped,slippage_cap(x),metis_only=True)
        if stopped() or not 0<=time.time()-capture['received_unix']<=26:return None,'STOP_OR_STALE'
        try:
            bridge,target=route_addresses(m,quote,n,time.time())
            # Other eligible pair for the same mint, amount and configuration
            # may be the actual venue. Never borrow another mint/pool's proof.
            if not any(t[4]==target and t[5]==m and t[6]==n and t[7] is x for t in candidates):
                if on_discovery and not stopped():on_discovery(dict(mint=m,pair=target,received=quote['received']))
                raise RouteRejected('ROUTE_POOL_NOT_VISIBLE')
            if on_detail:on_detail('ROUTE_MATCH_SELECTED' if target==p else 'ROUTE_MATCH_ALTERNATE')
            return buy_hint(m,target,quote,n,time.time()),'BUY_ADDRESS_HINT'
        except RouteRejected as exc:
            if on_detail:on_detail(str(exc))
            if local and not stopped():
                return local,'LOCAL_ADDRESS_HINT'
            return None,'UNSUPPORTED_BUY_ROUTE'
        except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError,IndexError):
            if on_detail:on_detail('ROUTE_SCHEMA')
            return None,'UNSUPPORTED_BUY_ROUTE'
    except Exception as exc:
        from R71_ACTIVE_WORKER import safe_error
        from R39_DIAGNOSTIC import LABELS
        if isinstance(exc,ValueError) and str(exc) in LABELS.values():return None,'QUOTE_NO_ROUTE_OR_AMOUNT'
        return None,'QUOTE_FAILED_'+safe_error(exc)

def pin(path,h,now):
    """One bounded identity, no price or evidence persisted."""
    if not 0<=now-h['received']<=180:raise ValueError('stale pin')
    m,p=address(h['mint']),address(h['pair'])
    with sqlite3.connect(path,timeout=1) as db:
        db.execute('CREATE TABLE IF NOT EXISTS r52_focus(id INT PRIMARY KEY,mint TEXT,pair TEXT,expires REAL)')
        db.execute('INSERT OR REPLACE INTO r52_focus VALUES(1,?,?,?)',(m,p,h['received']+180))

def pinned(path,now):
    try:
        with sqlite3.connect(path,timeout=1) as db:
            x=db.execute('SELECT mint,pair,expires FROM r52_focus WHERE id=1').fetchone()
        if x and 0<x[2]-now<=180:return address(x[0]),address(x[1])
    except (sqlite3.Error,OSError,ValueError,TypeError):pass
    return None

def prioritize(mints,focus,requested,capacity,allow_empty=False):
    """Replace one slot in the existing discovery batch, do not add a call."""
    if (not mints and not allow_empty) or not focus or capacity<=0 or focus[0] in requested:return mints
    return [focus[0]]+[m for m in mints if m!=focus[0]][:capacity-1]

def lane(turn,history_due,route_visible):
    # Use a due history page now, rather than losing it until a modulo coincidence.
    # Preserve a research lane; route work takes only the reserve lane.
    if history_due and turn%2==0:return 'history'
    if route_visible and turn%4!=2:return 'reserve'
    from R41_SCHEDULE import reserve_lane
    return reserve_lane(turn,False)

def lane56(turn,history_due,route_visible,held=False):
    """Use the next affordable page without losing a whole cycle to modulo.
    The 180-second history cooldown preserves other lanes between pages."""
    if history_due and not held:return 'history'
    if turn%4==2:return 'research'
    return lane(turn,False,route_visible)
