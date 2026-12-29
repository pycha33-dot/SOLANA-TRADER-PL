"""Offline route candidates and RPC scheduling hints. Never qualification evidence."""
from R11_PAPER_QUOTES import USDC
from R19_RESERVE import decode_pool,WSOL
from R19_RESERVE_RPC import account,CPMM,require_cpmm
from R61_MARKET_SCHEMA import address

# Raydium SDK example: https://github.com/raydium-io/raydium-sdk-V2-demo/blob/master/src/cpmm/swap.ts
# Untrusted bootstrap ADDRESS only; current owner, mints, vaults, programs,
# slot and bytes must be read and validated by the existing verifier.
BRIDGE='7JuwJuNU88gurFnyWeiyGKbFmExMWcmRZntn9imEzdny'

def local_hint(candidates,layouts,now,allow_unknown=False):
    def is_cpmm(p,m):
        try:
            row=layouts[(p,m)]
            require_cpmm(row)
            return decode_pool(account(row,CPMM))['other_mint']==m
        except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError):return False
    # Prefer an already observed bridge; otherwise SDK address is just a hint.
    bridges=sorted(p for p,m in layouts if m==USDC and is_cpmm(p,m))
    bridge=address(bridges[0] if bridges else BRIDGE)
    for _,_,_,_,p,m,n,_ in sorted(candidates,key=lambda t:t[:7]):
        if m not in (USDC,WSOL) and p!=bridge and is_cpmm(p,m):
            return dict(mint=address(m),pair=address(p),bridge=bridge,amount=n,received=now)
    # A missing layout is not a predicate that can ever establish CPMM.
    # Only use it to initiate the existing dual-source discovery+validation.
    if allow_unknown:
        for _,_,_,_,p,m,n,_ in sorted(candidates,key=lambda t:t[:7]):
            if m not in (USDC,WSOL) and p!=bridge and (p,m) not in layouts:
                return dict(mint=address(m),pair=address(p),bridge=bridge,amount=n,received=now)
    return None

def provider_pair(available,samples,cursor):
    from itertools import combinations
    choices=list(combinations(available,2))
    if not choices:return None
    if cursor%4==3:return choices[(cursor//4)%len(choices)]
    def score(pair):
        a,b=pair
        recent=[s[a]==s[b] for s in samples if a in s and b in s][-8:]
        return sum(recent)/len(recent) if len(recent)>=2 else -1
    return max(choices,key=score)

class RPCError(ValueError):
    pass

def rpc_result(r):
    if not isinstance(r,dict) or r.get('id')!=29 or r.get('jsonrpc')!='2.0':
        raise RPCError('RPC_ENVELOPE_INVALID')
    if 'error' in r:
        e=r['error'];code=e.get('code') if isinstance(e,dict) else None
        name={-32601:'RPC_METHOD_UNAVAILABLE',-32602:'RPC_INVALID_PARAMS',-32005:'RPC_NODE_UNHEALTHY',-32016:'RPC_MIN_CONTEXT',-32015:'RPC_TX_VERSION',-32004:'RPC_BLOCK_UNAVAILABLE',-32009:'RPC_HISTORY_UNAVAILABLE',-32010:'RPC_HISTORY_UNAVAILABLE',-32011:'RPC_HISTORY_UNAVAILABLE',-32429:'RPC_RATE_LIMIT',429:'RPC_RATE_LIMIT'}.get(code,'RPC_PROVIDER_ERROR') if type(code) is int else 'RPC_PROVIDER_ERROR'
        raise RPCError(name)
    if r.get('result') is None:raise RPCError('RPC_NULL_RESULT')
    return r['result']

def read_code(exc):
    if type(exc) is RPCError:return str(exc)
    if getattr(exc,'code',None)==429:return 'RPC_RATE_LIMIT'
    if getattr(exc,'code',None) in (401,403):return 'RPC_ACCESS_DENIED'
    if type(exc) is ValueError:
        safe={'Limit odpowiedzi':'RPC_RESPONSE_TOO_LARGE','Limit API':'RPC_LOCAL_BUDGET','Kolejka API pełna':'RPC_QUEUE_FULL','Kolejka API zajęta':'RPC_QUEUE_BUSY'}
        if str(exc) in safe:return safe[str(exc)]
    return 'RPC_TRANSPORT_OR_LIMIT'
