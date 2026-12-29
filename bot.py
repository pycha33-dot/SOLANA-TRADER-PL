import curve_engine
import ai_engine
import crash_guard
import threading
import traceback
import json,csv,time,urllib.request,urllib.error,urllib.parse,pathlib,datetime,argparse,math,collections,shutil,subprocess,sys
ROOT=pathlib.Path(__file__).resolve().parent
# DRY-RUN: NO WALLET, NO PRIVATE KEYS, NO SIGNING, NO BROADCAST
CFG=ROOT/'config.json';STATE=ROOT/'portfolio.json';TRADES=ROOT/'transakcje.csv'
COMMANDS=ROOT/'polecenia'; HALT=ROOT/'ZATRZYMANO.txt'
PORTFOLIO_LOCK=threading.RLock()
AI_STATE=ROOT/'ai_nauka.json'
AI_KEYS=('learning_examples','exit_shadow_samples','crash_guard_examples')
RISK_STATUS={'last_success':0.0,'last_attempt':0.0,'missing':0,'latency':0.0,'errors':0}
FALLBACK_NEXT_CHECK={}  # per-mint rate limit for alternative quote endpoint
MISSING_LOG_LAST={}  # suppress repetitive diagnostics
HELD_FETCH_LOCK=threading.RLock()
HELD_QUOTE_CACHE={}  # mint -> (monotonic timestamp, pair); short-lived, not a tradable stale quote
HELD_FETCH_NEXT=0.0
HELD_HTTP_BACKOFF=0.0
HELD_ERROR_STREAK=0

def now():return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')
def load(path,default):
 try:return json.loads(path.read_text(encoding='utf-8'))
 except (OSError,ValueError):return default
def _atomic_json(path,obj):
 tmp=path.with_suffix('.tmp')
 tmp.write_text(json.dumps(obj,indent=2,ensure_ascii=False),encoding='utf-8')
 tmp.replace(path)

def _ai_records(obj,key):
 value=obj.get(key,[]) if isinstance(obj,dict) else []
 return value if isinstance(value,list) else []

def _merge_ai(portfolio,store):
 """Merge by record identity; never discard older labels when changing wallets."""
 for key in AI_KEYS:
  combined=[];seen=set()
  for record in _ai_records(store,key)+_ai_records(portfolio,key):
   if not isinstance(record,dict):continue
   identity=json.dumps(record,sort_keys=True,ensure_ascii=False)
   if identity in seen:continue
   seen.add(identity);combined.append(record)
  portfolio[key]=combined
 portfolio.pop('_ai_fingerprint',None)
 portfolio.pop('_ai_model',None)
 return portfolio

def _save_ai_from_portfolio(portfolio):
 if not isinstance(portfolio,dict):return
 previous=load(AI_STATE,{})
 merged=_merge_ai({key:list(_ai_records(portfolio,key)) for key in AI_KEYS},previous)
 # The AI store is independent of portfolio reset and preserves all examples.
 _atomic_json(AI_STATE,{'format':1,'learning_examples':merged['learning_examples'],
                        'exit_shadow_samples':merged['exit_shadow_samples'],
                        'crash_guard_examples':merged['crash_guard_examples']})

def save(path,obj):
 with PORTFOLIO_LOCK:
  if path==STATE and isinstance(obj,dict):
   _save_ai_from_portfolio(obj)
  _atomic_json(path,obj)
def number(x):
 try:
  v=float(x);return v if math.isfinite(v) else 0.
 except (TypeError,ValueError):return 0.
def fetch(url):
 req=urllib.request.Request(url,headers={'User-Agent':'SolanaPaperResearch/2.0','Accept':'application/json'})
 with urllib.request.urlopen(req,timeout=12) as r:return json.load(r)
def mint_ok(x):return isinstance(x,str) and 32<=len(x)<=44 and all(z in '123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz' for z in x)
# Multiple public DexScreener discovery feeds; no endpoint lists all Solana tokens.
SEARCH_TERMS=('SOL','pump','bonk','pepe','dog','cat','meme','ai','moon','inu','coin','token')
DEX_DISCOVERY_BACKOFF_UNTIL=0.0

def dex_discovery_fetch(url,c):
 global DEX_DISCOVERY_BACKOFF_UNTIL
 if time.monotonic()<DEX_DISCOVERY_BACKOFF_UNTIL:
  raise RuntimeError('DexScreener discovery: pauza po HTTP 429')
 try:
  return fetch(url)
 except urllib.error.HTTPError as exc:
  if exc.code==429:
   DEX_DISCOVERY_BACKOFF_UNTIL=time.monotonic()+max(60,int(c.get('dex_discovery_429_backoff_seconds',600)))
  raise

def discover_dex(c=None):
 c=c or {};result=set();errors=[];by_source={}
 urls=[('profiles','https://api.dexscreener.com/token-profiles/latest/v1'),
       ('boosts','https://api.dexscreener.com/token-boosts/latest/v1'),
       ('boosts_top','https://api.dexscreener.com/token-boosts/top/v1')]
 for term in c.get('discovery_search_terms',SEARCH_TERMS):
  urls.append(('search:'+term,'https://api.dexscreener.com/latest/dex/search?q='+urllib.parse.quote(term)))
 for source,url in urls:
  try:
   data=dex_discovery_fetch(url,c)
   found=set()
   if isinstance(data,list):
    for x in data:
     if not isinstance(x,dict):continue
     a=x.get('tokenAddress')
     if x.get('chainId')=='solana' and mint_ok(a):found.add(a)
   elif isinstance(data,dict):
    for pair in data.get('pairs') or []:
     if not isinstance(pair,dict) or pair.get('chainId')!='solana':continue
     a=(pair.get('baseToken') or {}).get('address')
     if mint_ok(a):found.add(a)
   result.update(found);by_source[source]=len(found)
  except Exception as e:
   errors.append(source+': '+str(e))
   if time.monotonic()<DEX_DISCOVERY_BACKOFF_UNTIL:break
 return result,errors,by_source

# Fifth candidate channel: community-themed DexScreener searches.
# The old /token-community-takeovers/latest/v1 endpoint returned HTTP 404.
# This channel shares DexScreener infrastructure; it is not an independent provider.
def discover_community(c=None):
 c=c or {}
 if not c.get('enable_community_discovery',True):return set(),[],{}
 found=set();errors=[];counts={}
 for term in ('cto','community','takeover'):
  source='community:search:'+term
  try:
   data=dex_discovery_fetch('https://api.dexscreener.com/latest/dex/search?q='+urllib.parse.quote(term),c)
   pairs=data.get('pairs') or [] if isinstance(data,dict) else []
   mints={((pair.get('baseToken') or {}).get('address')) for pair in pairs if isinstance(pair,dict) and pair.get('chainId')=='solana'}
   mints={mint for mint in mints if mint_ok(mint)}
   found.update(mints);counts[source]=len(mints)
  except Exception as exc:
   errors.append(source+': '+str(exc))
   if time.monotonic()<DEX_DISCOVERY_BACKOFF_UNTIL:break
 return found,errors,counts

# GeckoTerminal public pool discovery. API is cached ~60s and rate limited.
# Mint is derived from relationships.base_token, NOT from the pool address.
def gecko_mints(payload):
 found=set()
 if not isinstance(payload,dict):return found
 for pool in payload.get('data') or []:
  if not isinstance(pool,dict):continue
  relation=((pool.get('relationships') or {}).get('base_token') or {}).get('data') or {}
  token_id=relation.get('id','') if isinstance(relation,dict) else ''
  mint=token_id[len('solana_'):] if token_id.startswith('solana_') else ''
  if mint_ok(mint):found.add(mint)
 return found

GECKO_RATE_LIMITED=False
GECKO_BACKOFF_UNTIL=0.0
def discover_gecko(c=None):
 global GECKO_RATE_LIMITED,GECKO_BACKOFF_UNTIL
 c=c or {};found=set();errors=[];counts={}
 if time.monotonic()<GECKO_BACKOFF_UNTIL:
  return found,['gecko: pauza po HTTP 429'],counts
 GECKO_RATE_LIMITED=False
 pages=max(1,min(3,int(c.get('gecko_new_pages',2))))
 requests=[('gecko:new:'+str(page),'https://api.geckoterminal.com/api/v2/networks/solana/new_pools?page='+str(page)) for page in range(1,pages+1)]
 requests.append(('gecko:trending','https://api.geckoterminal.com/api/v2/networks/solana/trending_pools?duration=5m'))
 for name,url in requests:
  try:
   mints=gecko_mints(fetch(url));found.update(mints);counts[name]=len(mints)
  except urllib.error.HTTPError as exc:
   errors.append(name+': HTTP '+str(exc.code))
   if exc.code==429:
    GECKO_RATE_LIMITED=True
    GECKO_BACKOFF_UNTIL=time.monotonic()+max(300,int(c.get('gecko_429_backoff_seconds',600)))
    break
  except Exception as exc:errors.append(name+': '+str(exc))
 return found,errors,counts

# EARLY GEM: supplementary pages of fresh GeckoTerminal Solana pools.
# Only discovers mints; standard market, AI and sellability checks still decide entry.
# Uses the SAME provider/backoff as Gecko discovery to avoid bypassing HTTP 429.
def discover_early_gems(c=None):
 global GECKO_BACKOFF_UNTIL,GECKO_RATE_LIMITED
 c=c or {};found=set();errors=[];counts={}
 if not c.get('enable_early_gem_scanner',True):return found,errors,counts
 if time.monotonic()<GECKO_BACKOFF_UNTIL:
  return found,['early_gem: pauza GeckoTerminal po HTTP 429'],counts
 first=max(1,min(10,int(c.get('gecko_new_pages',2))+1))
 pages=max(1,min(2,int(c.get('early_gem_extra_pages',2))))
 for page in range(first,min(11,first+pages)):
  name='early_gem:new:'+str(page)
  try:
   mints=gecko_mints(fetch('https://api.geckoterminal.com/api/v2/networks/solana/new_pools?page='+str(page)))
   found.update(mints);counts[name]=len(mints)
  except urllib.error.HTTPError as exc:
   errors.append(name+': HTTP '+str(exc.code))
   if exc.code==429:
    GECKO_RATE_LIMITED=True
    GECKO_BACKOFF_UNTIL=time.monotonic()+max(300,int(c.get('gecko_429_backoff_seconds',600)))
    break
  except Exception as exc:errors.append(name+': '+str(exc))
 return found,errors,counts

# OLD GEM REVIVAL: additional activity-based discovery, not an age gate or buy signal.
# Longer GeckoTerminal trending windows can expose previously established pools.
# All discovered mints still go through unchanged entry, momentum, AI and liquidity checks.
def discover_old_gems(c=None):
 global GECKO_BACKOFF_UNTIL,GECKO_RATE_LIMITED
 c=c or {};found=set();errors=[];counts={}
 if not c.get('enable_old_gem_scanner',True):return found,errors,counts
 if time.monotonic()<GECKO_BACKOFF_UNTIL:
  return found,['old_gem: pauza GeckoTerminal po HTTP 429'],counts
 durations=('1h','24h')
 for duration in durations:
  name='old_gem:trending:'+duration
  url='https://api.geckoterminal.com/api/v2/networks/solana/trending_pools?duration='+duration
  try:
   mints=gecko_mints(fetch(url));found.update(mints);counts[name]=len(mints)
  except urllib.error.HTTPError as exc:
   errors.append(name+': HTTP '+str(exc.code))
   if exc.code==429:
    GECKO_RATE_LIMITED=True
    GECKO_BACKOFF_UNTIL=time.monotonic()+max(300,int(c.get('gecko_429_backoff_seconds',600)))
    break
  except Exception as exc:errors.append(name+': '+str(exc))
 return found,errors,counts

# Raydium public pool discovery: fourth independent candidate source.
# Only discovers mint addresses. All market checks and PAPER fills remain unchanged.
RAYDIUM_QUOTE_MINTS={
 'So11111111111111111111111111111111111111112',
 'Es9vMFrzaCERjNxGkU2qYW9uZuhNQ2yS9n9qA7Jc6L1',
 'EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v'
}
def raydium_mints(payload):
 found=set()
 if not isinstance(payload,dict):return found
 data=payload.get('data') or {}
 pools=data.get('data',[]) if isinstance(data,dict) else []
 if not isinstance(pools,list):return found
 for pool in pools:
  if not isinstance(pool,dict):continue
  a=pool.get('mintA') or {};b=pool.get('mintB') or {}
  a=a.get('address') if isinstance(a,dict) else a
  b=b.get('address') if isinstance(b,dict) else b
  for mint in (a,b):
   if mint_ok(mint) and mint not in RAYDIUM_QUOTE_MINTS:found.add(mint)
 return found

def discover_raydium(c=None):
 """Fetch Raydium pool listings; API errors never block the other scanners."""
 c=c or {}
 if not c.get('enable_raydium_discovery',True):return set(),[],{}
 found=set();errors=[];counts={}
 # Two rankings improve diversity; low frequency to avoid rate limits.
 sorts=('volume24h','default')
 for sort in sorts:
  name='raydium:'+sort
  url=('https://api-v3.raydium.io/pools/info/list?poolType=all&poolSortField='
       +sort+'&sortType=desc&pageSize=100&page=1')
  try:
   data=fetch(url)
   if not isinstance(data,dict) or data.get('success') is False:
    raise ValueError('API nie zwrocilo poprawnej listy pul')
   mints=raydium_mints(data);found.update(mints);counts[name]=len(mints)
  except Exception as e:
   status=getattr(e,'code',None)
   errors.append(name+(': HTTP '+str(status) if status else ': niedostepne dane API'))
 return found,errors,counts

def jupiter_mints(payload):
 """Extract only Solana mint addresses from Jupiter token-list records."""
 if isinstance(payload,dict):
  payload=payload.get('tokens',payload.get('data',[]))
 if not isinstance(payload,list):return set()
 found=set()
 for token in payload:
  if not isinstance(token,dict):continue
  mint=token.get('id') or token.get('mint') or token.get('address')
  if mint_ok(mint):found.add(mint)
 return found

def discover_jupiter(c=None):
 """Optional token discovery, not a swap gate. Errors never block PAPER."""
 c=c or {}
 if not c.get('enable_jupiter_discovery',True):return set(),[],{}
 key_file=ROOT/'jupiter_api_key.txt'
 try:key=key_file.read_text(encoding='utf-8').strip()
 except OSError:return set(),[],{'jupiter:brak_klucza':0}
 if not key:return set(),[],{'jupiter:brak_klucza':0}
 found=set();errors=[];counts={}
 feeds=[('jupiter:recent','https://api.jup.ag/tokens/v2/recent'),
        ('jupiter:trending','https://api.jup.ag/tokens/v2/toptrending/5m')]
 for label,url in feeds:
  try:
   req=urllib.request.Request(url,headers={'User-Agent':'SolanaPaperResearch/2.0','Accept':'application/json','x-api-key':key})
   with urllib.request.urlopen(req,timeout=10) as response:data=json.load(response)
   tokens=jupiter_mints(data);found.update(tokens);counts[label]=len(tokens)
  except Exception as exc:
   # Never log URL credentials or key material.
   status=getattr(exc,'code',None)
   errors.append(label+': HTTP '+str(status) if status else label+': blad API')
 return found,errors,counts

def discover_stream_cache(c=None):
 """Independent WS collector; only verified mint strings, not execution signals."""
 path=ROOT/'bot5_stream_mints.json'
 try:
  data=json.loads(path.read_text(encoding='utf-8'))
  now_ts=time.time()
  recent={mint for mint,ts in data.items() if mint_ok(mint) and isinstance(ts,(int,float)) and 0<=now_ts-ts<=int((c or {}).get('stream_token_ttl_seconds',1800))}
  return recent,[],{'pumpportal:stream':len(recent)}
 except (OSError,ValueError,TypeError):return set(),[],{'pumpportal:stream':0}

# Additional independent, keyless REST discovery. A pool address is NEVER a mint.
EXTRA_FEED_BACKOFF={}
SOLANA_QUOTE_MINTS={'So11111111111111111111111111111111111111112','EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v'}
def extra_feed_mints(payload,provider):
 rows=payload if isinstance(payload,list) else (payload.get('pools') or payload.get('data') or []) if isinstance(payload,dict) else []
 if isinstance(rows,dict):rows=rows.get('pools') or rows.get('items') or []
 found=set()
 for item in rows:
  if not isinstance(item,dict):continue
  tokens=[]
  if provider=='venum':
   tokens=[item.get('mintA'),item.get('mintB')]
  else:
   # DexPaprika uses token objects; reject pair/pool addresses.
   for field in ('token0','token1','base_token','quote_token','baseToken','quoteToken'):
    token=item.get(field)
    if isinstance(token,dict):tokens.append(token.get('address') or token.get('id') or token.get('mint'))
   for token in item.get('tokens',[]) if isinstance(item.get('tokens'),list) else []:
    if isinstance(token,dict):tokens.append(token.get('address') or token.get('id') or token.get('mint'))
  for mint in tokens:
   if mint_ok(mint) and mint not in SOLANA_QUOTE_MINTS:found.add(mint)
 return found

def discover_extra_feeds(c=None):
 c=c or {};found=set();errors=[];counts={}
 feeds=[('dexpaprika','https://api.dexpaprika.com/networks/solana/pools/search?order_by=created_at&sort=desc&limit=50&detailed=true'),
        ('venum','https://api.venum.dev/v1/pools/new?limit=100')]
 for name,url in feeds:
  if not c.get('enable_'+name+'_scanner',True):continue
  if time.monotonic()<EXTRA_FEED_BACKOFF.get(name,0):continue
  try:
   mints=extra_feed_mints(fetch(url),name);found.update(mints);counts[name+':new']=len(mints)
  except urllib.error.HTTPError as exc:
   errors.append(name+': HTTP '+str(exc.code))
   EXTRA_FEED_BACKOFF[name]=time.monotonic()+(600 if exc.code in (429,403) else 180)
  except Exception as exc:
   errors.append(name+': '+str(exc)[:120]);EXTRA_FEED_BACKOFF[name]=time.monotonic()+180
 return found,errors,counts

def discover_manual():
 # Optional mint list copied from GMGN or any other explorer, one mint per line.
 path=ROOT/'gmgn_watchlist.txt'
 if not path.exists():return set(),[],{}
 try:
  mints={line.strip() for line in path.read_text(encoding='utf-8-sig').splitlines() if mint_ok(line.strip())}
  return mints,[],{'gmgn:manual':len(mints)}
 except OSError as e:return set(),['gmgn:manual: '+str(e)],{}

def discover(c=None,gecko_enabled=True):
 c=c or {};d,de,dc=discover_dex(c)
 g,ge,gc=discover_gecko(c) if gecko_enabled and c.get('enable_geckoterminal',True) else (set(),[],{})
 m,me,mc=discover_manual()
 return d|g|m,de+ge+me,{**dc,**gc,**mc}

def rotate_watch(pool,positions,c,cursor):
 # Positions always get a quote; rotate the rest to respect API request limits.
 positions=set(positions)
 available=sorted(set(pool)-positions)
 budget=max(0,int(c.get('quotes_per_scan',90))-len(positions))
 if not available or budget<=0:return positions,cursor
 budget=min(budget,len(available))
 selected=[available[(cursor+i)%len(available)] for i in range(budget)]
 return positions|set(selected),(cursor+budget)%len(available)
def activity_score(p):
 m=metrics(p)
 # Ranking is only for discovery priority, not a buy signal.
 return (m['vol'] * (1 + min(m['buys']+m['sells'],500)/100) * (1 + min(m['buys']/max(1,m['sells']),5)/10))

def ranked_watch(pool,positions,c,cursor,cache):
 """Always quote holdings, rotate exploration and favor previously active mints.
 Cached data cannot replace fresh quotes for actual entry/exit decisions.
 """
 positions=set(positions)
 available=sorted(set(pool)-positions)
 budget=max(0,int(c.get('quotes_per_scan',90))-len(positions))
 if not available or budget<=0:return positions,cursor
 budget=min(budget,len(available))
 exploration=max(1,int(budget*c.get('exploration_fraction',0.4)))
 exploration=min(exploration,budget)
 explored=[available[(cursor+i)%len(available)] for i in range(exploration)]
 cursor=(cursor+exploration)%len(available)
 selected=set(explored)
 ranked=sorted((m for m in available if m not in selected),key=lambda m:(activity_score(cache[m]) if m in cache else -1,m),reverse=True)
 selected.update(ranked[:budget-len(selected)])
 return positions|selected,cursor

def active_buy_pressure_score(p):
 """Ranking of recently active candidates, NOT an entry or liquidity waiver."""
 m=metrics(p)
 buys=max(0,m['buys']); sells=max(0,m['sells'])
 if buys<2 or m['vol']<=0 or m['liq']<=0:return 0.0
 # Avoid letting high turnover alone dominate; punish sell-side dominance.
 buy_share=buys/max(1,buys+sells)
 liquidity_factor=min(1.0,m['liq']/3500.0)
 activity=min(3.0,(buys+sells)/40.0)
 return max(0.0,buy_share-0.5)*activity*liquidity_factor*min(2.0,m['vol']/1000.0)

def smart_watch(pool,positions,c,cursor,cache,meta,clock,previously_bought=(),shadow_priority=()):
 """Favor recently discovered and recently quoted active tokens; rotate remaining slots.
 No cached quote is ever used to execute a trade.
 """
 positions=set(positions);bought=set(previously_bought);available=sorted(set(pool)-positions)
 # Reject known old pools BEFORE spending the limited quote budget. Unknown-age
 # candidates remain eligible for discovery, but cannot be bought without age proof.
 # Cache is used only for discovery priority, NEVER as an execution quote.
 if c.get('early_hot_only_enabled',False):
  max_age=float(c.get('early_hot_max_age_minutes',90))*60
  wall=time.time()
  available=[m for m in available if not (m in cache and
    (lambda stamp: stamp is not None and (wall-stamp/1000)>max_age)(
      cache[m].get('_v63_earliest_pair_created_at') if '_v63_earliest_pair_created_at' in cache[m]
      else pair_created_ms(cache[m])))]
 budget=max(0,int(c.get('quotes_per_scan',180))-len(positions))
 if not available or not budget:return positions,cursor
 budget=min(budget,len(available))
 fresh_share=min(0.65,max(0.1,float(c.get('fresh_candidate_fraction',0.45))))
 fresh_budget=min(budget,int(budget*fresh_share))
 fresh_age=float(c.get('fresh_priority_minutes',15))*60
 fresh=[m for m in available if clock-meta.get(m,{}).get('first_seen',0)<=fresh_age]
 fresh.sort(key=lambda m:(m not in bought,meta[m].get('first_seen',0),m),reverse=True)
 selected=set(fresh[:fresh_budget])
 # SHADOW RADAR: recheck rejected but recently rising PAPER candidates.
 # It only affects quote priority; the main entry gate still applies unchanged.
 shadow_budget=min(budget-len(selected),int(budget*float(c.get('shadow_radar_quote_fraction',0.15))))
 selected.update(m for m in shadow_priority if m in available and m not in selected and len(selected)<fresh_budget+shadow_budget)
 # Recently responsive, active quotes are worth another look, but no perpetual monopoly.
 active_budget=min(budget-len(selected),int(budget*float(c.get('active_candidate_fraction',0.25))))
 active=[m for m in available if m not in selected and m in cache and
         clock-meta.get(m,{}).get('last_quote',0)<float(c.get('quote_freshness_minutes',8))*60 and
         meta.get(m,{}).get('misses',0)<int(c.get('quote_miss_threshold',3))]
 active.sort(key=lambda mint:(mint not in bought, active_buy_pressure_score(cache[mint]), meta[mint].get('last_quote',0)),reverse=True)
 selected.update(active[:active_budget])
 # Guaranteed round-robin exploration; deprioritize repeatedly unquoted tokens.
 remaining=[m for m in available if m not in selected]
 healthy=[m for m in remaining if meta.get(m,{}).get('misses',0)<int(c.get('quote_miss_threshold',3))]
 deferred=[m for m in remaining if m not in set(healthy)]
 # Skip missing-quote tokens for a configurable period, then allow retry.
 retry=float(c.get('unquoted_retry_minutes',12))*60
 deferred=[m for m in deferred if clock-meta.get(m,{}).get('last_checked',0)>=retry]
 # First-time mints get priority without excluding older, previously bought mints.
 ordered=([m for m in healthy if m not in bought and not meta.get(m,{}).get('last_checked')] +
          [m for m in healthy if m not in bought and meta.get(m,{}).get('last_checked')] +
          [m for m in deferred if m not in bought] +
          [m for m in healthy if m in bought] + [m for m in deferred if m in bought])
 if ordered:
  start=cursor%len(ordered)
  count=min(budget-len(selected),len(ordered))
  selected.update(ordered[(start+i)%len(ordered)] for i in range(count))
  cursor=(start+count)%len(ordered)
 return positions|selected,cursor

def refresh_pool(pool,positions,discovered,meta,clock,c):
 """Prune stale/unquoted candidates, never held positions; use discovery timestamps not mint sorting."""
 held=set(positions);ttl=float(c.get('candidate_ttl_minutes',35))*60
 for mint in discovered:
  if mint not in meta:meta[mint]={'first_seen':clock,'last_seen':clock,'misses':0}
  else:meta[mint]['last_seen']=clock
 pool.update(discovered);pool.update(held)
 pool={m for m in pool if m in held or (m in meta and clock-meta[m].get('last_seen',0)<=ttl)}
 limit=max(30,int(c.get('max_discovery_pool',1500)))
 if len(pool)>limit:
  rest=sorted(pool-held,key=lambda m:(meta[m].get('last_seen',0),meta[m].get('last_quote',0)),reverse=True)
  pool=held|set(rest[:max(0,limit-len(held))])
 for m in list(meta):
  if m not in pool:del meta[m]
 return pool

def market_failures(p,c):
 """Independent market filters: one token can fail multiple conditions."""
 m=metrics(p);fail=[]
 if m['price']<=0 or m['cap']<c['min_market_cap_usd'] or m['liq']<c['min_liquidity_usd']:fail.append('kapitalizacja / plynnosc')
 if m['cap']>0 and m['liq']/m['cap']<c.get('min_liquidity_to_market_cap_ratio',0):fail.append('slaba plynnosc wzgledem kapitalizacji')
 if m['buys']<c.get('min_5m_buys',0):fail.append('za malo kupujacych')
 if m['sells']<c.get('min_5m_sells',0):fail.append('za malo sprzedajacych')
 if not c['min_5m_change_pct']<=m['change']<=c['max_5m_change_pct']:fail.append('zmiana ceny poza zakresem')
 if m['vol']<c['min_5m_volume_usd']:fail.append('za maly wolumen')
 if m['cap']>0 and m['vol']/m['cap']<c.get('min_5m_volume_to_market_cap',0):fail.append('za maly wolumen / kapitalizacja')
 if m['buys']+m['sells']<c['min_5m_transactions']:fail.append('za malo transakcji')
 if m['sells']>m['buys']*c['max_sells_to_buys_ratio']:fail.append('przewaga sprzedazy')
 if m['buys']/max(1,m['sells'])>c.get('max_buys_to_sells_ratio',8):fail.append('zbyt jednostronny ruch')
 if m['vol']/max(1,m['buys']+m['sells'])<c.get('min_average_trade_usd',0):fail.append('male srednie transakcje')
 if m['vol']/max(1,m['liq'])<c.get('min_5m_volume_to_liquidity',0):fail.append('slaby obrot / plynnosc')
 return fail

def all_filter_counts(quotes,c):
 counts=collections.Counter()
 for p in quotes.values():counts.update(market_failures(p,c))
 return counts

def top_activity_lines(quotes,limit=10):
 lines=[]
 for mint,p in sorted(quotes.items(),key=lambda x:activity_score(x[1]),reverse=True)[:limit]:
  m=metrics(p);sym=str((p.get('baseToken') or {}).get('symbol') or '?')[:12]
  lines.append('  {} | {} | cap ${:,.0f} | vol5m ${:,.0f} | BUY {:.0f} / SELL {:.0f} | cena5m {:+.1f}%'.format(sym,mint[:8],m['cap'],m['vol'],m['buys'],m['sells'],m['change']))
 return lines or ['  brak danych']

def pair_created_ms(pair):
 """DexScreener pairCreatedAt in Unix milliseconds; unknown/future dates are invalid."""
 raw=pair.get('pairCreatedAt') if isinstance(pair,dict) else None
 try:
  value=float(raw)
  return value if math.isfinite(value) and value>1_000_000_000_000 else None
 except (TypeError,ValueError):return None

def age_gate(pair,c,clock=None):
 """Entry only: oldest known trading pool age <= configured minutes."""
 if not c.get('max_token_age_enabled',True):return True,''
 clock=time.time() if clock is None else clock
 created=pair.get('_v63_earliest_pair_created_at') if '_v63_earliest_pair_created_at' in pair else pair_created_ms(pair)
 if created is None:return False,'V64: brak wiarygodnej daty puli'
 age=clock-created/1000
 if age<0:return False,'V64: data puli z przyszlosci'
 if age>float(c.get('max_token_age_minutes',30))*60:return False,'V64: coin starszy niz '+str(c.get('max_token_age_minutes',30))+' minut'
 return True,''

def batch_quotes(mints):
 quotes={};errors=[];mints=sorted(set(mints));earliest={};missing_age=set()
 for i in range(0,len(mints),30):
  try:
   data=fetch('https://api.dexscreener.com/tokens/v1/solana/'+','.join(mints[i:i+30]))
   if not isinstance(data,list):continue
   for p in data:
    if p.get('chainId')!='solana':continue
    mint=(p.get('baseToken') or {}).get('address')
    if mint not in mints:continue
    stamp=pair_created_ms(p)
    if stamp is None:missing_age.add(mint)
    else:earliest[mint]=min(earliest.get(mint,stamp),stamp)
    if number((p.get('liquidity') or {}).get('usd'))>number((quotes.get(mint,{}).get('liquidity') or {}).get('usd')):quotes[mint]=p
  except Exception as e:
   errors.append(str(e))
   # HTTP 429: no immediate retry; retrying amplifies throttling.
   if isinstance(e,urllib.error.HTTPError) and e.code==429:continue
   # One retry for transient errors other than 429.
   time.sleep(0.5)
   try:
    data=fetch('https://api.dexscreener.com/tokens/v1/solana/'+','.join(mints[i:i+30]))
    for pair in data if isinstance(data,list) else []:
     if not isinstance(pair,dict) or pair.get('chainId')!='solana':continue
     mint=(pair.get('baseToken') or {}).get('address')
     if mint in mints:
      stamp=pair_created_ms(pair)
      if stamp is None:missing_age.add(mint)
      else:earliest[mint]=min(earliest.get(mint,stamp),stamp)
     if mint in mints and number((pair.get('liquidity') or {}).get('usd'))>number((quotes.get(mint,{ }).get('liquidity') or {}).get('usd')):quotes[mint]=pair
   except Exception as retry_error:errors.append('ponowna proba: '+str(retry_error))
 for mint,p in quotes.items():
  p['_v63_earliest_pair_created_at']=earliest.get(mint)  # earliest KNOWN pool; missing ages do not erase valid timestamps
 return quotes,errors
def scheduled_held_quotes(held,c,force=False):
 """Shared held-position poll: never re-request on every FAST_RISK tick.
 Cache is only for avoiding network calls; cached snapshots NEVER trigger repeated exits.
 """
 global HELD_FETCH_NEXT,HELD_HTTP_BACKOFF,HELD_ERROR_STREAK
 held=set(held)
 if not held:return {},[],False
 now_m=time.monotonic()
 with HELD_FETCH_LOCK:
  if not force and now_m<max(HELD_FETCH_NEXT,HELD_HTTP_BACKOFF):return {},[],False
  # Reserve next slot before network I/O, preventing duplicate concurrent requests.
  HELD_FETCH_NEXT=now_m+max(20.,float(c.get('held_quote_poll_seconds',30)))
  quotes,errors=batch_quotes(held)
  if errors:
   HELD_ERROR_STREAK=min(8,HELD_ERROR_STREAK+1)
   delay=min(180.,max(30.,2**HELD_ERROR_STREAK*5.))
   if any('429' in str(e) for e in errors):delay=max(delay,180.)
   HELD_HTTP_BACKOFF=time.monotonic()+delay
  else:
   HELD_ERROR_STREAK=0;HELD_HTTP_BACKOFF=0.
  # Missing-only fallback remains separately rate-limited.
  recover_missing_held_quotes(held,quotes,errors)
  return quotes,errors,True

def recover_missing_held_quotes(held, quotes, errors=None, clock=None):
 """Retry missing held tokens using DexScreener's per-token pairs endpoint.
 This is a *new* API observation, never a cached price or fabricated fill.
 Individual retries are limited to once per 25 seconds per token.
 """
 clock=time.time() if clock is None else clock
 errors=errors if errors is not None else []
 for mint in sorted(set(held)-set(quotes)):
  if not mint_ok(mint) or clock<FALLBACK_NEXT_CHECK.get(mint,0):continue
  FALLBACK_NEXT_CHECK[mint]=clock+25
  try:
   data=fetch('https://api.dexscreener.com/token-pairs/v1/solana/'+mint)
   if not isinstance(data,list):
    errors.append('FALLBACK '+mint[:9]+': nieprawidlowy format odpowiedzi');continue
   candidates=[p for p in data if isinstance(p,dict) and p.get('chainId')=='solana' and (p.get('baseToken') or {}).get('address')==mint and number(p.get('priceUsd'))>0]
   if candidates:
    chosen=max(candidates,key=lambda p:number((p.get('liquidity') or {}).get('usd')))
    timestamps=[pair_created_ms(p) for p in candidates]
    chosen['_v63_earliest_pair_created_at']=min(t for t in timestamps if t is not None) if any(t is not None for t in timestamps) else None
    quotes[mint]=chosen
   else:errors.append('FALLBACK '+mint[:9]+': brak aktualnej pary z cena')
  except urllib.error.HTTPError as exc:
   if exc.code==429:FALLBACK_NEXT_CHECK[mint]=clock+180
   errors.append('FALLBACK '+mint[:9]+': HTTP '+str(exc.code))
  except Exception as exc:errors.append('FALLBACK '+mint[:9]+': '+type(exc).__name__)
 return quotes

def report_missing_held(st,quotes,source,clock=None):
 """Identify affected token and age, at most once per minute per source/mint."""
 clock=time.time() if clock is None else clock
 for mint,pos in st.get('positions',{}).items():
  if mint in quotes and metrics(quotes[mint])['price']>0:
   MISSING_LOG_LAST.pop((source,mint),None);continue
  key=(source,mint)
  if clock-MISSING_LOG_LAST.get(key,0)<60:continue
  MISSING_LOG_LAST[key]=clock
  age=clock-number(pos.get('last_accepted_quote_at',0))
  age_label=('%ds'%max(0,int(age))) if 0<=age<1e8 else 'nieznany'
  print(now(),'BRAK WYCENY',source,'| token',pos.get('symbol','?'),'| mint',mint,'| od ostatniej wyceny',age_label,'| NIE SPRZEDANO po starej cenie',flush=True)

def paper_execution_cost(c, liquidity_usd, usd_notional, curve=None, side="buy", price_usd=0):
 """Conservative approximation, NOT an executable DEX quote.
    CPMM symmetric reserves: quote-side reserve approximately half TVL.
 """
 liq=number(liquidity_usd)
 if liq<=0:return None
 notional=max(0.,number(usd_notional))
 if notional>liq*number(c.get('paper_max_trade_liquidity_fraction',0.01)):
  return None
 fee=max(0.,number(c.get('fee_pct_each_side',0)))/100
 base_slip=max(0.,number(c.get('slippage_pct_each_side',0)))/100
 impact=notional/max(liq*0.5,1.)
 total=fee+base_slip+impact
 # When a fresh, non-graduated Pump.fun curve is available, use nonlinear
 # constant-product price impact. Never substitute old reserve data.
 if curve and price_usd>0:
  try:
   token_units=(notional/price_usd)*1e6
   spot_sol_per_token=curve['vsol']/curve['vtoken']
   if side=='buy':
    sol_lamports=token_units*spot_sol_per_token
    tokens_out=curve_engine.quote_buy(curve,sol_lamports,float(c.get('pump_curve_fee_pct',1.25)))
    if not tokens_out:return None
    curve_cost=max(0.,1-tokens_out/token_units)
   else:
    sol_out=curve_engine.quote_sell(curve,token_units,float(c.get('pump_curve_fee_pct',1.25)))
    if sol_out is None:return None
    curve_cost=max(0.,1-sol_out/(token_units*spot_sol_per_token))
   total=max(total,curve_cost+base_slip)
  except (ValueError,TypeError,ZeroDivisionError,OverflowError):return None
 if total>=number(c.get('paper_max_total_cost_per_side_pct',8))/100:return None
 return total

def conservative_flow_score(m, history):
 """Proxy from aggregate data; NOT net USD flow or unique wallets."""
 trades=max(1.,m['buys']+m['sells'])
 buy_fraction=m['buys']/trades
 activity=min(1.,m['vol']/max(1.,m['liq']))
 price_confirmation=max(-1.,min(1.,m['change']/12.))
 prices=[number(v) for v in history if number(v)>0]
 trend=0.
 if len(prices)>=2 and prices[0]>0:
  trend=max(-1.,min(1.,(prices[-1]/prices[0]-1)*12))
 return 40*buy_fraction+25*activity+25*price_confirmation+10*trend

def metrics(p):
 return dict(price=number(p.get('priceUsd')),cap=number(p.get('marketCap')),liq=number((p.get('liquidity') or {}).get('usd')),vol=number((p.get('volume') or {}).get('m5')),change=number((p.get('priceChange') or {}).get('m5')),buys=number(((p.get('txns') or {}).get('m5') or {}).get('buys')),sells=number(((p.get('txns') or {}).get('m5') or {}).get('sells')))
def quote_age_seconds(pos,clock=None):
 clock=time.time() if clock is None else clock
 ts=number(pos.get('last_accepted_quote_at'))
 return max(0,clock-ts) if 0<ts<=clock else float('inf')

def valuation_quality(st,c,clock=None):
 clock=time.time() if clock is None else clock
 limit=max(1,number(c.get('stale_quote_warning_minutes',5)))*60
 cost=(number(c.get('fee_pct_each_side'))+number(c.get('slippage_pct_each_side')))/100
 fresh=stale=unknown=0;fresh_value=stale_value=0.
 for pos in (st.get('positions') or {}).values():
  value=number(pos.get('qty'))*number(pos.get('last_price'))*(1-cost)
  age=quote_age_seconds(pos,clock)
  if age==float('inf'):unknown+=1;stale_value+=value
  elif age>limit:stale+=1;stale_value+=value
  else:fresh+=1;fresh_value+=value
 return dict(fresh=fresh,stale=stale,unknown=unknown,fresh_value=fresh_value,stale_value=stale_value,threshold_minutes=limit/60,verified_equity=number(st.get('cash'))+fresh_value,unpriced_positions=stale+unknown)

def history_audit(st):
 buys=sells=0;net=0.;spent=0.;proceeds=0.;errors=[]
 if TRADES.exists():
  try:
   with TRADES.open('r',encoding='utf-8-sig',newline='') as f:
    for row in csv.DictReader(f):
     action=row.get('action','')
     if action=='BUY':buys+=1;spent+=number(row.get('cash_flow_usd'))
     elif action.startswith('SELL'):sells+=1;proceeds+=number(row.get('cash_flow_usd'));net+=number(row.get('net_profit_usd'))
  except (OSError,csv.Error) as exc:errors.append(str(exc))
 expected=number(st.get('starting_cash_usd',50))+number(st.get('deposits_usd',0))-spent+proceeds
 unmatched=buys-sells-len(st.get('positions') or {})
 return dict(unmatched_transactions=unmatched,buys=buys,sells=sells,closed_state=st.get('closed',0),open=len(st.get('positions') or {}),cash_state=number(st.get('cash')),cash_from_csv=expected,cash_difference=number(st.get('cash'))-expected,closed_difference=number(st.get('closed',0))-sells,errors=errors,note='Roznice moga wynikac z niepelnego lub starszego CSV; nie zmieniamy automatycznie portfela.')

def default_state(c):return {'cash':number(c['initial_cash_usd']),'starting_cash_usd':number(c['initial_cash_usd']),'deposits_usd':0.,'processed_deposits':[],'positions':{},'seen':[],'last_bought_at':{},'closed':0,'samples':{},'flow_samples':{}}
def entry_risk_check(p,c,history):
 """Additional conservative PAPER entry guard; never changes existing holdings."""
 if not c.get('entry_risk_guard_enabled',True):return True,''
 m=metrics(p)
 if m['liq']<number(c.get('entry_min_liquidity_usd',3000)):
  return False,'V38: za mala plynnosc dla bezpieczniejszego wejscia'
 if m['cap']>0 and m['liq']/m['cap']<number(c.get('entry_min_liquidity_cap_ratio',0.08)):
  return False,'V38: zbyt mala plynnosc do kapitalizacji'
 if abs(m['change'])>number(c.get('entry_max_abs_5m_change_pct',25)):
  return False,'V38: skrajny ruch ceny w 5 minut'
 if m['liq']>0 and m['vol']/m['liq']>number(c.get('entry_max_volume_liquidity_ratio',12)):
  return False,'V38: skrajny obrot wzgledem plynnosci'
 prices=[number(x) for x in history if number(x)>0]
 if len(prices)>=3:
  recent=prices[-min(len(prices),6):]
  if min(recent)>0 and (max(recent)/min(recent)-1)*100>number(c.get('entry_max_observed_range_pct',22)):
   return False,'V38: zbyt duza zmiennosc obserwowanych cen'
  if recent[-2]>0 and abs(recent[-1]/recent[-2]-1)*100>number(c.get('entry_max_single_update_pct',12)):
   return False,'V38: nagly skok ceny pomiedzy wycenami'
 return True,''

def active_pool_entry_check(p,c,history):
 """V621: small, explicit pre-buy activity gate; no effect on sell logic."""
 m=metrics(p)
 if m['price']<=0:return False,'ACTIVE_POOL: brak poprawnej ceny'
 if m['buys']<int(c.get('active_min_buys_5m',2)):return False,'ACTIVE_POOL: brak zakupow 5m'
 if m['buys']+m['sells']<int(c.get('active_min_transactions_5m',3)):return False,'ACTIVE_POOL: brak transakcji 5m'
 if m['vol']<number(c.get('active_min_volume_5m_usd',100)):return False,'ACTIVE_POOL: brak wolumenu 5m'
 if m['liq']<number(c.get('active_min_entry_liquidity_usd',600)):return False,'ACTIVE_POOL: za mala plynnosc'
 # V630: pre-buy liquidity and executable round-trip cost checks.
 # This is a PAPER CPMM estimate, NOT a live Jupiter swap quote.
 if c.get('flow_quality_gate_enabled',False):
  if m['cap']<=0 or m['liq']/m['cap']<number(c.get('flow_min_liquidity_cap_ratio',0.025)):
   return False,'FLOW630: plynnosc / kapitalizacja ponizej progu'
  trades=m['buys']+m['sells']
  if trades<=0 or m['vol']/trades<number(c.get('flow_min_avg_trade_usd',18)):
   return False,'FLOW630: zbyt mala srednia transakcja 5m'
  buy_cost=paper_execution_cost(c,m['liq'],number(c.get('buy_usd',1)),side='buy',price_usd=m['price'])
  sell_cost=paper_execution_cost(c,m['liq'],number(c.get('buy_usd',1)),side='sell',price_usd=m['price'])
  if buy_cost is None or sell_cost is None:
   return False,'FLOW630: brak wiarygodnej symulacji kupna i sprzedazy'
  if (buy_cost+sell_cost)*100>number(c.get('flow_max_estimated_roundtrip_cost_pct',2.5)):
   return False,'FLOW630: zbyt wysoki szacowany koszt roundtrip'
 if c.get('active_quality_ai_experiment',False):
  if m['sells']<int(c.get('active_min_sells_5m',3)):return False,'QUALITY: brak dwustronnego handlu'
  if m['sells']>m['buys']*number(c.get('active_max_sells_to_buys_ratio',1.15)):return False,'QUALITY: przewaga sprzedazy'
  if not number(c.get('active_min_5m_change_pct',0.5))<=m['change']<=number(c.get('active_max_5m_change_pct',25)):return False,'QUALITY: cena 5m poza zakresem'
  if m['liq']>0 and m['vol']/m['liq']>number(c.get('active_max_volume_to_liquidity_ratio',5)):return False,'QUALITY: podejrzany obrot / plynnosc'
  ok,risk_reason=entry_risk_check(p,c,history)
  if not ok:return False,'QUALITY: '+risk_reason
 if len(history)<int(c.get('min_observations_before_buy',3)):return False,'ACTIVE_POOL: za malo obserwacji'
 distinct=[number(history[0])]
 for v in history[1:]:
  v=number(v)
  if v>0 and v!=distinct[-1]:distinct.append(v)
 if len(distinct)<int(c.get('min_distinct_price_observations',3)):return False,'ACTIVE_POOL: cena nieruchoma'
 if distinct[0]<=0:return False,'ACTIVE_POOL: bledna historia'
 if sum(b>a for a,b in zip(distinct,distinct[1:]))<int(c.get('momentum_min_up_steps',2)):return False,'ACTIVE_POOL: brak potwierdzonego wzrostu'
 momentum=(m['price']/distinct[0]-1)*100
 if not number(c.get('min_observed_momentum_pct',0.3))<=momentum<=number(c.get('max_observed_momentum_pct',10)):
  return False,'ACTIVE_POOL: momentum poza zakresem'
 return True,'ACTIVE_POOL: aktywny token z potwierdzonym ruchem'

def evaluate_original(p,c,history):
 """Frozen 6.4.0 entry rules for independent counterfactual baseline."""
 baseline=dict(c)
 baseline['aggressive_stage3_paper_enabled']=False
 return evaluate(p,baseline,history)

def stage3_paper_check(p,c):
 """Only a usable fresh quote and executable PAPER buy+sell cost gate.
 Market-quality, momentum, AI and flow thresholds are observational only.
 """
 m=metrics(p)
 if m['price']<=0 or m['liq']<=0:return False,'STAGE3: brak ceny lub plynnosci'
 stake=number(c.get('buy_usd',1))
 buy=paper_execution_cost(c,m['liq'],stake,side='buy',price_usd=m['price'])
 sell=paper_execution_cost(c,m['liq'],stake,side='sell',price_usd=m['price'])
 if buy is None or sell is None or buy>=1 or sell>=1:
  return False,'STAGE3: niewykonalna symulacja kupna/sprzedazy'
 return True,'STAGE3: dopuszczony PAPER (bez filtrow jakosci)'

def active_profit_entry_check(p,c,history):
 """6.5: market quality + actual observed price movement, not blind Stage3.
 Estimates are PAPER only; do not claim a Jupiter execution quote.
 """
 m=metrics(p)
 sym=str((p.get('baseToken') or {}).get('symbol') or '').upper().strip()
 if sym in {'USDT','USDC','USDG','PYUSD','USDS','DAI','EURC','MSOL','BSOL','JITOSOL','CB BTC','CBBTC'}:
  return False,'APE65: stablecoin / wrapped asset poza strategia memecoin'
 if m['cap']<number(c.get('ape65_min_market_cap_usd',10000)):
  return False,'APE65: zbyt mala kapitalizacja'
 if m['liq']<number(c.get('ape65_min_liquidity_usd',5000)):
  return False,'APE65: za mala plynnosc'
 if m['buys']<int(c.get('ape65_min_buys_5m',20)) or m['sells']<int(c.get('ape65_min_sells_5m',5)):
  return False,'APE65: zbyt malo dwustronnych transakcji'
 if m['buys']<=m['sells']*number(c.get('ape65_min_buy_sell_ratio',1.12)):
  return False,'APE65: brak przewagi zakupow'
 if m['vol']<number(c.get('ape65_min_volume_5m_usd',2000)):
  return False,'APE65: za maly wolumen'
 if not number(c.get('ape65_min_change_5m_pct',0.2))<=m['change']<=number(c.get('ape65_max_change_5m_pct',18)):
  return False,'APE65: spadek lub przegrzany wzrost 5m'
 if m['liq'] and m['vol']/m['liq']>number(c.get('ape65_max_volume_liquidity_ratio',8)):
  return False,'APE65: obrot nieproporcjonalny do plynnosci'
 ok,why=entry_risk_check(p,c,history)
 if not ok:return False,'APE65: '+why
 ok,why=active_pool_entry_check(p,c,history)
 if not ok:return False,'APE65: '+why
 stake=number(c.get('buy_usd',1))
 buy=paper_execution_cost(c,m['liq'],stake,side='buy',price_usd=m['price'])
 sell=paper_execution_cost(c,m['liq'],stake,side='sell',price_usd=m['price'])
 if buy is None or sell is None or (buy+sell)*100>number(c.get('ape65_max_roundtrip_cost_pct',2.5)):
  return False,'APE65: koszt roundtrip / brak symulacji'
 return True,'APE65: potwierdzony ruch, aktywnosc i plynnosc PAPER'

def early_hot_gate(p,c,clock=None):
 """Entry-only filter: young, liquid, two-sided, fast markets. No execution guarantee."""
 if not c.get('early_hot_only_enabled',False):return True,''
 ok,why=age_gate(p,dict(c,max_token_age_enabled=True,max_token_age_minutes=c.get('early_hot_max_age_minutes',90)),clock)
 if not ok:return False,'EARLY_HOT: '+why
 created=p.get('_v63_earliest_pair_created_at') if '_v63_earliest_pair_created_at' in p else pair_created_ms(p)
 clock=time.time() if clock is None else clock
 if created is None:return False,'EARLY_HOT: brak daty pary'
 age=(clock-created/1000)/60
 if age<number(c.get('early_hot_min_age_minutes',2)):return False,'EARLY_HOT: zbyt nowa para'
 m=metrics(p)
 if m['liq']<number(c.get('early_hot_min_liquidity_usd',20000)):return False,'EARLY_HOT: plynnosc'
 if m['vol']<number(c.get('early_hot_min_volume_5m_usd',5000)):return False,'EARLY_HOT: wolumen 5m'
 trades=m['buys']+m['sells']
 if trades<number(c.get('early_hot_min_transactions_5m',50)):return False,'EARLY_HOT: transakcje 5m'
 if m['sells']<number(c.get('early_hot_min_sells_5m',5)):return False,'EARLY_HOT: za malo sprzedazy'
 if m['buys']/max(1,trades)<number(c.get('early_hot_min_buy_share',0.55)):return False,'EARLY_HOT: brak przewagi BUY'
 return True,'EARLY_HOT: mloda aktywna para'

def evaluate(p,c,history):
 ok,why=early_hot_gate(p,c)
 if not ok:return False,why
 if c.get("active_profit_engine_65_enabled",False):
  return active_profit_entry_check(p,c,history)
 if c.get('aggressive_stage3_paper_enabled',False):
  return stage3_paper_check(p,c)
 if c.get("active_pool_profit_quality_experiment",False):
  return active_pool_entry_check(p,c,history)
 if c.get('paper_no_entry_filters_experiment',False):
  # PAPER experiment: only pre-buy price movement gate, other market filters remain bypassed.
  if metrics(p)['price']<=0:return False,'MOTION_ONLY: brak dodatniej ceny'
  if len(history)<int(c.get('min_observations_before_buy',3)):return False,'MOTION_ONLY: za malo obserwacji'
  distinct=[history[0]]
  for v in history[1:]:
   if v!=distinct[-1]:distinct.append(v)
  if len(distinct)<int(c.get('min_distinct_price_observations',3)):return False,'MOTION_ONLY: brak ruchu ceny'
  if distinct[0]<=0:return False,'MOTION_ONLY: bledna cena poczatkowa'
  if sum(b>a for a,b in zip(distinct,distinct[1:]))<int(c.get('momentum_min_up_steps',2)):return False,'MOTION_ONLY: brak dwoch wzrostow'
  momentum=(metrics(p)['price']/distinct[0]-1)*100
  if not number(c.get('min_observed_momentum_pct',0.2))<=momentum<=number(c.get('max_observed_momentum_pct',10)):
   return False,'MOTION_ONLY: momentum poza zakresem'
  return True,'MOTION_ONLY: potwierdzony ruch ceny'
 m=metrics(p)
 ok,risk_reason=entry_risk_check(p,c,history)
 if not ok:return False,risk_reason
 if m['price']<=0 or m['cap']<c['min_market_cap_usd'] or m['liq']<c['min_liquidity_usd']:return False,'kapitalizacja / plynnosc'
 if m['cap']>0 and m['liq']/m['cap']<c.get('min_liquidity_to_market_cap_ratio',0):return False,'slaba plynnosc wzgledem kapitalizacji'
 if m['buys']<c.get('min_5m_buys',0):return False,'za malo kupujacych'
 if m['sells']<c.get('min_5m_sells',0):return False,'za malo sprzedajacych - brak dwustronnego handlu'
 if m['change']<c['min_5m_change_pct'] or m['change']>c['max_5m_change_pct']:return False,'silny spadek / przegrzanie'
 if m['vol']<c['min_5m_volume_usd']:return False,'za maly wolumen'
 if m['cap']>0 and m['vol']/m['cap']<c.get('min_5m_volume_to_market_cap',0):return False,'za maly wolumen wzgledem kapitalizacji'
 if m['buys']+m['sells']<c['min_5m_transactions']:return False,'za malo transakcji'
 if m['sells']>m['buys']*c['max_sells_to_buys_ratio']:return False,'przewaga sprzedazy'
 if m['buys']/max(1,m['sells'])>c.get('max_buys_to_sells_ratio',8):return False,'zbyt jednostronny ruch'
 if m['vol']/max(1,m['buys']+m['sells'])<c.get('min_average_trade_usd',0):return False,'zbyt male transakcje'
 if m['vol']/max(1,m['liq'])<c.get('min_5m_volume_to_liquidity',0):return False,'slaby obrot wzgledem plynnosci'
 if len(history)<c['min_observations_before_buy']:return False,'oczekiwanie na obserwacje'
 distinct=[history[0]] if history else []
 for v in history[1:]:
  if v!=distinct[-1]:distinct.append(v)
 if len(distinct)<c.get('min_distinct_price_observations',3):return False,'brak nowych zmian ceny'
 if sum(b>a for a,b in zip(distinct,distinct[1:]))<c.get('momentum_min_up_steps',2):return False,'brak potwierdzonego trendu wzrostowego'
 momentum=(m['price']/distinct[0]-1)*100
 if not c.get('min_observed_momentum_pct',0)<=momentum<=c.get('max_observed_momentum_pct',100):return False,'trend zbyt slaby / zbyt goracy'
 if len(history)>1 and history[0]>0 and m['price']/history[0]-1<c['max_observed_drop_pct']/100:return False,'spadek obserwowany'
 return True,'filtry OK (nie jest audytem rug pull)'
def adaptive_profit_target(st,c):
 """Bounded PAPER-only adaptation using recent closed trades; no look-ahead."""
 base=number(c.get('quick_take_profit_net_pct',2.0))
 if not c.get('adaptive_profit_enabled',True):return base
 history=st.get('closed_trade_returns',[])[-30:]
 if len(history)<int(c.get('adaptive_min_closed_trades',12)):return base
 wins=sum(v>0 for v in history)/len(history)
 # Loss-heavy runs lock profits sooner; good runs keep baseline target.
 return max(number(c.get('adaptive_min_profit_pct',1.25)),min(base,base-(0.50 if wins<0.4 else 0.25 if wins<0.55 else 0)))
def smart_exit_plan(st,c,m,pos,net_pct):
 """PAPER-only bounded adaptation; uses current/previous observations, never future prices."""
 base=adaptive_profit_target(st,c)
 prices=pos.setdefault('smart_prices',[])
 price=number(m.get('price'))
 if price>0 and (not prices or prices[-1]!=price):prices.append(price)
 del prices[:-8]
 ups=sum(b>a for a,b in zip(prices[-5:][:-1],prices[-5:][1:])) if len(prices)>=2 else 0
 downs=sum(b<a for a,b in zip(prices[-5:][:-1],prices[-5:][1:])) if len(prices)>=2 else 0
 buys=number(m.get('buys'));sells=number(m.get('sells'))
 strong=(len(prices)>=3 and ups>=2 and ups>downs and buys>=sells*1.3 and number(m.get('change'))>0 and number(m.get('vol'))>0)
 weak=(len(prices)>=3 and downs>=2 and sells>=buys*1.1)
 returns=st.get('closed_trade_returns',[])[-40:]
 if len(returns)>=int(c.get('smart_min_trades',12)):
  avg=sum(returns)/len(returns)
  winrate=sum(v>0 for v in returns)/len(returns)
 else:avg=0;winrate=0.5
 bonus=(1.0 if avg>0 and winrate>=0.6 else 0.35 if avg>0 else 0)
 target=min(number(c.get('smart_max_profit_target_pct',7)),base+(number(c.get('smart_momentum_bonus_pct',2))+bonus if strong else 0))
 # No momentum-based holding after a significant retreat from the peak.
 peak=number(pos.get('peak_net_profit_pct',net_pct))
 retreat=max(0,peak-net_pct)
 hold=strong and net_pct>0 and retreat<number(c.get('smart_max_peak_retrace_pct',1.2))
 return target,hold,weak

# V60: explainable, conservative online similarity model, PAPER only.
# Uses entry-time information; exit labels are recorded only after a trade closes.
def learning_features(m,history=None):
 history=history or []
 price=number(m.get('price'))
 drift=(price/history[0]-1)*100 if price>0 and history and history[0]>0 else 0
 def band(x,edges):return sum(x>=e for e in edges)
 return [band(m['liq'],[1200,5000,20000,100000]),band(m['vol'],[1000,5000,20000,100000]),
         band(m['buys']+m['sells'],[10,50,200,1000]),
         band(m['buys']/max(1,m['sells']),[0.8,1.2,2,4]),
         band(m['vol']/max(1,m['liq']),[0.03,0.2,1,5]),
         band(m['change'],[-10,0,5,20]),band(drift,[-2,0,1,5])]
def learning_distance(a,b):
 if not isinstance(a,list) or not isinstance(b,list) or len(a)!=7 or len(b)!=7:return 100
 return sum(abs(int(x)-int(y)) for x,y in zip(a,b))
def learning_score(st,c,features):
 records=st.get('learning_examples',[])
 if not c.get('learning_enabled',True) or len(records)<int(c.get('learning_min_examples',20)):
  return 0,0,0
 close=[r for r in records if learning_distance(features,r.get('features'))<=int(c.get('learning_max_distance',3))]
 if len(close)<int(c.get('learning_min_neighbors',8)):return 0,len(close),0
 # Wins and losses are capped: one 1400% pump cannot dominate the model.
 labels=[max(-1,min(1,number(r.get('return_pct'))/10)) for r in close]
 score=sum(labels)/(len(labels)+10) # shrink toward neutral
 return score,len(close),sum(x>0 for x in labels)/len(labels)
def learning_observe(st,c,quotes):
 if not c.get('learning_enabled',True):return
 clock=time.time();shadow=st.setdefault('learning_shadow',{})
 # Follow only a bounded number of candidates to avoid state growth.
 for mint,p in quotes.items():
  m=metrics(p);price=m['price']
  if price<=0:continue
  record=shadow.get(mint)
  if record is None:
   if len(shadow)>=int(c.get('learning_max_shadow',300)):continue
   shadow[mint]={'at':clock,'entry_price':price,'last_price':price,'features':learning_features(m,st.get('samples',{}).get(mint,[])),'min_price':price,'max_price':price,'observations':1,'last_seen_at':clock}
  else:
   record['last_seen_at']=clock;record['last_price']=price;record['min_price']=min(price,number(record.get('min_price')) or price)
   record['max_price']=max(price,number(record.get('max_price')))
   record['observations']=int(record.get('observations',0))+1
 # Label after a fixed observation horizon, including skipped tokens. No future leakage.
 horizon=max(60,number(c.get('learning_shadow_minutes',15))*60)
 for mint,r in list(shadow.items()):
  if clock-number(r.get('at'))<horizon:continue
  if int(r.get('observations',0))>=int(c.get('learning_shadow_min_observations',3)) and clock-number(r.get('last_seen_at'))<=number(c.get('learning_shadow_fresh_seconds',45)):
   entry=number(r.get('entry_price'));last=number(r.get('last_price'))
   if entry>0 and last>0:
    ret=(last/entry-1)*100
    learning_record(st,c,r.get('features'),ret,'SHADOW',mint)
  del shadow[mint]
def learning_record(st,c,features,ret,source,mint):
 if not isinstance(features,list) or len(features)!=7:return
 records=st.setdefault('learning_examples',[])
 records.append({'features':features,'return_pct':round(max(-100,min(500,number(ret))),4),'source':source,'mint':mint,'at':time.time()})
 del records[:-int(c.get('learning_max_examples',1200))]

# 6.3.2 WINNER DNA: similarity to realized winners AND losers, no hindsight features.
# SHADOW is default. Historical examples are never treated as guaranteed fills.
def winner_dna_score(st,c,features):
 if not isinstance(features,list) or len(features)!=7:return None,0
 records=[r for r in st.get('learning_examples',[]) if r.get('source')=='TRADE'
          and isinstance(r.get('features'),list) and len(r['features'])==7]
 # No label from current candidate or still-open positions is used.
 matches=sorted(((learning_distance(features,r['features']),r) for r in records),key=lambda x:x[0])
 matches=[r for distance,r in matches if distance<=int(c.get('winner_dna_max_distance',5))]
 neighbors=min(len(matches),int(c.get('winner_dna_max_neighbors',30)))
 minimum=max(5,int(c.get('winner_dna_min_neighbors',12)))
 if neighbors<minimum:return None,neighbors
 # Clamp extreme paper anomalies and shrink small samples toward neutral.
 returns=[max(-10.,min(10.,number(r.get('return_pct')))) for r in matches[:neighbors]]
 return round(sum(returns)/(neighbors+minimum),4),neighbors

def ai_refresh(st,c):
 """Rebuild only after labels change; use time-ordered validation."""
 if not c.get('ai_enabled',True):return {'active':False,'reason':'AI wylaczone'}
 examples=st.get('learning_examples',[])
 fingerprint=(len(examples),examples[-1].get('at') if examples else None)
 if st.get('_ai_fingerprint')!=fingerprint:
  st['_ai_model']=ai_engine.assess(examples,c)
  st['_ai_fingerprint']=fingerprint
 return st.get('_ai_model',{'active':False,'reason':'brak danych'})

def exit_accounting_check(pos, quantity, basis):
 """Reject invalid or over-sized PAPER tranches; no state mutation."""
 original_qty=number(pos.get('initial_qty',pos.get('qty',0)))
 original_basis=number(pos.get('initial_spent',pos.get('spent',0)))
 sold_qty=number(pos.get('sold_qty',0))
 sold_basis=number(pos.get('sold_basis',0))
 remaining_qty=number(pos.get('qty',0))
 remaining_basis=number(pos.get('spent',0))
 return (all(math.isfinite(x) for x in (quantity,basis,original_qty,original_basis,sold_qty,sold_basis,remaining_qty,remaining_basis))
         and original_qty>0 and original_basis>0 and quantity>0 and basis>0
         and quantity<=remaining_qty*(1+1e-8) and basis<=remaining_basis*(1+1e-8)
         and sold_qty+quantity<=original_qty*(1+1e-8)
         and sold_basis+basis<=original_basis*(1+1e-8))

def exit_shadow_observe(st,c,mint,pos,net_pct,flow):
 """Observe exit opportunities; shadow labels never authorize sales."""
 if not c.get('exit_shadow_enabled',True):return
 stats=st.setdefault('exit_shadow_stats',{'observations':0,'positive':0,'negative':0,'peak_given_back':0})
 stats['observations']+=1
 if net_pct>0:stats['positive']+=1
 else:stats['negative']+=1
 if number(pos.get('peak_net_profit_pct',-100))>=number(c.get('profit_guard_activation_net_pct',.75)) and net_pct<0:
  stats['peak_given_back']+=1
 # Bounded memory, no market-filter or trade changes.
 records=st.setdefault('exit_shadow_samples',[])
 if not records or records[-1].get('mint')!=mint or abs(records[-1].get('net_pct',0)-net_pct)>=.25:
  records.append({'mint':mint,'net_pct':round(net_pct,3),'peak_net_pct':round(number(pos.get('peak_net_profit_pct',-100)),3),'flow_buy':flow['buys'],'flow_sell':flow['sells'],'at':time.time()})
 del records[:-max(50,int(c.get('exit_shadow_max_samples',1200)))]

def missing_quote_policy(st,c,quotes,clock=None):
 """PAPER-only bounded isolation of a verified unsellable stale position.
 Never marks it sold or uses stale quotes; defaults to full RISK_FIRST.
 """
 clock=time.time() if clock is None else clock
 held=st.get('positions',{})
 missing=[m for m in held if m not in quotes or metrics(quotes[m])['price']<=0]
 for mint,pos in held.items():
  if mint not in missing:pos.pop('first_missing_quote_at',None)
 if not missing:
  st['paper_isolation_buys_used']=0
  return False,missing,'OK'
 if not c.get('pause_buys_on_missing_holdings_quotes',True):return False,missing,'OK'
 if not (c.get('execution_mode')=='PAPER' and c.get('paper_stale_isolation_enabled',False)):
  return True,missing,'RISK_FIRST: brak wycen'
 # No stale-price liquidation: PAPER isolation only permits ONE new fully vetted
 # position per scan, after a continuous missing-quote observation period.
 for mint,pos in held.items():
  if mint not in missing:pos.pop('first_missing_quote_at',None)
 if len(missing)>int(c.get('paper_isolation_max_missing',1)) or (len(held)>=5 and len(missing)/len(held)>float(c.get('paper_isolation_max_missing_fraction',0.30))):
  return True,missing,'RISK_FIRST: za duzo niewycenionych pozycji'
 for mint in missing:
  pos=held[mint]
  first=number(pos.get('first_missing_quote_at',0))
  if first<=0 or first>clock:
   first=clock;pos['first_missing_quote_at']=first
  if clock-first<float(c.get('paper_isolation_wait_seconds',120)):
   return True,missing,'RISK_FIRST: oczekiwanie na powrot wyceny'
 if int(st.get('paper_isolation_buys_used',0))>=int(c.get('paper_isolation_max_extra_buys',5)):
  return True,missing,'RISK_FIRST: wykorzystany budzet dodatkowych zakupow izolacji'
 return False,missing,'PAPER ISOLATION: 1 niewyceniona pozycja, limitowany zakup bez fikcyjnej sprzedazy'

def paper_unavailable_release(st,c,mint,pos,events,reason,clock=None):
 """Release a demonstrably untradeable PAPER slot, booking a full write-off.
 This is NOT a market sale; it credits zero cash and records a -100% loss.
 """
 if c.get('execution_mode')!='PAPER' or not c.get('paper_auto_release_enabled',False):
  return False
 clock=time.time() if clock is None else clock
 state=pos.setdefault('paper_unavailable_watch',{'since':clock,'checks':0,'reason':reason})
 if state.get('reason')!=reason:
  state.update(since=clock,checks=0,reason=reason)
 state['checks']=int(state.get('checks',0))+1
 if (state['checks']<max(2,int(c.get('paper_auto_release_min_checks',4))) or
     clock-number(state.get('since',clock))<max(30,number(c.get('paper_auto_release_seconds',120)))):
  return False
 loss=-max(0,number(pos.get('spent')))
 st['closed']=int(st.get('closed',0))+1
 del st['positions'][mint]
 events.append(('SELL_PAPER_WRITE_OFF_UNTRADEABLE',pos.get('symbol','?'),mint,0.,0.,loss,
  'BRAK MOZLIWOSCI SPRZEDAZY: '+reason+'; zwolnienie slotu PAPER, 100% utraty pozostalego kapitalu, BEZ przychodu'))
 return True

def shadow_signal_update(st,c,quotes):
 """Forward-only momentum candidates, not a second wallet. No future outcomes."""
 records=st.setdefault('shadow_signals',{})
 now_ts=time.time()
 for mint,quote in quotes.items():
  m=metrics(quote);price=m['price']
  if price<=0:continue
  rec=records.setdefault(mint,{'samples':[],'last_at':0})
  if now_ts-number(rec.get('last_at'))>=4 and (not rec['samples'] or price!=rec['samples'][-1]):
   rec['samples'].append(price);rec['samples']=rec['samples'][-6:];rec['last_at']=now_ts
  rec['seen_at']=now_ts
 if len(records)>1400:
  for mint in sorted(records,key=lambda x:number(records[x].get('seen_at'))):
   if len(records)<=1100:break
   if mint not in st.get('positions',{}):records.pop(mint,None)
 return records

def shadow_entry_ok(p,c,prices):
 """Use the old SHADOW rising-price idea with non-negotiable liquidity/cost checks."""
 if len(prices)<2 or prices[-1]<=prices[0] or prices[-1]/prices[0]>1.35:return False
 m=metrics(p)
 if m['price']<=0 or m['liq']<float(c.get('shadow_main_min_liquidity_usd',8000)):return False
 if m['vol']<float(c.get('shadow_main_min_volume_5m_usd',1400)):return False
 if m['buys']+m['sells']<int(c.get('shadow_main_min_trades_5m',18)):return False
 if m['sells']<3 or m['buys']<=m['sells']*float(c.get('shadow_main_min_buy_sell_ratio',1.05)):return False
 if m['change']< -2 or m['change']>float(c.get('shadow_main_max_change_5m_pct',35)):return False
 if paper_execution_cost(c,m['liq'],float(c.get('buy_usd',1)),None,'buy',m['price']) is None:return False
 if not entry_risk_check(p,c,prices)[0]:return False
 return True

def broad_main_entry_ok(p,c):
 """Forward-only broad main entry at the current quote; no future result is consulted.
 A minimal execution/liquidity gate remains even in broad PAPER mode.
 """
 m=metrics(p)
 if m['price']<=0 or m['liq']<float(c.get('lab_main_min_liquidity_usd',6500)):return False
 if m['vol']<float(c.get('lab_main_min_volume_5m_usd',1000)):return False
 if m['buys']+m['sells']<int(c.get('lab_main_min_trades_5m',12)):return False
 if m['sells']<int(c.get('lab_main_min_sells_5m',2)):return False
 if paper_execution_cost(c,m['liq'],float(c.get('buy_usd',1)),None,'buy',m['price']) is None:return False
 if paper_execution_cost(c,m['liq'],float(c.get('buy_usd',1)),None,'sell',m['price']) is None:return False
 return True

def quarantine_unpriced_positions(st,c,quotes=None,at=None):
 """Quarantine after 300s without an accepted valuation, including stale/rejected quotes.
 No fictitious proceeds, realized P/L, closed trade, or AI loss label.
 """
 if not c.get('paper_unpriced_quarantine_enabled',False):return []
 t=time.time() if at is None else at
 limit=max(1,number(c.get('paper_unpriced_quarantine_minutes',5)))*60
 events=[]
 for mint,pos in list(st.get('positions',{}).items()):
  since=number(pos.get('last_accepted_quote_at'))
  if since<=0 or since>t:
   since=number(pos.get('missing_quote_since'))
   if since<=0 or since>t:
    pos['missing_quote_since']=t
    continue
  # Quotes can still be current while an extreme crash makes the entire
  # position (including a minimum partial tranche) impossible to execute.
  # Do not occupy the active-position pool indefinitely in that case.
  incoming=(quotes or {}).get(mint)
  if incoming:
   incoming_m=metrics(incoming)
   if incoming_m['price']>0 and incoming_m['liq']>0 and paper_execution_cost(c,incoming_m['liq'],number(pos.get('qty'))*incoming_m['price'],None,'sell',incoming_m['price']) is not None:
    continue
  impossible_since=number(pos.get('first_exit_unavailable_at'))
  if impossible_since>0 and impossible_since<=t and t-impossible_since>=limit:
   reason='BRAK WYKONALNEGO WYJSCIA PAPER >= 5 MIN (cena moze istniec)'
  elif t-since>=limit:
   reason='BRAK POTWIERDZONEJ WYCENY >= 5 MIN'
  else:continue
  # Only an accepted price refreshes the timestamp. Merely having a provider
  # response, cached price, or rejected spike is not evidence of a fresh quote.
  record=dict(pos)
  record['quarantined_at']=t
  record['quarantine_reason']=reason+'; NIE sprzedaz'
  st.setdefault('unpriced_positions',{})[mint]=record
  st.setdefault('unpriced_blocked_mints',{})[mint]=t
  del st['positions'][mint]
  events.append(('PAPER_QUARANTINE_NO_QUOTE',pos.get('symbol','?'),mint,0.,0.,0.,'Brak potwierdzonej wyceny; pozycja nierozliczona, bez zmiany gotowki'))
 return events

def step(st,c,quotes,diagnostics=None,risk_checker=None):
 events=quarantine_unpriced_positions(st,c,quotes);reasons=collections.Counter();prior_positions={k:v.get('learning_entry_features') for k,v in st.get('positions',{}).items()};cost=(c['fee_pct_each_side']+c['slippage_pct_each_side'])/100
 st['_winner_dna_diagnostics']={'observed':0,'trained':0,'top':[]}
 samples=st.setdefault('samples',{})
 shadow_signals=shadow_signal_update(st,c,quotes) if not c.get('risk_only_mode',False) else st.get('shadow_signals',{})
 flow=st.setdefault('flow_samples',{})
 learning_observe(st,c,quotes)
 crash_guard.observe(st,c,quotes,metrics)
 # Bounded, read-only RPC enrichment. If unavailable, original conservative
 # PAPER liquidity model remains in effect; no invented on-chain data.
 curve_states={} # R57: no RPC
 for mint,p in quotes.items():
  m=metrics(p);fh=flow.setdefault(mint,[])
  snapshot=[m['buys'],m['sells'],m['vol']]
  if not fh or snapshot!=fh[-1]:fh.append(snapshot)
  if len(fh)>c.get('flow_sample_window',8):del fh[:-c.get('flow_sample_window',8)]
  h=samples.setdefault(mint,[]);price=metrics(p)['price']
  if h and h[-1]>0 and price>h[-1]*5:
   continue  # odrzuc jednorazowy skok w probkach
  if price>0 and (not h or price!=h[-1]):h.append(price)
  if len(h)>c['sample_window']:del h[:-c['sample_window']]
 for mint,pos in list(st['positions'].items()):
  p=quotes.get(mint)
  # V25: osobna polityka dla dodatnich pozycji, ktorych API juz nie wycenia.
  # Cena historyczna jest tylko symulacja PAPER, a nie aktualna oferta sprzedazy.
  if not p or metrics(p)['price']<=0:
   # Missing observations cannot count as ten minutes of confirmed flat price.
   pos.pop('dead_token_watch',None)
   pos['dead_token_status']='BRAK WYCENY: oczekiwanie na wycene / izolacje PAPER'
   if c.get('paper_unpriced_quarantine_enabled',False):
    t=time.time()
    since=number(pos.get('last_accepted_quote_at'))
    if since<=0 or since>t:
     since=number(pos.get('missing_quote_since'))
     if since<=0 or since>t:since=t;pos['missing_quote_since']=since
    if t-since>=max(2,number(c.get('paper_unpriced_quarantine_minutes',5)))*60:
     # No fabricated sale, no returned cash, no -100% learning label.
     record=dict(pos)
     record['quarantined_at']=t
     record['quarantine_reason']='BRAK WYCENY; niepotwierdzona wartosc, NIE sprzedaz'
     st.setdefault('unpriced_positions',{})[mint]=record
     st.setdefault('unpriced_blocked_mints',{})[mint]=t
     del st['positions'][mint]
     events.append(('PAPER_QUARANTINE_NO_QUOTE',pos.get('symbol','?'),mint,0.,0.,0.,
      'BRAK WYCENY: przeniesiono do nierozliczonych; gotowka i wynik bez zmian; koszt nadal zagrozony'))
     continue

   if not c.get('paper_unpriced_quarantine_enabled',False) and paper_unavailable_release(st,c,mint,pos,events,'brak aktualnej wyceny'):
    continue
   t=time.time()
   since=number(pos.get('last_accepted_quote_at'))
   if since<=0 or since>t:
    since=t  # nie zapisujemy fikcyjnej daty aktualnej wyceny
   last=number(pos.get('last_price'))
   if last>0 and not c.get('paper_unpriced_quarantine_enabled',False) and c.get('profit_stale_quote_exit_enabled',False) and t-since>=number(c.get('profit_stale_quote_minutes',8))*60:
    proceeds=pos['qty']*last*(1-cost)
    net_pct=(proceeds/pos['spent']-1)*100
    if net_pct>=number(c.get('profit_stale_quote_min_net_pct',0.1)):
     st['cash']+=proceeds;st['closed']+=1;del st['positions'][mint]
     events.append(('SELL_PROFIT_STALE_PAPER',pos['symbol'],mint,last,proceeds,proceeds-pos['spent'],'BRAK AKTUALNEJ WYCENY: zamkniecie PAPER po ostatniej zapisanej cenie; wynik szacunkowy'))
   continue
  pos.pop('missing_quote_since',None)
  pos['dead_token_status']='WYCENA DOSTEPNA: sprawdzanie stagnacji'
  m=metrics(p)
  # Absolute entry-relative sanity cap also covers PARTIAL exits. Repeated cached
  # observations from one provider do not validate extraordinary gains.
  reference=number(pos.get('entry',0))
  if reference>0 and m['price']>reference*max(1.01,number(c.get('paper_max_price_jump_multiple',3))):
   if time.time()-number(pos.get('last_quote_warning_at',0))>120:
    events.append(('QUOTE_REJECTED',pos['symbol'],mint,m['price'],0.,0.,'PAPER: cena > limit od ceny zakupu; nie wykonano symulowanej sprzedazy'))
    pos['last_quote_warning_at']=time.time()
   continue
  if m['liq']<=0:
   if not c.get('paper_unpriced_quarantine_enabled',False) and paper_unavailable_release(st,c,mint,pos,events,'zerowa lub brakujaca plynnosc'):
    continue
  else:
   pos.pop('paper_unavailable_watch',None)
  price=m['price']
  exit_cost=paper_execution_cost(c,m['liq'],number(pos.get('qty'))*price,curve_states.get(mint),'sell',price)
  if exit_cost is None:
   # 6.1.7: decide from the conservative, actually sized PAPER tranche.
   # Never sell the entire position using a quote that cannot support it.
   full_value=number(pos.get('qty'))*price
   max_fraction=max(0.,number(c.get('paper_max_trade_liquidity_fraction',0.01)))
   tranche_value=min(full_value,m['liq']*max_fraction*0.90)
   min_tranche=number(c.get('partial_exit_min_usd',0.10))
   tranche_cost=(paper_execution_cost(c,m['liq'],tranche_value,curve_states.get(mint),'sell',price)
                 if tranche_value>=min_tranche else None)
   reason=None
   if tranche_cost is not None and full_value>0 and number(pos.get('spent'))>0:
    ratio=min(1.,tranche_value/full_value)
    qty=number(pos['qty'])*ratio
    basis=number(pos['spent'])*ratio
    proceeds=tranche_value*(1-tranche_cost)
    net_pct=(proceeds/basis-1)*100 if basis>0 else -100
    previous=number(pos.get('last_price'))
    jump=previous>0 and price>previous*5
    pending=pos.get('spike_confirmation')
    tolerance=max(0.01,number(c.get('spike_confirmation_tolerance_pct',10)))/100
    confirmed=not jump or (isinstance(pending,dict) and number(pending.get('price'))>0 and abs(price/number(pending['price'])-1)<=tolerance)
    if jump and not confirmed:pos['spike_confirmation']={'price':price,'at':time.time()}
    elif confirmed and exit_accounting_check(pos,qty,basis):
     pos.pop('spike_confirmation',None)
     peak=max(number(pos.get('peak_net_profit_pct',-100)),net_pct)
     pos['peak_net_profit_pct']=peak
     exit_shadow_observe(st,c,mint,pos,net_pct,m)
     if net_pct<=-number(c.get('stop_loss_pct',8)):
      reason=('PARTIAL_HARD_STOP_LOSS' if net_pct<=-number(c.get('hard_stop_loss_pct',60)) else 'PARTIAL_EMERGENCY_STOP_LOSS' if net_pct<=-number(c.get('emergency_stop_loss_pct',50)) else 'PARTIAL_STOP_LOSS')
     elif net_pct>=number(c.get('extreme_profit_take_net_pct',20)):
      reason='PARTIAL_EXTREME_PROFIT'
     elif peak>=number(c.get('profit_guard_activation_net_pct',0.75)) and peak-net_pct>=number(c.get('profit_guard_drawdown_pp',0.45)) and net_pct>=number(c.get('profit_guard_min_exit_net_pct',0.1)):
      reason='PARTIAL_PROFIT_GUARD'
     elif net_pct>=number(c.get('quick_take_profit_net_pct',2)):
      reason='PARTIAL_QUICK_PROFIT'
     elif net_pct>=number(c.get('profit_idle_min_net_pct',0.35)) and c.get('profit_idle_enabled',True):
      idle=pos.get('partial_profit_idle')
      if not isinstance(idle,dict):idle={'since':time.time(),'anchor':price};pos['partial_profit_idle']=idle
      if abs(price/number(idle.get('anchor',price))-1)*100>=number(c.get('profit_idle_reset_move_pct',0.4)):
       idle.update(since=time.time(),anchor=price)
      if time.time()-number(idle['since'])>=number(c.get('profit_idle_minutes',0.5))*60:
       reason='PARTIAL_PROFIT_IDLE'
     if reason:
      # A single quote snapshot may not be used repeatedly to drain liquidity.
      # New quote data must be observed before another PAPER tranche.
      signature=(round(price,14),round(m['liq'],4),round(m['vol'],2),int(m['buys']),int(m['sells']))
      if signature!=tuple(pos.get('last_partial_quote_signature',())):
       pos['last_partial_quote_signature']=list(signature)
       pos['sold_qty']=number(pos.get('sold_qty',0))+qty
       pos['sold_basis']=number(pos.get('sold_basis',0))+basis
       pos['qty']=max(0.,number(pos['qty'])-qty)
       pos['spent']=max(0.,number(pos['spent'])-basis)
       pos['last_price']=price;pos['last_accepted_quote_at']=time.time()
       st['cash']+=proceeds
       if pos['qty']<=1e-12 or pos['spent']<=1e-9:
        del st['positions'][mint];st['closed']+=1
       events.append(('SELL_'+reason,pos['symbol'],mint,price,proceeds,proceeds-basis,
         'SMART LIQUIDITY EXIT PAPER: koszt i wynik tylko sprzedanej czesci; brak wykonalnej oferty DEX'))
       continue
   pos['paper_exit_unavailable']=True
   if tranche_cost is None:
    pos.setdefault('first_exit_unavailable_at',time.time())
   else:
    pos.pop('first_exit_unavailable_at',None)
   if not pos.get('exit_unavailable_event_logged'):
    events.append(('EXIT_UNAVAILABLE',pos['symbol'],mint,price,0.,0.,
      'PAPER: brak bezpiecznej sprzedazy nawet czesciowej albo brak potwierdzonego sygnalu wyjscia'))
    pos['last_exit_warning_at']=time.time()
    pos['exit_unavailable_event_logged']=True
   continue
  pos.pop('paper_exit_unavailable',None)
  pos.pop('first_exit_unavailable_at',None)
  pos.pop('exit_unavailable_event_logged',None)
  prior=number(pos.get('last_price'))
  # A second response from the same cached feed is NOT independent confirmation.
  # Quarantine implausible upside prices instead of fabricating massive PAPER gains.
  entry_price=number(pos.get('entry',0))
  ceiling=max(prior,entry_price)*max(1.01,number(c.get('paper_max_price_jump_multiple',3)))
  if ceiling>0 and price>ceiling:
   if time.time()-number(pos.get('last_quote_warning_at',0))>120:
    events.append(('QUOTE_REJECTED',pos['symbol'],mint,price,0.,0.,'PAPER: niepotwierdzony skok ceny; brak realizacji po podejrzanej cenie'))
    pos['last_quote_warning_at']=time.time()
   continue
  if prior>0 and price>prior*max(1.01,number(c.get('quote_spike_confirmation_max_multiple',3))):
   # V59: require a second matching observation before accepting extraordinary spikes.
   pending=pos.get('spike_confirmation')
   tolerance=max(0.01,number(c.get('spike_confirmation_tolerance_pct',10)))/100
   if isinstance(pending,dict) and number(pending.get('price'))>0 and abs(price/number(pending['price'])-1)<=tolerance:
    pos.pop('spike_confirmation',None)
   else:
    pos['spike_confirmation']={'price':price,'at':time.time()}
   rejected_at=number(pos.get('last_quote_warning_at',0))
   if time.time()-rejected_at>=300:
    events.append(('QUOTE_REJECTED',pos['symbol'],mint,price,0.,0.,'podejrzany skok ceny >5x: poprzednia={:.12g}, nowa={:.12g}; wycena pozostaje stara'.format(prior,price)))
    pos['last_quote_warning_at']=time.time()
   if 'spike_confirmation' in pos:continue
  else:
   pos.pop('spike_confirmation',None)
  pos['last_accepted_quote_at']=time.time()
  pos.pop('first_missing_quote_at',None)
  pos['last_price']=price;pos['peak']=max(number(pos.get('peak')),price)
  pos['flow_buy_5m']=int(m['buys']);pos['flow_sell_5m']=int(m['sells']);pos['flow_updated_at']=time.time()
  pos['peak_net_profit_pct']=max(number(pos.get('peak_net_profit_pct',-100)),(pos['qty']*price*(1-exit_cost)/pos['spent']-1)*100)
  loss_pct=(pos['qty']*price*(1-exit_cost)/pos['spent']-1)*100
  exit_shadow_observe(st,c,mint,pos,loss_pct,m)
  hard_limit=-number(c.get('hard_stop_loss_pct',60))
  emergency_limit=-number(c.get('emergency_stop_loss_pct',50))
  soft_limit=-number(c.get('stop_loss_pct',40))
  # Early drawdown exit: a previously profitable token reverses sharply.
  # Uses current price and paper-executable liquidity; cannot fill between quotes.
  prior_peak=number(pos.get('peak_net_profit_pct',-100))
  if (c.get('early_reversal_exit_enabled',True) and prior_peak>=number(c.get('early_reversal_peak_pct',0.5))
      and prior_peak-loss_pct>=number(c.get('early_reversal_drawdown_pp',2.5))
      and loss_pct<=-number(c.get('early_reversal_min_loss_pct',0.7))
      and m['change']<=number(c.get('early_reversal_max_5m_change_pct',-0.2))):
   proceeds=pos['qty']*price*(1-exit_cost)
   st['cash']+=proceeds;st['closed']+=1;del st['positions'][mint]
   events.append(('SELL_EARLY_REVERSAL',pos['symbol'],mint,price,proceeds,proceeds-pos['spent'],
     'wczesny odwrot od szczytu; zysk szczytowy {:.2f}%, wynik teraz {:.2f}%; PAPER aktualna wycena'.format(prior_peak,loss_pct)))
   continue
  if loss_pct<=soft_limit:
   proceeds=pos['qty']*price*(1-exit_cost)
   st['cash']+=proceeds;st['closed']+=1;del st['positions'][mint]
   label=('SELL_HARD_STOP_LOSS' if loss_pct<=hard_limit else 'SELL_EMERGENCY_STOP_LOSS' if loss_pct<=emergency_limit else 'SELL_STOP_LOSS')
   events.append((label,pos['symbol'],mint,price,proceeds,proceeds-pos['spent'],'STOP LOSS -{:.2f}% / awaryjny -{:.2f}% / twardy -{:.2f}%: cena PAPER z aktualnej wyceny; luka cenowa moze przekroczyc wszystkie progi'.format(number(c.get('stop_loss_pct',40)),number(c.get('emergency_stop_loss_pct',50)),number(c.get('hard_stop_loss_pct',60)))))
   continue
  proceeds=pos['qty']*price*(1-exit_cost);net_pct=(proceeds/pos['spent']-1)*100
  # V636: wczesny sygnal presji sprzedazy z kroczacych licznikow 5m.
  # Nie jest to orderbook ani predykcja; wymaga aktualnej wykonalnej wyceny PAPER.
  if (c.get('early_sell_pressure_enabled',True) and
      m['sells']>=int(c.get('early_sell_pressure_min_sells',12)) and
      m['buys']>=1 and
      m['sells']/max(1,m['buys'])>=number(c.get('early_sell_pressure_ratio',1.65)) and
      m['change']<=number(c.get('early_sell_pressure_max_price_change_5m_pct',-1)) and
      net_pct<=-number(c.get('early_sell_pressure_min_net_loss_pct',0.5))):
   st['cash']+=proceeds;st['closed']+=1;del st['positions'][mint]
   events.append(('SELL_PRESSURE_EARLY',pos['symbol'],mint,price,proceeds,proceeds-pos['spent'],
      'presja sprzedazy: SELL/BUY 5m {:.2f}, cena5m {:.2f}%; aktualna wycena PAPER'.format(m['sells']/max(1,m['buys']),m['change'])))
   continue
  # V55: verified, executable PAPER profit takes priority over momentum.
  if net_pct>=number(c.get('extreme_profit_take_net_pct',20)):
   st['cash']+=proceeds;st['closed']+=1;del st['positions'][mint]
   events.append(('SELL_EXTREME_PROFIT',pos['symbol'],mint,price,proceeds,proceeds-pos['spent'],'potwierdzony bardzo duzy zysk netto; realizacja PAPER bez oczekiwania na wiekszy wzrost'))
   continue
  smart_target,smart_hold,smart_weak=smart_exit_plan(st,c,m,pos,net_pct) if c.get('smart_exit_enabled',True) else (adaptive_profit_target(st,c),False,False)
  # V54: guard from V99/V107/V114. Count visits only after leaving the profit zone.
  # Net return includes simulated fees/slippage. No stale quotes are used here.
  if c.get('profit_guard_enabled',True):
   guard=pos.setdefault('profit_guard',{})
   if not isinstance(guard,dict):guard={};pos['profit_guard']=guard
   activation=number(c.get('profit_guard_activation_net_pct',0.75))
   zone=number(c.get('profit_guard_rebound_exit_net_pct',0.75))
   reset=number(c.get('profit_guard_rebound_reset_net_pct',0.20))
   peak_net=number(pos.get('peak_net_profit_pct',-100))
   if peak_net>=activation:guard['armed']=True
   # Distinct crossings rather than repeated API snapshots.
   if net_pct<=reset:guard['below_zone']=True
   if net_pct>=zone and guard.get('below_zone',True):
    guard['visits']=int(guard.get('visits',0))+1
    guard['below_zone']=False
    guard['last_zone_price']=price
   if guard.get('armed') and net_pct>=number(c.get('profit_guard_min_exit_net_pct',0.10)):
    retrace=peak_net-net_pct
    repeated=int(guard.get('visits',0))>=int(c.get('profit_guard_rebound_count',2)) and net_pct>=zone
    retreat=retrace>=number(c.get('profit_guard_retrace_net_pct',0.45))
    if (repeated or retreat) and not smart_hold:
     st['cash']+=proceeds;st['closed']+=1;del st['positions'][mint]
     label='SELL_PROFIT_REBOUND' if repeated else 'SELL_PROFIT_GUARD'
     events.append((label,pos['symbol'],mint,price,proceeds,proceeds-pos['spent'],'V54: realizacja dodatniego zysku netto po powrocie do strefy lub cofnieciu od szczytu'))
     continue
  # DEAD TOKEN: 10 minutes of a confirmed, narrow price range; works for
  # profit and loss alike. Only current, executable PAPER quotes reach here.
  if c.get('dead_token_enabled',True):
   t=time.time();idle=pos.get('dead_token_watch')
   if not isinstance(idle,dict):
    idle={'since':t,'low':price,'high':price};pos['dead_token_watch']=idle
   low=min(number(idle.get('low',price)) or price,price)
   high=max(number(idle.get('high',price)) or price,price)
   since=number(idle.get('since',t))
   if since<=0 or since>t:since=t
   if low<=0 or (high/low-1)*100>=number(c.get('dead_token_max_range_pct',0.5)):
    idle.update(since=t,low=price,high=price)
    pos['dead_token_status']='RUCH CENY: reset licznika'
   else:
    idle.update(since=since,low=low,high=high)
    pos['dead_token_status']='STAGNACJA: {:.0f}/{:.0f} s'.format(t-since,number(c.get('dead_token_minutes',10))*60)
    if t-since>=number(c.get('dead_token_minutes',10))*60:
     st['cash']+=proceeds;st['closed']+=1;del st['positions'][mint]
     events.append(('SELL_DEAD_TOKEN',pos['symbol'],mint,price,proceeds,proceeds-pos['spent'],
       'DEAD TOKEN: stagnacja przez ustawiony czas przy dostepnej wycenie PAPER'))
     continue
  # V24: realizacja niewielkiej straty, jesli zaakceptowana cena stoi.
  # Brak nowej wyceny nie jest dowodem stagnacji: ta regula dziala tylko
  # przy otrzymaniu poprawnej wyceny, a nie po odrzuceniu quote.
  if c.get('loss_idle_enabled',True):
   t=time.time();idle=pos.get('loss_idle')
   if not isinstance(idle,dict):
    idle={'since':t,'anchor':price,'low':price,'high':price};pos['loss_idle']=idle
   anchor=number(idle.get('anchor',price)) or price
   since=number(idle.get('since',t))
   if since<=0 or since>t:since=t
   low=min(number(idle.get('low',price)) or price,price)
   high=max(number(idle.get('high',price)) or price,price)
   move=max(0.01,number(c.get('loss_idle_reset_move_pct',0.5)))
   # Liczymy wahania calego okna, a nie tylko od punktu startowego.
   if low<=0 or (high/low-1)*100>=move:
    since=t;anchor=price;low=price;high=price
   idle.update(since=since,anchor=anchor,low=low,high=high)
   min_loss=max(0.01,number(c.get('loss_idle_min_net_loss_pct',0.2)))
   if net_pct<=-min_loss and t-since>=number(c.get('loss_idle_minutes',5))*60:
    st['cash']+=proceeds;st['closed']+=1;del st['positions'][mint]
    events.append(('SELL_LOSS_IDLE',pos['symbol'],mint,price,proceeds,proceeds-pos['spent'],'strata netto i brak istotnej zmiany zaakceptowanej ceny; zwolnienie slotu PAPER'))
    continue
  # Stagnacja: 30 minut ujemnego P&L bez istotnego ruchu ceny.
  # Uzywamy czasu rzeczywistego, nie liczby skanow; brak wyceny nie oznacza bezruchu.
  if c.get('stagnation_enabled',True):
   t=time.time();idle=pos.setdefault('stagnation',{'start':t,'min':price,'max':price})
   if not isinstance(idle,dict):idle={'start':t,'min':price,'max':price};pos['stagnation']=idle
   start=number(idle.get('start',t))
   if start<=0 or start>t:start=t
   low=min(number(idle.get('min',price)) or price,price)
   high=max(number(idle.get('max',price)),price)
   # Ruch wiekszy niz prog resetuje okno obserwacji.
   if low<=0 or (high/low-1)*100>=c.get('stagnation_max_range_pct',2):
    start=t;low=price;high=price
   idle.update(start=start,min=low,max=high)
   if net_pct<=-c.get('stagnation_min_loss_pct',2) and t-start>=c.get('stagnation_minutes',30)*60:
    st['cash']+=proceeds;st['closed']+=1;del st['positions'][mint]
    events.append(('SELL_STAGNATION',pos['symbol'],mint,price,proceeds,proceeds-pos['spent'],'ujemna pozycja; brak ruchu >=30 min; zwolnienie slotu'))
    continue
   # Po odzyskaniu rentownosci nie zaliczamy wczesniejszej stagnacji.
   if net_pct>-c.get('stagnation_min_loss_pct',2):idle.update(start=t,min=price,max=price)
  # V25: dodatnia pozycja bez istotnej zmiany wyceny przez określony czas.
  # Liczymy czas monotoniczny; reset tylko przy istotnym ruchu ceny.
  # W PAPER wycena jest szacunkowa; brak zmiany API nie dowodzi braku transakcji.
  if c.get('profit_idle_enabled',True):
   t=time.time();idle=pos.get('profit_idle')
   if not isinstance(idle,dict):
    idle={'since':t,'anchor':price};pos['profit_idle']=idle
   anchor=number(idle.get('anchor',price)) or price
   since=number(idle.get('since',t))
   if since<=0 or since>t:since=t
   threshold=max(0.01,number(c.get('profit_idle_reset_move_pct',0.5)))
   if abs(price/anchor-1)*100>=threshold:
    anchor=price;since=t
   idle.update(since=since,anchor=anchor)
   if net_pct>=number(c.get('profit_idle_min_net_pct',0.3)) and t-since>=number(c.get('profit_idle_minutes',4))*60:
    st['cash']+=proceeds;st['closed']+=1;del st['positions'][mint]
    events.append(('SELL_PROFIT_IDLE',pos['symbol'],mint,price,proceeds,proceeds-pos['spent'],'zysk netto; stagnacja wyceny przez ustawiony czas (PAPER)'))
    continue
  # Exit weakness: use independent NEW price and flow observations, not repeated API snapshots.
  weak=pos.setdefault('weak_exit',{'prices':[],'flows':[],'last_flow':None,'confirmations':0})
  if not isinstance(weak,dict):weak={'prices':[],'flows':[],'last_flow':None,'confirmations':0};pos['weak_exit']=weak
  prices=weak.setdefault('prices',[]);flows=weak.setdefault('flows',[])
  if not prices or price!=prices[-1]:prices.append(price)
  del prices[:-max(4,int(c.get('weak_exit_price_window',6)))]
  snap=[m['buys'],m['sells'],m['vol']]
  if weak.get('last_flow')!=snap:
   flows.append(snap);weak['last_flow']=snap
  del flows[:-max(4,int(c.get('weak_exit_flow_window',6)))]
  drop=-net_pct
  if drop>=c.get('weak_exit_min_loss_pct',12) and len(prices)>=4 and len(flows)>=3:
   recent=prices[-4:]
   down_steps=sum(b<a for a,b in zip(recent,recent[1:]))
   no_rebound=price<=min(recent[:-1])*1.015 and price<recent[0]*0.985
   seller_pressure=m['sells']>=m['buys']*c.get('weak_exit_seller_ratio',1.05)
   prev_vol=flows[-3][2];vol_fading=prev_vol>0 and m['vol']<=prev_vol*c.get('weak_exit_volume_ratio',0.75)
   price_weak=(down_steps>=2 and no_rebound)
   # Require price weakness AND deterioration of flow. Deep losses need one confirming signal.
   flow_weak=seller_pressure or vol_fading
   if drop>=c.get('weak_exit_deep_loss_pct',35):
    signal=price_weak and flow_weak
   elif drop>=c.get('weak_exit_medium_loss_pct',20):
    signal=price_weak and (seller_pressure or vol_fading)
   else:
    signal=price_weak and seller_pressure and vol_fading
   # Count confirmations only on a NEW price; repeated cached quotes do not confirm.
   last_checked=weak.get('last_checked_price')
   if last_checked!=price:
    weak['confirmations']=weak.get('confirmations',0)+1 if signal else 0
    weak['last_checked_price']=price
   needed=int(c.get('weak_exit_confirmations',2))
   if drop>=c.get('weak_exit_deep_loss_pct',35):needed=1
   if signal and weak['confirmations']>=needed:
    st['cash']+=proceeds;st['closed']+=1;del st['positions'][mint]
    why='brak odbicia; slaby ruch ceny; '+('SELL>BUY; ' if seller_pressure else '')+('wolumen maleje' if vol_fading else 'slabnie presja zakupow')
    events.append(('SELL_WEAK_MOMENTUM',pos['symbol'],mint,price,proceeds,proceeds-pos['spent'],why))
    continue
  # V20: realizuj szybciej zysk bez czekania na odwrócenie rynku.
  if net_pct>=smart_target and (not smart_hold or net_pct>=number(c.get("smart_max_profit_target_pct",7))):
   st['cash']+=proceeds;st['closed']+=1;del st['positions'][mint]
   events.append(('SELL_QUICK_PROFIT',pos['symbol'],mint,price,proceeds,proceeds-pos['spent'],'szybka realizacja zysku netto'))
   continue
  peak_net_pct=(pos['qty']*pos['peak']*(1-exit_cost)/pos['spent']-1)*100
  # Activate trailing only once a meaningful profit has been observed.
  if peak_net_pct>=c.get('trailing_activation_net_pct',3):pos['trailing']=True
  if pos.get('trailing'):
   # A clear shift to sellers may be an earlier reversal signal, but only
   # after a price retreat and with positive net profit.
   seller_reversal=(m['sells']>=c.get('exit_min_5m_sells',20) and m['sells']>m['buys']*c.get('exit_sells_to_buys_ratio',1.25) and price<=pos['peak']*(1-c.get('seller_reversal_min_drop_pct',1.5)/100))
   reversal=price<=pos['peak']*(1-c['trailing_drop_pct']/100) or seller_reversal
   if reversal and net_pct>=c.get('trailing_min_net_profit_pct',1):
    st['cash']+=proceeds;st['closed']+=1;del st['positions'][mint]
    events.append(('SELL_TRAIL',pos['symbol'],mint,price,proceeds,proceeds-pos['spent'],'odwrocenie od szczytu; zysk netto zabezpieczony'))
  elif net_pct>=c['min_net_profit_pct'] and not smart_hold:
   # A small profit without confirmed momentum may be taken as before.
   hot=m['change']>=c['hot_5m_change_pct'] and m['vol']>=c['hot_5m_volume_usd']
   if not hot:
    st['cash']+=proceeds;st['closed']+=1;del st['positions'][mint]
    events.append(('SELL',pos['symbol'],mint,price,proceeds,proceeds-pos['spent'],'zysk netto i brak silnego momentum'))
 # Daily realized loss circuit breaker: PAPER buys pause, exits remain active.
 day=datetime.datetime.now(datetime.timezone.utc).date().isoformat()
 if st.get('paper_loss_day')!=day:
  st['paper_loss_day']=day;st['paper_daily_realized_pnl']=0.
 st['paper_daily_realized_pnl']+=sum(number(e[5]) for e in events if e[0].startswith('SELL'))
 # Prioritize stronger 5-minute buy activity and volume; limit new buys per scan.
 eligible=[]
 for mint,p in quotes.items():
  if mint in st['positions']:
   reasons['juz w portfelu']+=1;continue
  if mint in st.get('last_bought_at',{}) and time.time()-number(st['last_bought_at'][mint])<c.get('rebuy_cooldown_minutes',120)*60:
   reasons['cooldown po poprzednim zakupie']+=1;continue
  if mint in st.get('unpriced_blocked_mints',{}):
   reasons['BRAK WYCENY: ponowny zakup zablokowany']+=1;continue
  # Global age bound: SHADOW_MAIN and BROAD_MAIN cannot bypass 7-day limit.
  ok_age,why_age=age_gate(p,{'max_token_age_enabled':True,'max_token_age_minutes':c.get('early_hot_max_age_minutes',10080)})
  if not ok_age:
   reasons['WIEK TOKENA: '+why_age]+=1;continue
  created=p.get('_v63_earliest_pair_created_at') if '_v63_earliest_pair_created_at' in p else pair_created_ms(p)
  if created is None or (time.time()-created/1000)/60<number(c.get('early_hot_min_age_minutes',1)):
   reasons['WIEK TOKENA: zbyt nowa para lub brak daty']+=1;continue
  crash_score,crash_neighbors,_=crash_guard.assess(st,c,metrics(p))
  if c.get('crash_guard_enabled',True) and crash_score>=number(c.get('crash_guard_block_score',70)):
   reasons['AI CRASH GUARD: blokada ryzyka {}/100 (sasiedzi {})'.format(crash_score,crash_neighbors)]+=1;continue
  ok,reason=evaluate(p,c,samples.get(mint,[]))
  observed=shadow_signals.get(mint,{})
  shadow_mode=bool(c.get('shadow_main_enabled',True) and time.time()-number(observed.get('seen_at'))<=90 and shadow_entry_ok(p,c,observed.get('samples',[])))
  if not ok and shadow_mode:
   ok=True;reason='SHADOW_MAIN: potwierdzony wzrost i bezpieczny koszt PAPER'
  lab_main_mode=bool(c.get('broad_main_enabled',True) and broad_main_entry_ok(p,c))
  if not ok and lab_main_mode:
   ok=True;reason='BROAD_MAIN: wycena i kontrola kosztu PAPER'
  if ok:
   m=metrics(p);fh=flow.get(mint,[])
   # DexScreener returns rolling 5m aggregates, not individual trades.
   # Require observed changes in the aggregate to avoid treating a cached
   # snapshot as proof of live buy/sell activity.
   if not (c.get('paper_no_entry_filters_experiment',False) or c.get('aggressive_stage3_paper_enabled',False)) and not (shadow_mode or lab_main_mode) and c.get('require_live_flow_change',True):
    if len(fh)<2:
     reasons['oczekiwanie na zmiany BUY/SELL']+=1;continue
    if not any(a[0]!=b[0] and a[1]!=b[1] for a,b in zip(fh,fh[1:])):
     reasons['brak nowych zmian BUY/SELL']+=1;continue
   if not (c.get('paper_no_entry_filters_experiment',False) or c.get('aggressive_stage3_paper_enabled',False)) and not (shadow_mode or lab_main_mode) and c.get('require_volume_acceleration',True):
    # Compare consecutive CHANGES in rolling m5 volume, not raw volume alone.
    # Rolling-window volume is a proxy, not a true per-trade tape.
    v=[x[2] for x in fh]
    dv=[b-a for a,b in zip(v,v[1:])]
    if len(dv)<2:
     reasons['oczekiwanie na przyspieszenie wolumenu']+=1;continue
    if dv[-1]<c.get('min_volume_growth_usd_per_update',100) or dv[-1]<=max(0,dv[-2])*c.get('min_volume_acceleration_factor',1.1):
     reasons['brak przyspieszenia wolumenu']+=1;continue
   features=learning_features(m,samples.get(mint,[]))
   ls,neighbors,winrate=learning_score(st,c,features)
   if not (c.get('paper_no_entry_filters_experiment',False) or c.get('aggressive_stage3_paper_enabled',False)) and not lab_main_mode and ls<=-number(c.get('learning_reject_score',0.35)) and neighbors>=int(c.get('learning_reject_min_neighbors',12)):
    reasons['LEARNING: podobny do historycznych strat']+=1;continue
   reasons['SHADOW_MAIN' if shadow_mode else 'BROAD_MAIN' if lab_main_mode else 'spelnia filtry']+=1
   priority=conservative_flow_score(m,samples.get(mint,[]))*(1+max(-0.3,min(0.3,ls)))
   # Sygnaly SHADOW MAIN kupuje TEN SAM glowny portfel PAPER;
   # pierwszenstwo w kolejce, bez omijania limitow gotowki i kontroli wyjscia.
   if shadow_mode:priority+=1000000000
   elif lab_main_mode:priority+=500000000
   dna_score,dna_neighbors=winner_dna_score(st,c,features)
   dna_diag=st.setdefault('_winner_dna_diagnostics',{'observed':0,'trained':0,'top':[]})
   dna_diag['observed']+=1
   if dna_score is not None:
    dna_diag['trained']+=1
    dna_diag['top'].append({'mint':mint,'score':dna_score,'neighbors':dna_neighbors})
    if len(dna_diag['top'])>25:dna_diag['top']=sorted(dna_diag['top'],key=lambda r:r['score'],reverse=True)[:25]
    # Explicit opt-in, bounded ranking influence only. No filter/risk bypass.
    if c.get('winner_dna_ranking_enabled',False):
     priority*=1+max(-0.15,min(0.15,dna_score/30.))
   # AI is optional: do not break the existing buy strategy if the model is unavailable.
   ai_model=ai_refresh(st,c)
   ai_prob=ai_engine.probability(ai_model,features)
   if ai_prob is not None:
    # Ranking only; never bypass existing liquidity/flow filters or risk checks.
    priority*=1+max(-0.25,min(0.25,(ai_prob-.5)*.5))
   eligible.append((priority,m['buys']+m['sells'],mint,p))
  else:reasons[reason]+=1
 st['_winner_dna_diagnostics']=dict(st.get('_winner_dna_diagnostics',{}),examples=sum(r.get('source')=='TRADE' for r in st.get('learning_examples',[])))
 eligible.sort(reverse=True)
 if c.get("risk_only_mode",False):eligible=[]
 if number(st.get('paper_daily_realized_pnl'))<=-number(c.get('paper_daily_loss_limit_usd',5)):
  reasons['BLOKADA: dzienny limit strat PAPER']+=1;eligible=[]
 blocked,held_missing,missing_reason=missing_quote_policy(st,c,quotes)
 if blocked:
  reasons['BLOKADA: '+missing_reason]+=len(held_missing)
  eligible=[]
 elif held_missing:
  reasons['OSTRZEZENIE: '+missing_reason]+=len(held_missing)
  # One new PAPER position at a time; no 40-slot refill while isolated.
  eligible=eligible[:1]
 # Do not use a missing or stale quote as permission to refill.

 # V70: ranked reserve list is rebuilt from fresh, fully validated quotes each scan.
 # Never refill from stale cached prices or bypass entry risk filters.
 reserve=[(round(priority,2),mint) for priority,_,mint,_ in eligible[:50]]
 st['_refill_diagnostics']={'target':int(c['max_open_positions']),
   'open_before':len(st['positions']), 'eligible':len(eligible),
   'reserve':len(reserve), 'top_mints':[m for _,m in reserve[:10]],
   'blocked_by_quote_or_filters':max(0,len(quotes)-len(eligible))}
 successful_buys=0
 for _,_,mint,p in eligible:
  if successful_buys>=int(c.get('max_new_buys_per_scan',1)):break
  if st['cash']<c['buy_usd'] or len(st['positions'])>=c['max_open_positions']:break
  isolated_missing=[h for h in st['positions'] if h not in quotes]
  if isolated_missing and c.get('paper_stale_isolation_enabled',False) and int(st.get('paper_isolation_buys_used',0))>=int(c.get('paper_isolation_max_extra_buys',5)):break
  if c.get('require_swap_risk_gate',False):
   if risk_checker is None:
    reasons['BLOKADA: brak kontroli swap']+=1;continue
   try:
    approved,why=risk_checker(mint,c['buy_usd'])
   except Exception as exc:
    approved,why=False,'blad kontroli swap: '+str(exc)[:100]
   if not approved:
    reasons['BLOKADA SWAP: '+why[:100]]+=1;continue
  m=metrics(p);spent=c['buy_usd']
  entry_cost=paper_execution_cost(c,m['liq'],spent,curve_states.get(mint),'buy',m['price'])
  if entry_cost is None:
   reasons['PAPER: niewykonalne wejscie / koszt plynnosci']+=1;continue
  qty=spent*(1-entry_cost)/m['price']
  sym=str((p.get('baseToken') or {}).get('symbol') or '?')[:30]
  st['cash']-=spent;st.setdefault('seen',[]).append(mint);st.setdefault('last_bought_at',{})[mint]=time.time()
  # Age is observational only in V69, never a buy veto. Based on oldest known DexScreener pool.
  created=p.get('_v63_earliest_pair_created_at') if '_v63_earliest_pair_created_at' in p else pair_created_ms(p)
  entry_pool_age_minutes=None
  if created is not None:
   age_seconds=time.time()-created/1000
   if age_seconds>=0:entry_pool_age_minutes=round(age_seconds/60,2)
  st['positions'][mint]=dict(symbol=sym,entry_preset=str(c.get('active_filter_preset') or 'RECZNY'),qty=qty,spent=spent,initial_qty=qty,initial_spent=spent,sold_qty=0.,sold_basis=0.,entry=m['price'],last_price=m['price'],peak=m['price'],trailing=False,peak_net_profit_pct=-100,last_accepted_quote_at=time.time(),learning_entry_features=learning_features(m,samples.get(mint,[])),entry_pool_age_minutes=entry_pool_age_minutes,flow_buy_5m=int(m['buys']),flow_sell_5m=int(m['sells']),flow_updated_at=time.time())
  successful_buys+=1
  if held_missing and c.get('paper_stale_isolation_enabled',False):
   st['paper_isolation_buys_used']=int(st.get('paper_isolation_buys_used',0))+1
  age_note=('wiek najstarszej znanej puli przy zakupie: '+str(entry_pool_age_minutes)+' min') if entry_pool_age_minutes is not None else 'wiek najstarszej znanej puli przy zakupie: nieznany'
  events.append(('BUY',sym,mint,m['price'],spent,0.,('BROAD_MAIN PAPER; ' if c.get('broad_main_enabled',True) and broad_main_entry_ok(p,c) else 'SHADOW_MAIN PAPER; ' if mint in st.get('shadow_signals',{}) and shadow_entry_ok(p,c,st['shadow_signals'][mint].get('samples',[])) else 'ACTIVE_PROFIT_65 PAPER; ' if c.get('active_profit_engine_65_enabled',False) else ('AI_ACTIVE_FLOW PAPER; ' if c.get('active_quality_ai_experiment',False) else ('STAGE3 AGGRESSIVE PAPER; ' if c.get('aggressive_stage3_paper_enabled',False) else ('NO_FILTERS PAPER; ' if c.get('paper_no_entry_filters_experiment',False) else 'filtry rynku OK; '))))+age_note+'; [PROFIL:'+str(c.get('active_filter_preset') or 'RECZNY')+']; symulacja PAPER, bez weryfikacji wykonania na DEX'))
 # Empty-slot diagnostics: target is a preference, never a forced unsafe fill.
 ref=st.get('_refill_diagnostics',{})
 free=max(0,int(c['max_open_positions'])-len(st['positions']))
 if not free:why='PORTFEL PELNY'
 elif st['cash']<c['buy_usd']:why='BRAK GOTOWKI'
 elif not eligible:why='BRAK KANDYDATOW SPELNIAJACYCH FILTRY'
 elif successful_buys==0:why='KANDYDACI ZABLOKOWANI PRZEZ KONTROLE RYZYKA'
 else:why='BRAK DALSZYCH ZAKWALIFIKOWANYCH KANDYDATOW W TYM SKANIE'
 ref.update(open_after=len(st['positions']),free_slots=free,bought_this_scan=successful_buys,empty_reason=why)
 # Keep sampling state bounded; cooldown prevents rapid repeat buying.
 for mint in list(samples):
  if mint not in quotes and mint not in st['positions'] and len(samples)>c.get('max_cached_samples',1200):del samples[mint]
 for mint in list(flow):
  if mint not in quotes and mint not in st['positions'] and len(flow)>c.get('max_cached_samples',1200):del flow[mint]
 # Only realized exits affect the next scan's adaptive take-profit.
 history=st.setdefault('closed_trade_returns',[])
 for event in events:
  if event[0].startswith('SELL_') or event[0]=='SELL':
   profit=number(event[5]);proceeds=number(event[4]);spent=proceeds-profit
   if spent>0:
    ret=round(100*profit/spent,5);history.append(ret)
    
    if event[0]!='SELL_PARTIAL_PROFIT':learning_record(st,c,prior_positions.get(event[2]),ret,'TRADE',event[2])
 if len(history)>60:del history[:-60]
 if diagnostics is not None:
  diagnostics.clear();diagnostics.update(reasons)
 return events,len(eligible)
def process_commands(st,c):
 """Only bot modifies portfolio/trades. GUI sends atomic command files."""
 COMMANDS.mkdir(exist_ok=True)
 pending=sorted(COMMANDS.glob('*.json'))
 if HALT.exists() and st['positions'] and not any(load(p,{}).get('action')=='stop_all' for p in pending):
  pending.append(None)
 if not pending:return False
 # Dodatkowy kapital PAPER: polecenie realizuje wylacznie proces bota.
 # Zapis identyfikatorow chroni przed ponownym dodaniem po restarcie.
 done=set(st.setdefault('processed_deposits',[]))
 for cmd_path in list(pending):
  if cmd_path is None:continue
  cmd=load(cmd_path,{})
  if cmd.get('action')!='deposit':continue
  uid=cmd_path.stem
  amount=number(cmd.get('amount_usd'))
  if uid not in done and 0.01<=amount<=1000000 and not HALT.exists():
   st['cash']+=amount
   st['deposits_usd']=number(st.get('deposits_usd'))+amount
   st['processed_deposits'].append(uid)
   save(STATE,st)
   write_event(('DEPOSIT','USD','',0.,amount,0.,'Reczne doladowanie kapitalu PAPER'))
   print(now(),'DOLADOWANIE PAPER +${:.2f}'.format(amount),flush=True)
   done.add(uid)
  try:cmd_path.unlink()
  except OSError:pass
  pending.remove(cmd_path)
 if not pending:return False
 # Explicit user-requested price retry: executed by bot, not by browser.
 for cmd_path in list(pending):
  if cmd_path is None:continue
  cmd=load(cmd_path,{})
  if cmd.get('action')!='retry_unpriced':continue
  mint=cmd.get('mint')
  pos=st.setdefault('unpriced_positions',{}).get(mint)
  if pos is not None:
   pos['unpriced_last_recheck_at']=time.time()
   try:
    fresh,errors=batch_quotes({mint})
    q=fresh.get(mint)
    m=metrics(q) if q else None
    old=number(pos.get('last_price')) or number(pos.get('entry'))
    if m and m['price']>0 and m['liq']>0 and (old<=0 or m['price']<=old*max(1.01,number(c.get('paper_max_price_jump_multiple',3)))):
     pos['retry_quote_price']=m['price']
     pos['retry_quote_liquidity']=m['liq']
     pos['retry_quote_at']=time.time()
     pos['retry_quote_result']='POTWIERDZONA WYCENA; mozliwosc sprzedazy zalezy od plynnosci'
     # Restore only when there is an executable exit, otherwise keep in quarantine.
     full_value=number(pos.get('qty'))*m['price']
     feasible=paper_execution_cost(c,m['liq'],full_value,None,'sell',m['price']) is not None
     if feasible and len(st['positions'])<int(c.get('max_open_positions',40)):
      restored=st['unpriced_positions'].pop(mint)
      restored['last_price']=m['price'];restored['last_accepted_quote_at']=time.time()
      restored.pop('first_exit_unavailable_at',None)
      restored.pop('paper_exit_unavailable',None)
      st['positions'][mint]=restored
      st.setdefault('unpriced_blocked_mints',{}).pop(mint,None)
      write_event(('PAPER_UNPRICED_RECOVERED',restored.get('symbol','?'),mint,m['price'],0.,0.,'Wycena i wykonalne wyjscie; przywrocono do otwartych'))
    else:
     pos['retry_quote_result']='BRAK POTWIERDZONEJ WYCENY; pozycja nadal nierozliczona'
    pos['retry_checked_at']=time.time()
   except Exception as exc:
    pos['retry_quote_result']='BLAD POBRANIA: '+str(exc)[:120]
    pos['retry_checked_at']=time.time()
   save(STATE,st)
  try:cmd_path.unlink()
  except OSError:pass
  pending.remove(cmd_path)
 if not pending:return False
 # Explicit estimated PAPER closure based on a historical quote.
 # Never invent cash proceeds or realized P/L; audit separately.
 for cmd_path in list(pending):
  if cmd_path is None:continue
  cmd=load(cmd_path,{})
  if cmd.get('action')!='close_unpriced_estimate':continue
  mint=cmd.get('mint');pos=st.setdefault('unpriced_positions',{}).get(mint)
  if pos is not None and number(pos.get('last_price'))>0:
   pos=st['unpriced_positions'].pop(mint)
   archived=dict(pos);archived['manually_closed_at']=time.time()
   archived['manual_close_reason']='SZACUNEK PAPER WG OSTATNIEJ CENY; BRAK SPRZEDAZY I ZWROTU GOTOWKI'
   archived['estimated_price']=number(pos.get('last_price'))
   archived['estimated_value_usd']=number(pos.get('qty'))*number(pos.get('last_price'))
   archived['estimated_pnl_usd']=archived['estimated_value_usd']-number(pos.get('spent'))
   archived['estimate_quote_at']=number(pos.get('last_accepted_quote_at'))
   st.setdefault('unpriced_archived',{})[mint]=archived
   st.setdefault('unpriced_blocked_mints',{})[mint]=time.time()
   write_event(('PAPER_ARCHIVE_ESTIMATE',pos.get('symbol','?'),mint,archived['estimated_price'],0.,0.,archived['manual_close_reason']))
   save(STATE,st)
  try:cmd_path.unlink()
  except OSError:pass
  pending.remove(cmd_path)
 if not pending:return False
 # Manual close of unresolved PAPER: archival only, never a fake sale.
 for cmd_path in list(pending):
  if cmd_path is None:continue
  cmd=load(cmd_path,{})
  if cmd.get('action')!='close_unpriced':continue
  mint=cmd.get('mint')
  pos=st.setdefault('unpriced_positions',{}).pop(mint,None)
  if pos is not None:
   archived=dict(pos)
   archived['manually_closed_at']=time.time()
   archived['manual_close_reason']='ZAMKNIETO BEZ WYCENY: bez sprzedazy i bez zwrotu gotowki'
   st.setdefault('unpriced_archived',{})[mint]=archived
   st.setdefault('unpriced_blocked_mints',{})[mint]=time.time()
   write_event(('PAPER_CLOSE_UNPRICED',pos.get('symbol','?'),mint,0.,0.,0.,archived['manual_close_reason']))
   save(STATE,st)
  try:cmd_path.unlink()
  except OSError:pass
  pending.remove(cmd_path)
 if not pending:return False
 stop=HALT.exists() or any(p is None or load(p,{}).get('action')=='stop_all' for p in pending)
 if stop:
  HALT.write_text('ZATRZYMANO: nowe zakupy zablokowane. Aby wznowic, uruchom NOWY portfel lub usun plik po weryfikacji pozycji.\n',encoding='utf-8')
  pending=[p for p in pending if p is None or load(p,{}).get('action')=='stop_all']
 targets=set(st['positions']) if stop else ({load(p,{}).get('mint') for p in pending if load(p,{}).get('action')=='sell_one'} | {mint for p in pending if load(p,{}).get('action')=='sell_many' for mint in load(p,{}).get('mints',[])})
 targets={m for m in targets if m in st['positions']}
 # Natychmiastowe rozliczenie PAPER: nie czekamy na API. Cena to ostatnia
 # ZAAKCEPTOWANA wycena zapisanej pozycji, NIE cena rynkowa w chwili klikniecia.
 # W szczegolnosci umozliwia to reczne zamkniecie QUOTE_REJECTED.
 cost=(c['fee_pct_each_side']+c['slippage_pct_each_side'])/100
 for mint in sorted(targets):
  pos=st['positions'].get(mint)
  if not pos:continue
  price=number(pos.get('last_price')) or number(pos.get('entry'))
  if price<=0:
   print(now(),'RECZNA_SPRZEDAZ_NIEMOZLIWA',pos['symbol'],mint,'brak jakiejkolwiek poprawnej zapisanej ceny',flush=True)
   continue
  proceeds=pos['qty']*price*(1-cost)
  st['cash']+=proceeds;st['closed']+=1;del st['positions'][mint]
  action='SELL_STOP_ALL' if stop else 'SELL_MANUAL'
  reason='PAPER: natychmiastowa sprzedaz po OSTATNIEJ ZAPISANEJ cenie; nie jest to aktualna cena rynkowa ani gwarantowana wycena'
  e=(action,pos['symbol'],mint,price,proceeds,proceeds-pos['spent'],reason)
  write_event(e);save(STATE,st)
  print(now(),action,pos['symbol'],mint,'netto',round(e[5],6),'| OSTATNIA ZAPISANA CENA (PAPER)',flush=True)
 for p in pending:
  if p is None:continue
  try:p.unlink()
  except OSError:pass
 if stop:print('STOP ALL: zakupy wylaczone. Niesprzedane pozycje:',len(st['positions']),flush=True)
 return stop

def write_event(e):
 fresh=not TRADES.exists()
 with TRADES.open('a',newline='',encoding='utf-8-sig') as f:
  w=csv.writer(f)
  if fresh:w.writerow(['utc','action','symbol','mint','price_usd','cash_flow_usd','net_profit_usd','reason'])
  w.writerow([now(),*e])
def choose_portfolio(mode='choose'):
 c=load(CFG,{})
 if mode=='choose':
  print('\n=== SOLANA BOT 6.6.31 | BAZA 6.6.6 | STOP -40/-50/-60 | PAPER ONLY ===',flush=True)
  print('1 - NOWY portfel: {:.2f} USD (archiwizacja poprzedniego)'.format(number(c.get('initial_cash_usd',100))))
  print('2 - KONTYNUUJ istniejacy portfel')
  while True:
   try:answer=input('Wybierz 1 lub 2: ').strip()
   except (EOFError,KeyboardInterrupt):raise SystemExit('Anulowano uruchomienie.')
   if answer in ('1','2'):break
   print('Wpisz 1 lub 2.')
  mode='new' if answer=='1' else 'continue'
 if mode=='new':
  # Preserve AI before archiving the financial wallet.
  previous=load(STATE,{})
  if isinstance(previous,dict):_save_ai_from_portfolio(previous)
  existing=[x for x in (STATE,TRADES) if x.exists()]
  if existing:
   stamp=datetime.datetime.now().strftime('%Y%m%d_%H%M%S_%f')
   archive=ROOT/'archiwum'/stamp
   archive.mkdir(parents=True,exist_ok=False)
   for f in existing:shutil.move(str(f),str(archive/f.name))
   print('Poprzednie pliki przeniesiono do:',archive,flush=True)
  st=_merge_ai(default_state(c),load(AI_STATE,{}))
  if HALT.exists():HALT.unlink()
  if COMMANDS.exists():
   for old in COMMANDS.glob('*.json'):old.unlink()
  save(STATE,st)
  print('NOWY PORTFEL | {:.2f} USD | 0 pozycji | 0 zamknietych | AI zachowane: {} przykladow'.format(st['cash'],len(st.get('learning_examples',[]))),flush=True)
 elif mode=='continue':
  if not STATE.exists():
   print('BRAK portfolio.json. Nie utworzono nowego portfela i niczego nie nadpisano.',flush=True)
   print('Skopiuj portfolio.json z poprzedniego folderu do:',ROOT,flush=True)
   print('Lub wybierz 1, aby swiadomie utworzyc NOWY portfel PAPER.',flush=True)
   if sys.stdin.isatty():
    while True:
     try:choice=input('1 = NOWY portfel | 2 = sprawdz ponownie | 0 = zakoncz: ').strip()
     except (EOFError,KeyboardInterrupt):raise SystemExit(2)
     if choice=='0':raise SystemExit(2)
     if choice=='1':return choose_portfolio('new')
     if choice=='2':
      if STATE.exists():return choose_portfolio('continue')
      print('Nadal brak portfolio.json; sprawdz folder.',flush=True)
   raise SystemExit(2)
  st=load(STATE,None)
  if not isinstance(st,dict) or not isinstance(st.get('positions'),dict) or not isinstance(st.get('cash'),(int,float)):
   print('BLAD: portfolio.json ma nieprawidlowy format. Nie zmieniono pliku; przywroc kopie.',flush=True)
   raise SystemExit(2)
  st=_merge_ai(st,load(AI_STATE,{}))
  save(STATE,st)
  print('KONTYNUACJA | gotowka ${:.4f} | otwarte {} | zamkniete {}'.format(st['cash'],len(st['positions']),st.get('closed',0)),flush=True)
 else:raise ValueError('Nieznany tryb: '+str(mode))
 return st

def diagnostic_lines(diagnostics):
 # step() updates a plain dict, so convert to Counter before sorting.
 counts=collections.Counter(diagnostics)
 return ['  - {}: {}'.format(reason,count) for reason,count in counts.most_common()] if counts else ['  - brak wycen do oceny']

def run(once=False,mode="choose"):
 c=load(CFG,{})
 st=choose_portfolio(mode);print('SOLANA BOT 6.6.31 | BAZA 6.6.6 | PAPER ONLY | BEZ PRAWDZIWYCH TRANSAKCJI',flush=True)
 if not once and (ROOT/'monitor_browser.py').exists() and c.get('browser_monitor_enabled',True):
  try:
   monitor_log=(ROOT/'MONITOR_BLEDY.log').open('a',encoding='utf-8')
   try:subprocess.Popen([sys.executable,'-u',str(ROOT/'monitor_browser.py')],cwd=str(ROOT),stdout=monitor_log,stderr=subprocess.STDOUT)
   finally:monitor_log.close()
   print('MONITOR WWW: http://127.0.0.1:8767 (przegladarka otwiera sie automatycznie).',flush=True)
  except Exception as e:print('Nie udalo sie uruchomic monitora WWW:',e,flush=True)
 if not once and (ROOT/'monitor.py').exists() and not c.get('browser_monitor_enabled',True):
  try:
   executable=sys.executable
   if sys.platform=='win32' and executable.lower().endswith('python.exe'):
    gui=executable[:-10]+'pythonw.exe'
    if pathlib.Path(gui).exists():executable=gui
   subprocess.Popen([executable,str(ROOT/'monitor.py')],cwd=str(ROOT),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
   print('MONITOR PAPER uruchomiony w osobnym oknie (odswiezanie co 2 sekundy).',flush=True)
  except Exception as e:print('Nie udalo sie otworzyc monitora:',e,'| uruchom MONITOR.bat',flush=True)
 # Independent holdings-only risk worker; scanning APIs cannot block its scheduling.
 risk_stop=threading.Event()
 risk_thread=None
 if not once:
  risk_thread=threading.Thread(target=fast_risk_worker,args=(st,c,risk_stop),daemon=True,name='FAST_RISK')
  risk_thread.start()
  print(now(),'FAST_RISK: osobny watek wycen pozycji; cel co',c.get('fast_risk_interval_seconds',1.0),'s; nie jest gwarancja swiezosci API',flush=True)
 next_extra=0;extra_pool=set();extra_errors=[];extra_counts={};next_discovery=0;next_gecko=0;next_jupiter=0;next_raydium=0;next_community=0;next_early_gem=0;early_gem_pool=set();early_gem_errors=[];early_gem_counts={};next_old_gem=0;old_gem_pool=set();old_gem_errors=[];old_gem_counts={};community_pool=set();community_errors=[];community_counts={};raydium_pool=set();raydium_errors=[];raydium_counts={};jupiter_pool=set();jupiter_errors=[];jupiter_counts={};pool=set(st['positions']);cursor=0;errors=[];last_report=0;source_counts={};quote_cache={};gecko_pool=set();gecko_counts={};gecko_errors=[];candidate_meta={}
 while True:
  try:
   # Profil i filtry dzialaja od kolejnego skanu, bez restartu.
   updated=load(CFG,{})
   # Whitelisted runtime updates; preserve existing risk checks and PAPER execution gates.
   for key in ['stop_loss_pct', 'emergency_stop_loss_pct', 'hard_stop_loss_pct', 'early_hot_max_age_minutes', 'early_hot_min_liquidity_usd', 'early_hot_min_volume_5m_usd', 'early_hot_min_transactions_5m', 'early_hot_min_buy_share', 'min_5m_volume_usd', 'min_5m_transactions', 'min_5m_buys', 'max_new_buys_per_scan', 'dead_token_minutes', 'dead_token_max_range_pct']:
    if key in updated and isinstance(updated[key],(int,float)) and not isinstance(updated[key],bool):c[key]=updated[key]
   if updated.get('active_filter_preset') in ('RECZNY','SMIECI','LAWINA','LUZ','SZEROKO','RUCH','BALANS','BAZA','JAKOSC','MOCNE','SELEKCJA+'):
    c['active_filter_preset']=updated['active_filter_preset']
   for key in ('quotes_per_scan','max_discovery_pool'):
    v=updated.get(key)
    if isinstance(v,int) and not isinstance(v,bool) and v>=1:c[key]=v
   amount=number(updated.get('buy_usd',c['buy_usd']))
   if 0.01<=amount<=100000:c['buy_usd']=amount
   # V33: limit otwartych pozycji aktualizowany bez restartu.
   raw_limit=updated.get('max_open_positions',c.get('max_open_positions',30))
   if isinstance(raw_limit,int) and not isinstance(raw_limit,bool) and raw_limit>=1:
    c['max_open_positions']=raw_limit
   with PORTFOLIO_LOCK:process_commands(st,c)
   # Retry unresolved positions without assuming missing quotes mean a rug pull.
   if st.get('unpriced_positions'):
    with PORTFOLIO_LOCK:
     recovery_events=recover_unpriced_positions(st,c)
     for e in recovery_events:write_event(e)
     if recovery_events:save(STATE,st)
   if HALT.exists():
    save(STATE,st)
    print(now(),'TRYB STOP: zakupy wstrzymane; otwarte',len(st['positions']),'| mozesz zamknac program',flush=True)
    if once:break
    time.sleep(2)
    continue
   if time.monotonic()>=next_discovery:
    dex,dex_errors,dex_counts=discover_dex(c)
    if time.monotonic()>=next_gecko and c.get('enable_geckoterminal',True):
     new_gecko,gecko_errors,gecko_counts=discover_gecko(c)
     if new_gecko:gecko_pool=set(new_gecko)
     next_gecko=time.monotonic()+max(60,int(c.get('gecko_discovery_seconds',90)))
    if time.monotonic()>=next_jupiter:
     fresh_jupiter,jupiter_errors,jupiter_counts=discover_jupiter(c)
     if fresh_jupiter:jupiter_pool=set(fresh_jupiter)
     next_jupiter=time.monotonic()+max(60,int(c.get('jupiter_discovery_seconds',120)))
    if time.monotonic()>=next_raydium and c.get('enable_raydium_discovery',True):
     fresh_raydium,raydium_errors,raydium_counts=discover_raydium(c)
     if fresh_raydium:raydium_pool=set(fresh_raydium)
     next_raydium=time.monotonic()+max(120,int(c.get('raydium_discovery_seconds',180)))
    if time.monotonic()>=next_community and c.get('enable_community_discovery',True):
     fresh_community,community_errors,community_counts=discover_community(c)
     community_pool=set(fresh_community)
     next_community=time.monotonic()+max(120,int(c.get('community_discovery_seconds',180)))
    if time.monotonic()>=next_early_gem and c.get('enable_early_gem_scanner',False):
     fresh_early,early_gem_errors,early_gem_counts=discover_early_gems(c)
     if fresh_early:early_gem_pool=set(fresh_early)
     next_early_gem=time.monotonic()+max(120,int(c.get('early_gem_discovery_seconds',180)))
    if time.monotonic()>=next_old_gem and c.get('enable_old_gem_scanner',False):
     fresh_old,old_gem_errors,old_gem_counts=discover_old_gems(c)
     if fresh_old:old_gem_pool=set(fresh_old)
     next_old_gem=time.monotonic()+max(180,int(c.get('old_gem_discovery_seconds',300)))
    if time.monotonic()>=next_extra:
     fresh_extra,extra_errors,extra_counts=discover_extra_feeds(c)
     if fresh_extra:extra_pool=set(fresh_extra)
     next_extra=time.monotonic()+max(45,int(c.get('extra_discovery_seconds',75)))
    manual,manual_errors,manual_counts=discover_manual()
    stream,stream_errors,stream_counts=discover_stream_cache(c)
    probe=str(c.get('diagnostic_probe_mint','')).strip()
    if mint_ok(probe):manual.add(probe)
    new=dex|extra_pool|gecko_pool|early_gem_pool|old_gem_pool|jupiter_pool|raydium_pool|community_pool|manual|stream
    errors=dex_errors+extra_errors+gecko_errors+early_gem_errors+old_gem_errors+jupiter_errors+raydium_errors+community_errors+manual_errors+stream_errors
    source_counts={**dex_counts,**extra_counts,**gecko_counts,**early_gem_counts,**old_gem_counts,**jupiter_counts,**raydium_counts,**community_counts,**manual_counts,**stream_counts}
    pool=refresh_pool(pool,st['positions'],new,candidate_meta,time.monotonic(),c)
    next_discovery=time.monotonic()+c['discovery_seconds']
   pool.update(st['positions'])
   # Use current SHADOW observations only, never future outcomes / closed-trade hindsight.
   radar=[]
   if c.get('shadow_radar_enabled',False):
    shadow_snapshot=load(ROOT/'shadow_rejected_state.json',{})
    now_wall=time.time()
    for mint,rec in shadow_snapshot.get('observations',{}).items():
     if mint not in pool or mint in st['positions']:continue
     samples=rec.get('samples',[])
     if len(samples)<2 or now_wall-number(samples[-1][0])>float(c.get('shadow_radar_max_quote_age_seconds',90)):continue
     first=number(samples[0][1]);last=number(samples[-1][1])
     if first<=0 or last<=first:continue
     radar.append((last/first-1,mint))
    radar=[mint for _,mint in sorted(radar,reverse=True)]
   watch,cursor=smart_watch(pool,st['positions'],c,cursor,quote_cache,candidate_meta,time.monotonic(),st.get('seen',[]),radar)
   if c.get('shadow_radar_enabled',False):
    print('SHADOW RADAR | rosnace obserwowane {} | ponownie wyceniane {} | decyzja zakupu: tylko filtry glowne'.format(len(radar),len(set(radar)&watch)),flush=True)
   if c.get('early_hot_only_enabled',False):
    known_old=sum(1 for m in pool if m not in st['positions'] and m in quote_cache and (lambda ts: ts is not None and time.time()-ts/1000>float(c.get('early_hot_max_age_minutes',90))*60)(quote_cache[m].get('_v63_earliest_pair_created_at') if '_v63_earliest_pair_created_at' in quote_cache[m] else pair_created_ms(quote_cache[m])))
    print('EARLY_HOT DISCOVERY | pula {} | znane stare pominiete {} | wybrane do wyceny {} | nieznany wiek: weryfikacja w API'.format(len(pool),known_old,len(watch)),flush=True)
   quotes,quote_errors=batch_quotes(watch)
   recover_missing_held_quotes(st['positions'],quotes,quote_errors)
   report_missing_held(st,quotes,'SKAN')
   tick=time.monotonic()
   for mint in watch:
    info=candidate_meta.setdefault(mint,{'first_seen':tick,'last_seen':tick,'misses':0})
    info['last_checked']=tick
    if mint in quotes:
     info['last_quote']=tick;info['misses']=0
    else:info['misses']=info.get('misses',0)+1
   quote_cache.update(quotes)
   quote_cache={m:v for m,v in quote_cache.items() if m in pool or m in st['positions']}
   if len(quote_cache)>c.get('max_discovery_pool',900):
    quote_cache={k:v for k,v in quote_cache.items() if k in pool or k in st['positions']}
   # Obsluz klikniecia wykonane podczas dlugiego pobierania danych przed zakupami.
   with PORTFOLIO_LOCK:process_commands(st,c)
   if HALT.exists():continue
   from risk_gate import check_roundtrip
   checker=(lambda mint,usd:check_roundtrip(mint,usd,c)) if c.get('require_swap_risk_gate',False) else None
   # Risk-first: do not increase exposure when held positions cannot be quoted.
   held=set(st['positions'])
   stale_holdings=held-set(quotes)
   if stale_holdings and c.get('pause_buys_on_missing_holdings_quotes',True):
    blocked,_,reason=missing_quote_policy(st,c,quotes)
    print(now(),reason,'| brak wyceny',len(stale_holdings),'/',len(held),'| zakup:', 'WSTRZYMANY' if blocked else 'WARUNKOWO DOZWOLONY PAPER',flush=True)
    if blocked:
     print(now(),'DIAGNOSTYKA: wyceny kandydatow sa nadal zbierane, ale nowe zakupy pozostaja zablokowane do wyjasnienia braku wyceny pozycji',flush=True)
   # V657: no independent shadow portfolio. Signals feed main entry logic in step().
   # No independent comparison wallet: every quoted candidate is assessed for main PAPER entry.
   with PORTFOLIO_LOCK:
    # Never use old held quotes for entry; the fast worker handles exits.
    diagnostics={};events,n=step(st,c,quotes,diagnostics,risk_checker=checker)
    for e in events:write_event(e);print(now(),e[0],e[1],e[2],'netto',round(e[5],6),flush=True)
    save(STATE,st)
   quality=valuation_quality(st,c)
   equity=quality['verified_equity']
   stats=st.setdefault('scanner_stats',{'found':0,'scanned':0,'rejected':0})
   seen_found=set(st.get('scanner_found_mints',[]));seen_scanned=set(st.get('scanner_scanned_mints',[]))
   seen_found.update(pool);seen_scanned.update(watch)
   st['scanner_found_mints']=sorted(seen_found);st['scanner_scanned_mints']=sorted(seen_scanned)
   stats['found']=len(seen_found);stats['scanned']=len(seen_scanned)
   stats['rejected']+=sum(diagnostics.values())
   print(now(),f'Kandydaci w puli {len(pool)} | skanowane {len(watch)} | wyceny {len(quotes)} | kwalifikowane {n} | gotowka ${st["cash"]:.4f} | equity BEZ STARYCH WYCEN ~${equity:.4f} (niepelne) | otwarte {len(st["positions"])} | zamkniete {st["closed"]}',flush=True)
   refill=st.get('_refill_diagnostics',{})
   print('AUTO_REFILL | otwarte {}/{} | wolne {} | kupione w skanie {} | kwalifikowane {} | kolejka {} | powod: {}'.format(len(st['positions']),c['max_open_positions'],max(0,c['max_open_positions']-len(st['positions'])),refill.get('bought_this_scan',0),refill.get('eligible',0),refill.get('reserve',0),refill.get('empty_reason','BRAK DANYCH')),flush=True)
   print('WYCENY | swieze: {} | stare: {} | bez daty: {} | wartosc starych ~${:.4f} | equity NIEPELNE: stare wyceny WYKLUCZONE'.format(quality['fresh'],quality['stale'],quality['unknown'],quality['stale_value']),flush=True)
   if time.monotonic()-last_report>=c.get('diagnostics_every_seconds',60) or once:
    last_report=time.monotonic()
    audit=history_audit(st)
    if audit['closed_difference'] or audit['unmatched_transactions'] or abs(audit['cash_difference'])>0.01:
     print('AUDYT CSV | zamkniete vs CSV: {:+d} | brakujace pary BUY/SELL: {:+d} | roznica gotowki: {:+.4f} USD | NIE NADPISUJE DANYCH'.format(int(round(audit['closed_difference'])),int(round(audit['unmatched_transactions'])),audit['cash_difference']),flush=True)
    print('ROTACJA | nowe/aktywne/rotacyjne | bez wyceny >=3: {} | pula: {}'.format(sum(v.get('misses',0)>=3 for k,v in candidate_meta.items() if k not in st['positions']),len(pool)),flush=True)
    print('UNIKALNE | kupione kontrakty: {} | ponowne zakupy: {} | wolne miejsca: {} | cooldown: {} min'.format(len(set(st.get('seen',[]))),max(0,len(st.get('seen',[]))-len(set(st.get('seen',[])))),max(0,c['max_open_positions']-len(st['positions'])),c.get('rebuy_cooldown_minutes',120)),flush=True)
    print('ZRODLA | '+', '.join(k+'='+str(v) for k,v in source_counts.items()),flush=True)
    print('DIAGNOSTYKA | sprawdzono {} wycen | powod odrzucenia (pierwszy napotkany):'.format(len(quotes)),flush=True)
    for line in diagnostic_lines(diagnostics):print(line,flush=True)
    print('WSZYSTKIE FILTRY RYNKOWE | token moze byc liczony wielokrotnie:',flush=True)
    for line in diagnostic_lines(all_filter_counts(quotes,c)):print(line,flush=True)
    probe=str(c.get('diagnostic_probe_mint','')).strip()
    if mint_ok(probe):
     stage=('POZA PULA' if probe not in pool else 'W PULI / BEZ SKANU' if probe not in watch else 'SKANOWANY / BEZ WYCENY' if probe not in quotes else 'WYCENIONY')
     if probe in quotes:
      passed,reason=early_hot_gate(quotes[probe],c)
      stage+=' | HOT='+('TAK' if passed else reason)
     print('PROBE TOKEN '+probe+' | '+stage,flush=True)
    print('TOP 10 AKTYWNOSCI | ranking wycen z tego cyklu:',flush=True)
    for line in top_activity_lines(quotes):print(line,flush=True)
    print('UWAGA: liczniki m5 sa kroczacymi agregatami DexScreener, nie orderbookiem.',flush=True)
   if errors or quote_errors:print('Problemy API:',('; '.join(errors+quote_errors))[:250],flush=True)
  except (KeyboardInterrupt,SystemExit):raise
  except Exception as e:
   details=traceback.format_exc()
   print(now(),'BLAD SKANU:',details,flush=True)
   with (ROOT/'BLAD_BOTA.log').open('a',encoding='utf-8') as f:f.write(now()+'\n'+details+'\n')
  if once:break
  # Reaguj na polecenia miedzy skanami, zamiast czekac 10 sekund.
  end_wait=time.monotonic()+max(5,c['scan_seconds'])
  next_risk_check=time.monotonic()
  while time.monotonic()<end_wait:
   # Risk worker runs independently even during slow discovery.
   if COMMANDS.exists() and any(COMMANDS.glob('*.json')):
    c['buy_usd']=min(100000.0,max(0.01,number(c['buy_usd'])))
    c['max_open_positions']=max(1,int(c['max_open_positions']))
    # Nie nadpisuj limitu zakupow po poleceniach monitora.
    c['profit_stale_quote_exit_enabled']=False
    with PORTFOLIO_LOCK:process_commands(st,c)
    if HALT.exists():break
   time.sleep(max(0.1,min(0.5,number(c.get('manual_sell_poll_seconds',0.25)))))
def recover_unpriced_positions(st,c):
 """Periodic check of unresolved positions. Restore only on confirmed liquid quote."""
 if not st.get('unpriced_positions'):return []
 now_ts=time.time()
 retry=max(15,number(c.get('paper_unpriced_recheck_seconds',60)))
 due=[mint for mint,pos in st['unpriced_positions'].items() if now_ts-number(pos.get('unpriced_last_recheck_at'))>=retry]
 if not due:return []
 due=due[:40]
 for mint in due:st['unpriced_positions'][mint]['unpriced_last_recheck_at']=now_ts
 quotes,errors=batch_quotes(set(due))
 events=[]
 for mint,p in quotes.items():
  if mint not in st['unpriced_positions']:continue
  m=metrics(p)
  if m['price']<=0 or m['liq']<=0:continue
  pos=st['unpriced_positions'][mint]
  if paper_execution_cost(c,m['liq'],number(pos.get('qty'))*m['price'],None,'sell',m['price']) is None:
   pos['retry_quote_result']='WYCENA JEST, ALE BRAK WYKONALNEGO WYJSCIA PAPER'
   pos['retry_checked_at']=now_ts
   continue
  old=number(pos.get('last_price')) or number(pos.get('entry'))
  if old>0 and m['price']>old*max(1.01,number(c.get('paper_max_price_jump_multiple',3))):continue
  # Avoid reopening more positions than configured; otherwise keep unresolved.
  if len(st['positions'])>=int(c.get('max_open_positions',40)):continue
  pos=st['unpriced_positions'].pop(mint)
  pos['last_price']=m['price'];pos['last_accepted_quote_at']=now_ts
  pos.pop('missing_quote_since',None)
  pos['dead_token_status']='PRZYWROCONO POTWIERDZONA WYCENE'
  st['positions'][mint]=pos
  st.setdefault('unpriced_blocked_mints',{}).pop(mint,None)
  events.append(('PAPER_UNPRICED_RECOVERED',pos.get('symbol','?'),mint,m['price'],0.,0.,'Przywrocono do otwartych po potwierdzonej wycenie; bez przeplywu gotowki'))
 return events

def risk_priority_check(st,c):
 """Held-only quote fetch; never uses a stale quote to simulate a fill."""
 with PORTFOLIO_LOCK:
  held=set(st.get('positions',{}))
  qevents=quarantine_unpriced_positions(st,c)
  for e in qevents:write_event(e)
  if qevents:save(STATE,st)
 if not held:return 0,0,qevents
 quotes,errors,polled=scheduled_held_quotes(held,c)
 if not polled:return -1,len(held),[]
 with PORTFOLIO_LOCK:
  # Do not apply a quote to a position opened after the quote was fetched.
  quotes={m:q for m,q in quotes.items() if m in held and m in st['positions']}
  risk_c=dict(c,curve_rpc_max_per_scan=0,risk_only_mode=True)  # avoid RPC latency on fast exit path
  events,_=step(st,risk_c,quotes)
  # V55: a >5x jump is intentionally rejected once to avoid fake spikes.
  # Recheck immediately, instead of waiting for another scan; only a
  # matching SECOND quote can authorize a PAPER sale.
  pending={m for m in held if m in st['positions'] and isinstance(st['positions'][m].get('spike_confirmation'),dict)}
  for event in events:
   write_event(event)
   print(now(),'FAST_RISK',event[0],event[1],event[2],'netto',round(event[5],6),flush=True)
  if events:save(STATE,st)
 if pending:
  verify,verify_errors=batch_quotes(pending)
  with PORTFOLIO_LOCK:
   verify={m:q for m,q in verify.items() if m in pending and m in st['positions']}
   confirmed,_=step(st,risk_c,verify) if verify else ([],None)
   for event in confirmed:
    write_event(event)
    print(now(),'FAST_RISK CONFIRM',event[0],event[1],event[2],'netto',round(event[5],6),flush=True)
   if confirmed:save(STATE,st)
   events.extend(confirmed)
  errors.extend(verify_errors)
 if errors:print(now(),'FAST_RISK API:',('; '.join(errors))[:180],flush=True)
 if len(quotes)<len(held):report_missing_held(st,quotes,'FAST_RISK')
 return len(quotes),len(held),events

def fast_risk_worker(st,c,stop):
 """Parallel network polling, serialized PAPER state mutations."""
 interval=max(.5,float(c.get('fast_risk_interval_seconds',1.0)))
 while not stop.is_set():
  began=time.monotonic()
  with PORTFOLIO_LOCK:count=len(st.get('positions',{}))
  if count and not HALT.exists():
   try:
    checked,total,_=risk_priority_check(st,c)
    if checked>=0:RISK_STATUS.update(last_attempt=time.time(),last_success=time.time() if checked else RISK_STATUS['last_success'],missing=total-checked,latency=round(time.monotonic()-began,3))
    if checked>=0 and checked<total:print(now(),'FAST_RISK: brak wyceny',total-checked,'/',total,'| opoznienie API',RISK_STATUS['latency'],'s',flush=True)
   except Exception as exc:
    RISK_STATUS['errors']+=1
    print(now(),'FAST_RISK BLAD:',repr(exc),flush=True)
    with (ROOT/'BLAD_BOTA.log').open('a',encoding='utf-8') as f:f.write(now()+' FAST_RISK\n'+traceback.format_exc()+'\n')
  stop.wait(max(0.0,interval-(time.monotonic()-began)))

def test():
 # V25: brak aktualnej wyceny przez 8 min: tylko dodatnia pozycja PAPER.
 c25=load(CFG,{})
 c25=dict(c25,profit_stale_quote_exit_enabled=True,paper_unpriced_quarantine_enabled=False)
 stale_mint='V25STALE';t=time.time()
 pos25={'symbol':'STALE','entry':1.,'last_price':1.04,'peak':1.04,'qty':1.,'spent':1.,'trailing':False,'last_accepted_quote_at':t-540}
 st25={'cash':99.,'closed':0,'positions':{stale_mint:pos25},'seen':[stale_mint]}
 ev25,_=step(st25,c25,{})
 assert any(e[0]=='SELL_PROFIT_STALE_PAPER' for e in ev25) and not st25['positions'],ev25
 neg25={'cash':99.,'closed':0,'positions':{'NEG':dict(pos25,last_price=0.98)},'seen':['NEG']}
 evneg,_=step(neg25,c25,{})
 assert 'NEG' in neg25['positions'] and not any(e[0]=='SELL_PROFIT_STALE_PAPER' for e in evneg)
 c=load(CFG,{})
 c['initial_cash_usd']=100  # legacy test fixture only
 # V23: zysk dodatni i stabilna wycena zamykaja pozycje po okresie bezruchu.
 loss_c=dict(c,loss_idle_enabled=True,loss_idle_minutes=5,loss_idle_min_net_loss_pct=0.2,loss_idle_reset_move_pct=0.5,stagnation_enabled=False,profit_idle_enabled=False,quick_take_profit_net_pct=999,trailing_activation_net_pct=999,weak_exit_min_loss_pct=999,min_net_profit_pct=999)
 loss_mint='V24LOSS';loss_price=0.99
 loss_st={'cash':99.,'closed':0,'positions':{loss_mint:{'symbol':'LOSS','entry':1.,'last_price':loss_price,'peak':1.,'qty':1.,'spent':1.,'trailing':False,'loss_idle':{'since':time.time()-360,'anchor':loss_price,'low':loss_price,'high':loss_price}}},'seen':[loss_mint]}
 loss_quote={'baseToken':{'address':loss_mint,'symbol':'LOSS'},'priceUsd':str(loss_price),'marketCap':100000,'liquidity':{'usd':30000},'volume':{'m5':10000},'priceChange':{'m5':0},'txns':{'m5':{'buys':100,'sells':60}}}
 loss_events,_=step(loss_st,loss_c,{loss_mint:loss_quote})
 assert any(e[0]=='SELL_LOSS_IDLE' for e in loss_events),loss_events
 assert loss_mint not in loss_st['positions']
 # Brak notowania nie moze uruchomic sprzedazy stagnacyjnej.
 loss_st2={'cash':99.,'closed':0,'positions':{loss_mint:{'symbol':'LOSS','entry':1.,'last_price':loss_price,'peak':1.,'qty':1.,'spent':1.,'trailing':False,'loss_idle':{'since':time.time()-360,'anchor':loss_price,'low':loss_price,'high':loss_price}}},'seen':[loss_mint]}
 noquote_events,_=step(loss_st2,loss_c,{})
 assert loss_mint in loss_st2['positions'] and not any(e[0]=='SELL_LOSS_IDLE' for e in noquote_events)
 idle_c=dict(c,profit_idle_enabled=True,profit_idle_minutes=4,profit_idle_min_net_pct=0.3,profit_idle_reset_move_pct=0.5,quick_take_profit_net_pct=999,min_net_profit_pct=999,trailing_activation_net_pct=999)
 idle_mint='V23IDLE';idle_st={'cash':99.,'closed':0,'positions':{idle_mint:{'symbol':'IDLE','entry':1.,'last_price':1.02,'peak':1.02,'qty':1.,'spent':1.,'trailing':False,'profit_idle':{'since':time.time()-301,'anchor':1.02}}},'seen':[idle_mint]}
 idle_q={'chainId':'solana','baseToken':{'symbol':'IDLE','address':idle_mint},'priceUsd':'1.02','marketCap':16000,'liquidity':{'usd':5000},'volume':{'m5':6000},'priceChange':{'m5':0},'txns':{'m5':{'buys':45,'sells':22}}}
 idle_ev,_=step(idle_st,idle_c,{idle_mint:idle_q})
 assert idle_ev and idle_ev[0][0]=='SELL_PROFIT_IDLE' and not idle_st['positions'],idle_ev
 print('TEST OK | zysk dodatni i bezruch wyceny zamyka pozycje')
 # Legacy tests verify the old strategy; new profit exit is tested separately.
 c.update(quick_take_profit_net_pct=999,trailing_activation_net_pct=3,trailing_drop_pct=4,trailing_min_net_profit_pct=1)
 quick_cfg=dict(c,quick_take_profit_net_pct=5)
 quick_st=default_state(quick_cfg)
 quick_mint='So11111111111111111111111111111111111111112'
 quick_st['positions'][quick_mint]=dict(symbol='TEST',qty=1,spent=1,entry=1,last_price=1,peak=1,trailing=False)
 quick_quote={'chainId':'solana','baseToken':{'symbol':'TEST','address':quick_mint},'priceUsd':'1.07','marketCap':16000,'liquidity':{'usd':5000},'volume':{'m5':6000},'priceChange':{'m5':4},'txns':{'m5':{'buys':45,'sells':22}}}
 quick_events,_=step(quick_st,quick_cfg,{quick_mint:quick_quote})
 assert any(e[0]=='SELL_QUICK_PROFIT' for e in quick_events) and not quick_st['positions']
 print('TEST OK | quick take-profit +5% net')
 mint='So11111111111111111111111111111111111111112'
 def p(price,change=4,buys=45,sells=22,vol=6000):return {'chainId':'solana','baseToken':{'symbol':'TEST','address':mint},'priceUsd':str(price),'marketCap':16000,'liquidity':{'usd':5000},'volume':{'m5':vol},'priceChange':{'m5':change},'txns':{'m5':{'buys':buys,'sells':sells}}}
 def buy(st):
  for i,price in enumerate([1,1,1.003,1.003,1.008,1.008]):step(st,c,{mint:p(price,buys=45+i,sells=22+i//2,vol=6000+80*i*i)})
  assert len(st['positions'])==1,st
 st=default_state(c)
 for i in range(7):step(st,c,{mint:p(1,buys=45+i,sells=22+i)})
 assert not st['positions'],'flat market must not be bought'
 print('TEST OK | no buy without rising price')
 for overrides in ({'vol':100},{'buys':4,'sells':3},{'buys':25,'sells':25},{'change':0.0},{'buys':100,'sells':1}):
  st=default_state(c)
  for i,price in enumerate([1,1,1.003,1.003,1.008,1.008]):
   q=p(price,buys=45+i,sells=22+i//2,vol=6000+80*i*i)
   if 'vol' in overrides:q['volume']['m5']=overrides['vol']
   if 'buys' in overrides:q['txns']['m5']['buys']=overrides['buys']
   if 'sells' in overrides:q['txns']['m5']['sells']=overrides['sells']
   if 'change' in overrides:q['priceChange']['m5']=overrides['change']
   step(st,c,{mint:q})
  assert not st['positions'],('must reject weak activity',overrides)
 print('TEST OK | volume, buy count, buy dominance and 5m rise')
 st=default_state(c);buy(st)
 events,_=step(st,c,{mint:p(1.20,change=12)})
 assert not events and st['positions'][mint]['trailing'],'hold strong momentum'
 events,_=step(st,c,{mint:p(1.18,change=7)})
 assert not events,'no premature exit'
 events,_=step(st,c,{mint:p(1.14,change=2)})
 assert events[0][0]=='SELL_TRAIL' and st['cash']>number(c['initial_cash_usd']),events
 print('TEST OK | trailing reversal sale')
 st=default_state(c);buy(st)
 events,_=step(st,c,{mint:p(.79,change=-21)})
 assert events[0][0]=='SELL_HARD_STOP_LOSS' and not st['positions'],events
 print('TEST OK | stop loss -20%')
 # Simulate a sustained decline with fresh price and flow updates.
 st=default_state(c);buy(st)
 weak_events=[]
 for i,price in enumerate([.96,.90,.86,.83,.81,.79]):
  e,_=step(st,c,{mint:p(price,change=-12,buys=35-i*2,sells=39+i*3,vol=5000-i*750)})
  weak_events+=e
  if not st['positions']:break
 assert any(e[0]=='SELL_WEAK_MOMENTUM' for e in weak_events),weak_events
 assert not st['positions'] and st['cash']>99.0,st
 print('TEST OK | early exit after confirmed declining momentum')
 st=default_state(c);buy(st)
 for price in [.98,.95,.92,.85]:
  step(st,c,{mint:p(price,change=-12,buys=60,sells=12,vol=6000)})
 assert st['positions'],'price drop alone without weak flow must not trigger early exit'
 print('TEST OK | no weak exit on price drop alone')
 st=default_state(c);buy(st)
 for _ in range(8):step(st,c,{mint:p(.85,change=-12,buys=20,sells=40,vol=1500)})
 assert st['positions'],'cached identical snapshots must not trigger early exit'
 print('TEST OK | repeated cached quotes do not confirm early exit')
 st=default_state(c);buy(st)
 step(st,c,{mint:p(.95,change=-2,buys=40,sells=25,vol=3000)})
 st['positions'][mint]['stagnation']['start']-=31*60
 events,_=step(st,c,{mint:p(.951,change=-2,buys=40,sells=25,vol=3000)})
 assert events and events[0][0]=='SELL_STAGNATION' and not st['positions'],events
 print('TEST OK | 30-minute negative stagnation closes position')
 st=default_state(c);buy(st)
 events,_=step(st,c,{mint:p(1.04,change=2)})
 assert events[0][0]=='SELL',events
 print('TEST OK | normal profit exit')
 st=default_state(c);buy(st)
 events,_=step(st,c,{mint:p(1.15,change=12)})
 events,_=step(st,c,{mint:p(1.13,change=2,buys=30,sells=44)})
 assert events and events[0][0]=='SELL_TRAIL',events
 print('TEST OK | seller-led reversal exit')
 st=default_state(c)
 for price in [1,1,1.003,1.003,1.008,1.008]:step(st,c,{mint:p(price)})
 assert not st['positions'],'no buy on unchanged trade aggregates'
 print('TEST OK | cached trade counts rejected')
 st=default_state(c)
 for i,price in enumerate([1,1,1.003,1.003,1.008,1.008]):step(st,c,{mint:p(price,buys=45+i,sells=22+i//2,vol=6000)})
 assert st['positions'],'steady rolling volume can qualify when other conditions are met (V13)'
 print('TEST OK | acceleration optional in V13')
 st=default_state(c)
 for i,price in enumerate([1,1,1.003,1.003,1.008,1.008]):step(st,c,{mint:p(price,buys=45+i,sells=22+i//2,vol=100+10*i*i)})
 assert not st['positions'],'low volume must not qualify'
 print('TEST OK | absolute volume threshold')
 st=default_state(c);d={}
 step(st,c,{mint:p(1,buys=4,sells=8)},d)
 assert d.get('za malo kupujacych')==1,d
 assert diagnostic_lines(d)==['  - za malo kupujacych: 1'],diagnostic_lines(d)
 assert diagnostic_lines({})==['  - brak wycen do oceny']
 assert diagnostic_lines({'A':2,'B':5})==['  - B: 5','  - A: 2']
 print('TEST OK | diagnostics: rejection reason and printable report')
 st=default_state(c);d={}
 for i in range(8):step(st,c,{mint:p(1,buys=45+i,sells=22+i)},d)
 assert d.get('brak nowych zmian ceny')==1 or d.get('oczekiwanie na obserwacje')==1,d
 print('TEST OK | cached price observations do not qualify')
 # Rotating coverage should eventually scan the full pool and always include holdings.
 cc=dict(c,quotes_per_scan=30)
 pool={'So11111111111111111111111111111111111111112'}|{'Mint'+str(i).zfill(40) for i in range(100)}
 seen=set();cursor=0
 for _ in range(5):
  batch,cursor=rotate_watch(pool,{'So11111111111111111111111111111111111111112'},cc,cursor)
  assert 'So11111111111111111111111111111111111111112' in batch
  assert len(batch)<=30
  seen|=batch
 assert seen==pool,(len(seen),len(pool))
 print('TEST OK | rotating discovery pool and positions priority')
 # Mock discovery from multiple feeds and search pairs.
 old_fetch=globals()['fetch']
 try:
  def mock_fetch(url):
   if 'search?' in url:return {'pairs':[{'chainId':'solana','baseToken':{'address':mint}}]}
   return [{'chainId':'solana','tokenAddress':mint}]
  globals()['fetch']=mock_fetch
  found,errors,sources=discover_dex({'discovery_search_terms':['cat','dog']})
  assert found=={mint} and not errors and len(sources)==5
 finally:globals()['fetch']=old_fetch
 print('TEST OK | multi-source discovery and deduplication')
 sample={'data':[{'relationships':{'base_token':{'data':{'id':'solana_'+mint}}}},{'relationships':{'base_token':{'data':{'id':'solana_'+mint}}}},{'relationships':{'base_token':{'data':{'id':'eth_bad'}}}}]}
 assert gecko_mints(sample)=={mint}
 assert gecko_mints({'data':[{'attributes':{'address':mint}}]})==set()
 old_fetch=globals()['fetch']
 try:
  globals()['fetch']=lambda url: sample
  found,errors,sources=discover_gecko({'gecko_new_pages':2})
  assert found=={mint} and not errors and len(sources)==3
 finally:globals()['fetch']=old_fetch
 print('TEST OK | GeckoTerminal pool relationship mint extraction and deduplication')
 assert c['min_market_cap_usd']==3000
 low=p(1);low['marketCap']=2999
 valid=p(1);valid['marketCap']=3000
 assert 'kapitalizacja / plynnosc' in market_failures(low,c)
 assert 'kapitalizacja / plynnosc' not in market_failures(valid,c)
 print('TEST OK | cap threshold 3000 USD')
 assert c['min_5m_volume_usd']==550 and c['min_5m_buys']==5 and c['min_5m_sells']==3
 assert not c['require_volume_acceleration']
 active=p(1,change=1.2,buys=22,sells=12,vol=2400)
 active['marketCap']=10000;active['liquidity']['usd']=2500
 assert not market_failures(active,c),market_failures(active,c)
 print('TEST OK | relaxed V13 filters accept moderate activity')
 weak=p(1,buys=3,sells=1,vol=100)
 fail=market_failures(weak,c)
 assert 'za malo kupujacych' in fail and 'za maly wolumen' in fail and 'za malo sprzedajacych' in fail
 assert all_filter_counts({mint:weak},c)['za malo kupujacych']==1
 print('TEST OK | independent all-filter diagnostics')
 other='Mint'+str(1).zfill(40)
 high=p(1,buys=200,sells=100,vol=50000);high['baseToken']['address']=other
 ranked,_=ranked_watch({mint,other},{},dict(c,quotes_per_scan=1,exploration_fraction=0),0,{mint:p(1),other:high})
 assert len(ranked)==1
 assert top_activity_lines({mint:p(1),other:high})[0].split('|')[0].strip()==high['baseToken']['symbol']
 print('TEST OK | activity ranking and top10')
def test_smart_rotation():
 c={'quotes_per_scan':5,'fresh_candidate_fraction':0.4,'active_candidate_fraction':0.2,'quote_miss_threshold':3,'candidate_ttl_minutes':35,'max_discovery_pool':10}
 clock=10000;meta={};pool=refresh_pool(set(),{}, {'a','b','c','d','e','f'},meta,clock,c)
 assert len(pool)==6
 meta['a']['first_seen']=clock-1000;meta['a']['last_seen']=clock-1000
 meta['b']['misses']=3;meta['b']['last_checked']=clock
 chosen,_=smart_watch(pool,{},c,0,{},meta,clock)
 assert 'b' not in chosen and len(chosen)<=5
 pool=refresh_pool(pool,{'a'},set(),meta,clock+2200,c)
 assert pool=={'a'},pool
 print('TEST OK | V28 fresh priority, missing quote defer, TTL, held protection')
 # V30: fresh candidates that have never been bought get first preference.
 meta2={x:{'first_seen':clock,'last_seen':clock,'misses':0} for x in ('a','b','c','d')}
 chosen,_=smart_watch(set(meta2),{},dict(c,quotes_per_scan=2,fresh_candidate_fraction=1,active_candidate_fraction=0),0,{},meta2,clock,{'c','d'})
 assert chosen=={'a','b'},chosen
 print('TEST OK | V30 unique contracts prioritized')

if __name__=='__main__':
 raise SystemExit('R57: use R57_OFFLINE.py; network blocked')
if False:
 ap=argparse.ArgumentParser();ap.add_argument('--test',action='store_true');ap.add_argument('--once',action='store_true');ap.add_argument('--mode',choices=['choose','new','continue'],default='choose');args=ap.parse_args()
 try:
  (test(),test_smart_rotation()) if args.test else run(args.once,args.mode)
 except (KeyboardInterrupt,SystemExit):raise
 except BaseException:
  details=traceback.format_exc()
  print('AWARIA BOTA - szczegoly zapisano w BLAD_BOTA.log\n'+details,flush=True)
  with (ROOT/'BLAD_BOTA.log').open('a',encoding='utf-8') as f:f.write(now()+' AWARIA GLOWNA\n'+details+'\n')
  raise
