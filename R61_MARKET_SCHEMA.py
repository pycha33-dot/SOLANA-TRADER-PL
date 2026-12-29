"""Pure market schema helpers; no process, network or engine imports."""
import json, math
def num(x,lo,hi):
 if isinstance(x,bool):raise ValueError('bool')
 x=float(x)
 if not math.isfinite(x) or not lo<=x<=hi: raise ValueError("Nieprawidlowa wartosc")
 return x
ALPHABET='123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz'
WSOL='So11111111111111111111111111111111111111112'
def address(s):
 if not isinstance(s,str) or not 32<=len(s)<=44: raise ValueError('address')
 n=0
 for c in s:n=n*58+ALPHABET.index(c)
 if (n.bit_length()+7)//8+len(s)-len(s.lstrip('1'))!=32:raise ValueError('address length')
 return s
def normalize(raw,received,now):
 if len(raw)>524288 or not 0<=now-received<=30:raise ValueError('capture size/time')
 rows=json.loads(raw,parse_constant=lambda x: (_ for _ in ()).throw(ValueError(x)))
 if not isinstance(rows,list) or len(rows)>300:raise ValueError('schema')
 out={}
 for p in rows:
  if p.get('chainId')!='solana' or p.get('quoteToken',{}).get('address')!=WSOL:continue
  mint=address(p['baseToken']['address']);pair=address(p['pairAddress'])
  if mint==WSOL:continue
  price=num(p['priceUsd'],1e-15,1e15);liq=num(p['liquidity']['usd'],0,1e15)
  evidence={'sources':1} # receipt time is not source freshness; reserve is not effective reserve
  q={'chainId':'solana','pairAddress':pair,'quoteToken':{'address':WSOL},'baseToken':{'address':mint,'symbol':str(p['baseToken'].get('symbol','?'))[:30]},'priceUsd':str(price),'liquidity':{'usd':liq},'volume':{},'txns':{},'priceChange':{},'evidence':evidence}
  # Reported quote-side reserve is not verified effective WSOL.
  if p['liquidity'].get('quote') is not None:
   q['liquidity']['quote']=num(p['liquidity']['quote'],0,1e15)
  for field in ('marketCap','fdv'):
   if p.get(field) is not None:q[field]=num(p[field],0,1e15)
  for period,key in [('m5','volume5'),('h1','volume60'),('h24','volume24h')]:
   if p.get('volume',{}).get(period) is not None:q['volume'][period]=evidence[key]=num(p['volume'][period],0,1e15)
  for period in ('m5','h1','h24'):
   tx=p.get('txns',{}).get(period)
   if not isinstance(tx,dict) or not all(side in tx for side in ('buys','sells')):continue
   q['txns'][period]={}
   for side in ('buys','sells'):
    v=num(tx[side],0,1e12)
    if v!=int(v):raise ValueError('count')
    q['txns'][period][side]=int(v)
    if period=='m5':evidence[side+'5']=int(v)
  dex=p.get('dexId')
  if isinstance(dex,str) and dex in ('raydium','pumpswap','pumpfun','meteora','orca'):q['dexId']=dex
  boosts=p.get('boosts')
  if isinstance(boosts,dict) and type(boosts.get('active')) is int and 0<=boosts['active']<=10**9:q['boosts']={'active':boosts['active']}
  for period in ('m5','h1','h6','h24'):
   if p.get('priceChange',{}).get(period) is not None:q['priceChange'][period]=num(p['priceChange'][period],-100,1e9)
  if p.get('pairCreatedAt') is not None:
   created=num(p['pairCreatedAt'],1,now*1000);q['pairCreatedAt']=created;evidence['age_minutes']=(now-created/1000)/60
  if mint in out:raise ValueError('ambiguous pool: select one pool per mint')
  out[mint]=q
 return out
