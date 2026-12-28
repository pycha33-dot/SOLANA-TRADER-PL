"""Bounded, read-only pool inventory. A discovery hint is never security proof."""
from urllib.parse import urlencode
from R61_MARKET_SCHEMA import address, WSOL, num
from R14_RATE import Pause
from R33_QUEUE import remaining
import time
SIZE=40
USDC='EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v'
RAYDIUM='https://api-v3.raydium.io/pools/info/list-v2'
METEORA='https://dlmm.datapi.meteora.ag/pools'
def _mint(v):
    if isinstance(v,dict):v=v.get('address',v.get('mint'))
    return address(v)
def parse(provider,body,liquidity):
    if not isinstance(body,dict):raise ValueError('schema')
    if provider=='Raydium':
        if body.get('success') is not True:raise ValueError('schema')
        rows=body.get('data',{});rows=rows.get('data') if isinstance(rows,dict) else rows
    elif provider=='Meteora':rows=body.get('data')
    else:raise ValueError('provider')
    if not isinstance(rows,list) or len(rows)>SIZE:raise ValueError('schema')
    out=[]
    for r in rows:
        try:
            if provider=='Raydium':
                address(r['id']);a,b=_mint(r['mintA']),_mint(r['mintB'])
            else:
                address(r.get('pool_address',r.get('address')))
                if r.get('is_blacklisted') is True:continue
                a,b=_mint(r['token_x']),_mint(r['token_y'])
            if a==b or num(r['tvl'],0,1e15)<liquidity:continue
            # Existing admission requires a WSOL pair. Other tokens remain hints.
            if WSOL not in (a,b):continue
            m=b if a==WSOL else a
            if m not in (WSOL,USDC):out.append(m)
        except (ValueError,TypeError,KeyError,AttributeError):continue
    return list(dict.fromkeys(out))
def fetch(provider,request,budget,liquidity,stopped,now=None):
    if stopped():raise PermissionError('STOP')
    if remaining(budget,provider)<1:raise Pause('provider quota')
    tick=int((time.time() if now is None else now)//60)
    if provider=='Raydium':
        url=RAYDIUM+'?'+urlencode({'size':SIZE,'sortField':'liquidity' if tick%2 else 'volume24h','sortType':'desc'})
    elif provider=='Meteora':
        url=METEORA+'?'+urlencode({'page':1+(tick//3)%2,'page_size':SIZE,'sort_by':'pool_created_at:desc' if tick%2 else 'volume_24h:desc','filter_by':'is_blacklisted=false'})
    else:raise ValueError('provider')
    return parse(provider,request(url),liquidity)
