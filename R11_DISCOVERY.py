"""Authenticated discovery hints, not BUY evidence."""
from R61_MARKET_SCHEMA import address

def jupiter(fetch,key,stopped):
 out=[]
 import time
 paths=('recent','toptrending/5m?limit=100','toptraded/1h?limit=100')
 for path in [paths[int(time.time()//20)%3]]:
  if stopped():break
  try:
   rows=fetch('https://api.jup.ag/tokens/v2/'+path,{'x-api-key':key})
   if not isinstance(rows,list):continue
   for row in rows:
    try:out.append(address(row['id']))
    except (ValueError,TypeError,KeyError):continue
  except Exception:continue
 return list(dict.fromkeys(out))
