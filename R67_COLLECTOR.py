"""Separate read-only public collector. No engine imports, RPC or credentials."""
import argparse, hashlib, http.client, json, ssl, subprocess, sys, time
from pathlib import Path
from R63_COLLECTOR import decode, mint_check
HOST='api.dexscreener.com'
LIMIT=524288
DISCOVERY='/token-profiles/latest/v1'
DISCOVERY_PATHS=(DISCOVERY,'/token-boosts/latest/v1','/token-boosts/top/v1','/community-takeovers/latest/v1')
def profiles(raw):
    rows=decode(raw)
    if not isinstance(rows,list): raise ValueError('profiles schema')
    return list(dict.fromkeys(mint_check(r['tokenAddress']) for r in rows if isinstance(r,dict) and r.get('chainId')=='solana'))[:30]
class TemporaryHTTP(Exception):
    def __init__(self,seconds): self.seconds=seconds
def fetch(path):
    if path not in DISCOVERY_PATHS and not path.startswith('/tokens/v1/solana/'): raise ValueError('path')
    if path not in DISCOVERY_PATHS:
        m=path.split('/')[-1].split(',')
        if not 1<=len(m)<=30: raise ValueError('batch')
        for x in m: mint_check(x)
    ctx=ssl.create_default_context(); ctx.minimum_version=ssl.TLSVersion.TLSv1_2
    c=http.client.HTTPSConnection(HOST,timeout=8,context=ctx)
    try:
        c.request('GET',path,headers={'Accept':'application/json','Accept-Encoding':'identity','Connection':'close'})
        r=c.getresponse()
        if r.status in (429,500,502,503,504):
            from email.utils import parsedate_to_datetime
            h=r.getheader('Retry-After','60')
            try: delay=int(h) if h.isdigit() else int(parsedate_to_datetime(h).timestamp()-time.time())+1
            except (ValueError,TypeError,OverflowError): delay=60
            raise TemporaryHTTP(max(60,delay))
        if r.status!=200 or r.getheader('Content-Encoding','identity')!='identity': raise ValueError('HTTP status or encoding')
        if sum(len(k)+len(v)+4 for k,v in r.getheaders())>16384: raise ValueError('headers')
        raw=r.read(LIMIT+1); decode(raw); return raw
    finally: c.close()
def collect(transport=fetch):
    raw=transport(DISCOVERY); m=profiles(raw)
    if not m: raise ValueError('no Solana profiles')
    pairs=transport('/tokens/v1/solana/'+','.join(m)); rows=decode(pairs)
    if not isinstance(rows,list) or not rows: raise ValueError('pairs schema')
    for r in rows:
        if r['chainId']!='solana' or not ({r['baseToken']['address'],r['quoteToken']['address']} & set(m)): raise ValueError('pair mismatch')
        mint_check(r['pairAddress'])
    return {'source':'DexScreener','qualification':'UNVERIFIED_RESEARCH_ONLY','received_unix':time.time(),'profiles':m,'pairs':rows,'hashes':[hashlib.sha256(x).hexdigest() for x in (raw,pairs)]}
if __name__=='__main__':
    # Candidate deliberately not released for the unsupported Windows host.
    print('STOP: NETWORK RELEASE BLOCKED; use offline tests');sys.exit(2)
