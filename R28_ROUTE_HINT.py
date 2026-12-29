"""Validate already obtained quote route hints; no new quote or RPC request."""
from R11_PAPER_QUOTES import USDC
from R19_RESERVE import WSOL
from R61_MARKET_SCHEMA import address

def hint(mint,pair,proof,amount,now):
    from R16_PRO import quote_fields
    quote_fields(proof,mint,amount,now)
    bd=proof['buy']['data'];sd=proof['sell']['data']
    if any(d.get('candidateSwaps') for d in (bd,sd)):raise ValueError('dynamic route')
    if any(d.get('router','metis')!='metis' for d in (bd,sd)):raise ValueError('non-metis route')
    buy=bd['routePlan'];sell=sd['routePlan']
    def path(steps,src,mid,dst):
        if len(steps)!=2:raise ValueError('not two hops')
        for x in steps:
            if x.get('candidateSwaps') or x['swapInfo'].get('candidateSwaps') or x['swapInfo'].get('ammKey')=='DynamicSwap11111111111111111111111111111112':raise ValueError('dynamic route')
            if ('percent' in x and x['percent']!=100) or ('bps' in x and x['bps']!=10000):raise ValueError('split route')
        a,b=[x['swapInfo'] for x in steps]
        if (a['inputMint'],a['outputMint'],b['inputMint'],b['outputMint'])!=(src,mid,mid,dst):raise ValueError('path')
        return address(a['ammKey']),address(b['ammKey'])
    bridge,target=path(buy,USDC,WSOL,mint);target2,bridge2=path(sell,mint,WSOL,USDC)
    if target!=pair or target2!=pair or bridge!=bridge2 or bridge==pair:raise ValueError('different route pool')
    return dict(mint=mint,pair=pair,bridge=bridge,amount=amount,received=min(proof['buy']['received'],proof['sell']['received']))

def find(quotes,now):
    for mint,item in quotes.items():
        for n,proof in item.get('buy',{}).items():
            try:
                pair=proof['buy']['data']['routePlan'][-1]['swapInfo']['ammKey']
                return hint(mint,pair,proof,int(n),now)
            except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError,IndexError):continue
    return None

def bundle_for(h,ids,responses,received):
    if len(responses)!=2 or len({v[0] for v in responses.values()})!=1:raise ValueError('route quorum')
    slot=next(iter(responses.values()))[0]
    return dict(h,ids=ids,slot=slot,received=received,reads={p:dict(context=dict(slot=s),value=[rows[k] for k in ids]) for p,(s,rows) in responses.items()})

def digest(bundle):
    import json,hashlib
    return hashlib.sha256(json.dumps(bundle,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()

# Thread-local status is isolated per offline worker; fixed codes only.
import threading as _threading
_worker_status=_threading.local()
def reset_worker_status():
    _worker_status.code=None
def worker_status():
    return getattr(_worker_status,'code',None)
def _failed(code):
    _worker_status.code=code
    return None

def run_local(h,ids,responses,received,stopped):
    import json,subprocess,sys,time
    from pathlib import Path
    reset_worker_status()
    if stopped() or len(responses)!=2 or len({v[0] for v in responses.values()})!=1:return _failed('STOP_OR_QUORUM')
    slot=next(iter(responses.values()))[0]
    bundle=bundle_for(h,ids,responses,received)
    try:
        raw=json.dumps(bundle,separators=(',',':'),allow_nan=False).encode()
        if len(raw)>4_000_000:return _failed('BUNDLE_SIZE')
        p=subprocess.run([sys.executable,'-B',str(Path(__file__).with_name('R28_ROUTE.py'))],input=raw,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=6)
        result=json.loads(p.stdout)
        if stopped() or not 0<=time.time()-received<=30:return _failed('EXPIRED_OR_STOP')
        if p.returncode:
            reason=result.get('reason') if isinstance(result,dict) else None
            known={'STALE','EXPIRED','CLOCK','SLOT_ROWS','ACCOUNT_CONFLICT','PROGRAM_HASH','RUNTIME_VERSION','SWAP_FAILED','ROLLBACK','ROLLBACK_LINK','BALANCE_DELTA','ANCILLARY_MUTATION','FULL_EXIT','BUY_STATE','SELL_STATE','NETWORK_FEE','LOCAL_SIGNATURE','MISSING_ACCOUNTS','NO_RUNTIME','INVALID_OR_INCOMPLETE','VM_ERROR'}
            return _failed(reason if reason in known else 'WORKER_EXIT')
        if (result.get('kind')!='LOCAL_CPMM_USDC_ROUTE' or result.get('qualified') is not False or result.get('live') is not False or result.get('actual_trades')!=0 or result.get('slot')!=slot or result.get('pair')!=h['pair'] or result.get('bridge')!=h['bridge'] or result.get('mint')!=h['mint'] or result.get('in_usdc')!=h['amount'] or result.get('rollback') is not True or result.get('state_post_buy')!=result.get('state_pre_sell') or result['bought_raw']!=result['sold_raw'] or result['bought_raw']<=0):return _failed('RESULT_BINDING')
        result['bundle_sha256']=digest(bundle)
        return result
    except subprocess.TimeoutExpired:return _failed('WORKER_TIMEOUT')
    except (ValueError,TypeError,KeyError,AttributeError,OSError):return _failed('WORKER_IO_OR_RESULT')
