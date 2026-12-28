import sys,json,time,sqlite3
from R14_RATE import Pause
from pathlib import Path
import R67_COLLECTOR as c
from R6_SETTINGS import DEFAULT
from R63_COLLECTOR import decode,mint_check
import R18_DISCOVERY as d

def cycle(db,budget,transport=None):
 db,budget=Path(db),Path(budget)
 if transport is None:transport=d.fetch
 def reserve(path):
  provider="GeckoTerminal" if d.is_gecko(path) else "DexScreener"
  with sqlite3.connect(budget,timeout=3) as con:
   con.execute("CREATE TABLE IF NOT EXISTS discovery_pause(provider TEXT PRIMARY KEY, until REAL)")
   row=con.execute("SELECT until FROM discovery_pause WHERE provider=?",(provider,)).fetchone()
   if row and row[0]>time.time():raise Pause("provider cooldown")
  if state()['stopped']:raise PermissionError('STOP')
  if d.is_gecko(path) and transport is d.fetch:
   from R41_SCHEDULE import gecko_discovery_turn
   if not gecko_discovery_turn(budget,time.time()):raise Pause('provider cooldown')
  from R14_RATE import reserve as claim
  if not d.is_gecko(path):claim(budget)
  from R11_API_LEDGER import claim as api_claim
  try:api_claim(budget,provider)
  except ValueError as exc:
   if str(exc)=='Limit API':raise Pause('provider quota') from None
   raise
  try:return transport(path)
  except (c.TemporaryHTTP,TimeoutError,ConnectionError) as exc:
   if provider=='GeckoTerminal':
    from R15_API import pause
    pause(budget,provider,getattr(exc,'seconds',60))
   with sqlite3.connect(budget,timeout=3) as con:
    con.execute("INSERT INTO discovery_pause VALUES (?,?) ON CONFLICT(provider) DO UPDATE SET until=max(until,excluded.until)",(provider,time.time()+max(1,getattr(exc,"seconds",10))))
   raise
 def state():
  with sqlite3.connect(db) as s:return json.loads(s.execute('SELECT data FROM state WHERE id=1').fetchone()[0])
 st=state()
 if st['stopped']:raise PermissionError('STOP')
 held=sorted({m for x in st['strategies'].values() for m in x['state']['positions']})
 cfg=st.get('scanner',DEFAULT)
 from R13_DATA import budget as cycle_budget
 from R15B_OBSERVE import held as virtual_held
 from R12_CONTROL import remember,served
 import math
 cap=cycle_budget(cfg['interval'])
 watch=held if st.get("r16") else held+[k for k in virtual_held(st) if k not in held]
 rows=[]; seen=set(); oldest=None; requested=[]; used=0
 deadline=time.monotonic()+12
 from R23_DISCOVERY import pending as missing_pending,record as missing_record,choose as choose_candidates
 retry_list=missing_pending(budget,time.time(),min(cfg['candidates'],30*cap)) if cfg['retry'] else []
 retrying=set(retry_list)
 # Initialise watch table even when positions survive a lost budget database.
 remember(budget,[watch],time.time())
 pair_received38={};source_counts={};source_status={}
 def read_batch(batch):
  nonlocal used,oldest
  used+=1
  requested.extend(batch)
  started=time.time()
  raw=reserve('/tokens/v1/solana/'+','.join(batch))
  part=decode(raw)
  if not isinstance(part,list) or len(part)>300:raise ValueError('pairs')
  matched=set()
  for row in part:
   try:
    if row['chainId']!='solana':continue
    tokens={mint_check(row['baseToken']['address']),mint_check(row['quoteToken']['address'])}
    if not tokens & set(batch):continue
    pair=mint_check(row['pairAddress'])
   except (ValueError,TypeError,KeyError,AttributeError):continue
   matched.update(tokens & set(batch))
   if pair not in seen:
    seen.add(pair);rows.append(row);pair_received38[pair]=started
    oldest=started if oldest is None else min(oldest,started)
  served(budget,batch,time.time())
  missing_record(budget,batch,matched,retrying,time.time())
 def result():
  return dict(source='DexScreener',qualification='UNVERIFIED_RESEARCH_ONLY',received_unix=oldest if oldest is not None else time.time(),profiles=requested,pairs=rows,pair_received38=pair_received38,discovery48=source_counts,discovery49=source_status)
 from R22_CYCLE import rotate
 with sqlite3.connect(budget,timeout=3) as ledger:
  last=dict(ledger.execute("SELECT mint,served FROM r12_watch"))
 watch.sort(key=lambda m:(last.get(m,0),m))
 for i in range(0,min(len(watch),30*max(1,cap-1)),30):
  try:read_batch(watch[i:i+30])
  except (Pause,c.TemporaryHTTP,TimeoutError,ConnectionError):
   if not rows:raise
   return result()
 if used>=cap or (rows and time.monotonic()>=deadline):return result()
 groups=[]
 if transport is d.fetch:
  # Source requests are independent. Same DEX budget, same Gecko cadence;
  # one slow API no longer consumes the entire discovery window.
  from concurrent.futures import ThreadPoolExecutor
  from R19_CONNECTION import Connections
  import R19_CONNECTION as connection
  from R19_SEVEN import discovery
  from R11_DISCOVERY import jupiter
  from R33_QUEUE import remaining
  connection._ledger=budget
  try:keys=Connections(Path(db).parent)._values
  except Exception:keys={}
  def safe(fn):
   try:
    if state()['stopped']:return [],'STOP'
    a=fn();return a,'OK' if a else 'EMPTY'
   except Exception as exc:
    return [],safe_error(exc)
  tick=int(time.time())//max(1,cfg['interval'])
  paths=list(c.DISCOVERY_PATHS)
  n=min(len(paths),max(0,cap-used-1),max(1,cap-used-math.ceil(cfg['candidates']/30)))
  paths=(paths[tick%len(paths):]+paths[:tick%len(paths)])[:n]
  gecko_path=d.GECKO_PATHS[int(time.time()//60)%len(d.GECKO_PATHS)]
  funcs=[lambda:d.candidates(reserve(gecko_path),True)];labels=['GeckoTerminal']
  if not watch and 'Jupiter' in keys and remaining(budget,'Jupiter')>=3:
   funcs.append(lambda:jupiter(connection.request,keys['Jupiter']['key'],lambda:state()['stopped']));labels.append('Jupiter')
  # No new endpoint or key. Alternate recency and volume filters within
  # the existing free host and current request budget.
  funcs.append(lambda:discovery(connection.request,keys.get('DexPaprika',{}).get('key'),lambda:state()['stopped'],order_by='created_at' if tick%2==0 else 'volume_usd_24h',liquidity=cfg['liquidity'],max_pages=1));labels.append('DexPaprika')
  from R49_DEX_FEEDS import fetch as dex_feed
  for provider in ('Raydium','Meteora'):
   funcs.append(lambda p=provider:dex_feed(p,connection.request,budget,cfg['liquidity'],lambda:state()['stopped']));labels.append(provider)
  used+=len(paths)
  funcs.extend(lambda p=p:d.candidates(reserve(p)) for p in paths);labels.extend(['DexScreener']*len(paths))
  with ThreadPoolExecutor(max_workers=10) as ex:
   answers=list(ex.map(safe,funcs))
  groups=[a[0] for a in answers]
  for label,(group,status) in zip(labels,answers):
   source_counts[label]=source_counts.get(label,0)+len(group)
   source_status.setdefault(label,[]).append(status)
 else:
  if not state()['stopped'] and time.monotonic()<deadline-3:
   try:groups.append(d.candidates(reserve(d.GECKO),True))
   except PermissionError:raise
   except Exception:pass
  # A failed discovery source must not discard other successful sources.
  try:
   from R19_CONNECTION import Connections
   import R19_CONNECTION as connection
   from R19_SEVEN import discovery
   connection._ledger=budget
   keys=Connections(Path(db).parent)
   if not watch and 'Jupiter' in keys._values and not state()['stopped']:
    from R11_DISCOVERY import jupiter
    groups.append(jupiter(connection.request,keys._values['Jupiter']['key'],lambda:state()['stopped']))
   if ('DexPaprika' in keys._values or transport is d.fetch) and not state()['stopped'] and time.monotonic()<deadline-3:
    try:groups.append(discovery(connection.request,keys._values.get('DexPaprika',{}).get('key'),lambda:state()['stopped']))
    except Exception:pass
  except Exception:pass
  tick=int(time.time())//max(1,cfg['interval'])
  paths=list(c.DISCOVERY_PATHS)
  n=min(len(paths),max(0,cap-used-1),max(1,cap-used-math.ceil(cfg['candidates']/30)))
  paths=(paths[tick%len(paths):]+paths[:tick%len(paths)])[:n]
  for path in paths:
   if time.monotonic()>=deadline-3:break
   if state()['stopped']:raise PermissionError('STOP')
   if not d.is_gecko(path):used+=1
   try:groups.append(d.candidates(reserve(path),d.is_gecko(path)))
   except (PermissionError,):raise
   except Pause:continue
   except Exception:continue
 # Rotate discovery lists by wall-clock interval, retaining held positions first.
 tick=int(time.time())//max(1,cfg['interval'])
 groups=[g[tick%len(g):]+g[:tick%len(g)] if g else g for g in groups]
 from R12_CONTROL import remember,served
 old=remember(budget,groups,time.time())
 from R41_SCHEDULE import fair_order
 groups,old,retry_list=fair_order(groups,old,retry_list,last,st)
 if old:groups.append(old)
 capacity=max(0,min(cfg['candidates']-len(requested),30*(cap-used)))
 m=choose_candidates(groups,old,retry_list,requested,cfg,capacity)
 from R52_ACQUISITION import pinned,prioritize
 m=prioritize(m,pinned(budget,time.time()),requested,capacity,allow_empty=True)
 if state()['stopped']:raise PermissionError('STOP')
 if not m and not requested:
  if transport is d.fetch:return dict(result(),reason='Brak kandydatów w tym cyklu')
  raise Pause('no discovery')
 for i in range(0,len(m),30):
  if rows and time.monotonic()>=deadline:break
  try:read_batch(m[i:i+30])
  except (Pause,c.TemporaryHTTP,TimeoutError,ConnectionError) as exc:
   source_status.setdefault('DexScreener batches',[]).append(safe_error(exc))
   if not rows:
    if transport is d.fetch:return dict(result(),reason='Odczyt par DEX niedostępny')
    raise
   break
  except (ValueError,OSError) as exc:
   if transport is not d.fetch:raise
   source_status.setdefault('DexScreener batches',[]).append(safe_error(exc))
   continue
 return result()

def safe_error(exc):
 import urllib.error
 from R15_API import Paused
 if isinstance(exc,PermissionError):return 'STOP'
 if isinstance(exc,(Pause,Paused)):return 'COOLDOWN_OR_QUOTA'
 if isinstance(exc,urllib.error.HTTPError):return 'HTTP_'+str(exc.code)
 if isinstance(exc,TimeoutError):return 'TIMEOUT'
 if isinstance(exc,urllib.error.URLError):return 'TRANSPORT'
 if isinstance(exc,sqlite3.Error):return 'SQLITE'
 if isinstance(exc,ValueError):return 'QUOTA' if str(exc)=='Limit API' else 'SCHEMA_OR_VALUE'
 if isinstance(exc,OSError):return 'TRANSPORT'
 return 'INTERNAL_'+type(exc).__name__ if type(exc).__name__ in ('AttributeError','TypeError','KeyError','ImportError','NameError') else 'INTERNAL'

if __name__=='__main__':
 from R14_RATE import Pause
 try:print(json.dumps(cycle(*sys.argv[1:]),allow_nan=False))
 except (Pause,c.TemporaryHTTP,TimeoutError,ConnectionError) as e:
  reason={'rolling quota':'Limit lokalny DEX','provider quota':'Limit dostawcy','provider cooldown':'Przerwa dostawcy','no discovery':'Brak kandydatów'}.get(str(e),'Czas odpowiedzi lub błąd transportu')
  print(json.dumps({'reason':reason,'pause':getattr(e,'seconds',0)}));sys.exit(75)

 except Exception as e:
  # Only controlled error code and code line, never text, URL, payload or credentials.
  import traceback
  frames=traceback.extract_tb(e.__traceback__)
  print(json.dumps({'reason':'Błąd kolektora: '+safe_error(e),'worker_error49':safe_error(e),'worker_line49':frames[-1].lineno if frames else None}));sys.exit(1)
