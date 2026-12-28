"""Research-only arithmetic. Never emits effective_wsol or a verified verdict.
Raw vault balances for concentrated liquidity are not executable reserves.
"""
from R19_RESERVE import b58, WSOL
from R19_DEX_REGISTRY import recognize
import hashlib, struct

def decode_candidate(account, raw):
    kind=recognize(account)
    if kind=='Raydium AMM v4':
        if len(raw)!=752: raise ValueError('layout')
        offsets=(336,368,400,432)
        fees=(struct.unpack_from('<Q',raw,192)[0],struct.unpack_from('<Q',raw,200)[0])
    elif kind=='PumpSwap':
        if len(raw)<243 or raw[:8]!=hashlib.sha256(b'account:Pool').digest()[:8]: raise ValueError('layout')
        offsets=(139,171,43,75); fees=(0,0)
    else: raise ValueError('unsupported reserve mechanism')
    a,b,m,n=(b58(raw[o:o+32]) for o in offsets)
    if a==b or m==n or WSOL not in (m,n): raise ValueError('identity')
    side=int(n==WSOL)
    return dict(kind=kind,vault=(a,b)[side],other_mint=(n,m)[side],deduction=fees[side])

def research_balance(pool, vault):
    if len(vault)!=165 or b58(vault[:32])!=WSOL or vault[108]!=1 or vault[109:113]!=b'\x01\0\0\0': raise ValueError('vault')
    amount=struct.unpack_from('<Q',vault,64)[0]-pool['deduction']
    if amount<0: raise ValueError('negative reserve')
    return dict(candidate_raw=amount,verified=False,verdict='VETO',kind=pool['kind'])
