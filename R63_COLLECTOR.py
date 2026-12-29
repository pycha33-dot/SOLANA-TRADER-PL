"""Read-only collector candidate. Network release deliberately disabled."""
import json, math, ssl, urllib.request, time
from urllib.parse import quote
RELEASED=False
LIMIT=524288
class NoRedirect(urllib.request.HTTPRedirectHandler):
 def redirect_request(self,*a,**kw): raise ValueError('redirect blocked')
def mint_check(m):
 alphabet='123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz'; n=0
 if not isinstance(m,str) or not 32<=len(m)<=44: raise ValueError('mint')
 for c in m:n=n*58+alphabet.index(c)
 if (n.bit_length()+7)//8+len(m)-len(m.lstrip('1'))!=32:raise ValueError('mint')
 return m
def urls(m):
 m=mint_check(m)
 return {'DexScreener':'https://api.dexscreener.com/token-pairs/v1/solana/'+m,'GeckoTerminal':'https://api.geckoterminal.com/api/v2/networks/solana/tokens/'+m,'Raydium':'https://api-v3.raydium.io/pools/info/mint?mint1='+m+'&poolType=all&poolSortField=liquidity&sortType=desc&pageSize=10&page=1','RugCheck':'https://api.rugcheck.xyz/v1/tokens/'+m+'/report','Jupiter':'https://api.jup.ag/tokens/v2/search?query='+m,'Birdeye':'https://public-api.birdeye.so/defi/token_security?address='+m}
def fetch(source,m):
 if not RELEASED:raise PermissionError('NETWORK RELEASE BLOCKED')
 if source not in ('DexScreener','GeckoTerminal','Raydium','RugCheck'):raise PermissionError('entitlement not verified')
 opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect(),urllib.request.HTTPSHandler(context=ssl.create_default_context()))
 with opener.open(urllib.request.Request(urls(m)[source],headers={'Accept':'application/json','Accept-Encoding':'identity'}),timeout=10) as r:
  if r.status!=200 or r.headers.get('Content-Encoding','identity')!='identity':raise ValueError('HTTP')
  raw=r.read(LIMIT+1)
  if len(raw)>LIMIT:raise ValueError('size')
  decode(raw);return raw

def decode(raw):
 if not isinstance(raw,bytes) or len(raw)>LIMIT:raise ValueError('size')
 def pairs(items):
  d={}
  for k,v in items:
   if k in d:raise ValueError('duplicate key')
   d[k]=v
  return d
 return json.loads(raw,object_pairs_hook=pairs,parse_constant=lambda x: (_ for _ in ()).throw(ValueError(x)))
def scan(mints,transport=fetch):
 if not 1<=len(mints)<=30:raise ValueError('watchlist size')
 for m in mints:mint_check(m)
 for m in dict.fromkeys(mints):
  for source in ('DexScreener','GeckoTerminal','Raydium','RugCheck'):
   raw=transport(source,m);decode(raw);yield source,m,raw
