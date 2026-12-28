"""Read-only dual-provider CPMM candidate. Unsupported pools fail closed."""
import base64, hashlib, json, time, urllib.parse
from concurrent.futures import ThreadPoolExecutor
import threading
from R19_RESERVE import decode_pool,effective_raw,b58
from R61_MARKET_SCHEMA import address
from R19_DEX_REGISTRY import require_cpmm
CPMM='CPMMoo8L3F4NbTegBCKVNunggL7H1ZpdTHKxQB5qKP1C'
TOKEN='TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA'
# Authority is derived below rather than trusting a supplied address.
def un58(s):
 from R19_RESERVE import ALPHABET
 address(s); n=0
 for c in s:n=n*58+ALPHABET.index(c)
 return n.to_bytes(32,'big')
def oncurve(b):
 p=2**255-19;y=int.from_bytes(b,'little')&((1<<255)-1)
 if y>=p:return False
 d=-121665*pow(121666,-1,p)%p; den=(d*y*y+1)%p
 if not den:return False
 x=(y*y-1)*pow(den,-1,p)%p
 return x==0 or pow(x,(p-1)//2,p)==1
def authority():
 for bump in range(255,-1,-1):
  b=hashlib.sha256(b'vault_and_lp_mint_auth_seed'+bytes([bump])+un58(CPMM)+b'ProgramDerivedAddress').digest()
  if not oncurve(b):return b58(b)
 raise ValueError('PDA')
def account(a,owner):
 if not isinstance(a,dict) or a.get('owner')!=owner or a.get('executable') is not False:raise ValueError('owner')
 d=a['data'];
 if len(d)!=2 or d[1]!='base64':raise ValueError('encoding')
 return base64.b64decode(d[0],validate=True)
def snapshot(rows,mint):
 p=decode_pool(account(rows[0],CPMM));v=account(rows[1],TOKEN)
 if p['other_mint']!=mint or p['token_program']!=TOKEN or b58(v[32:64])!=authority():raise ValueError('identity')
 if v[109:113]!=b'\x01\x00\x00\x00':raise ValueError('native')
 return p,effective_raw(p,v)
def verify(pair,mint,keys,fetch,stopped,permit,evidence_sink=None):
 address(pair);address(mint)
 gate=threading.Lock()
 def rpc(provider,ids):
  with gate:
   if stopped() or not permit(provider):raise ValueError('STOP/limit')
  k=urllib.parse.quote(keys[provider]['key'],safe='');url=('https://mainnet.helius-rpc.com/?api-key=' if provider=='Helius' else 'https://solana-mainnet.g.alchemy.com/v2/')+k
  if provider=='Chainstack':
   from R19_SEVEN import chain_url
   url=chain_url(keys[provider]['key'])
  d=fetch(url,body={'jsonrpc':'2.0','id':7,'method':'getMultipleAccounts','params':[ids,{'encoding':'base64','commitment':'finalized'}]})
  if d.get('id')!=7 or 'error' in d:raise ValueError('RPC')
  r=d['result'];s=r['context']['slot'];v=r['value']
  if type(s)!=int or s<=0 or len(v)!=len(ids):raise ValueError('schema')
  from R26_METADATA import canonical_account
  return s,[canonical_account(a) for a in v]
 start=time.monotonic();received=time.time();_,first=rpc('Helius',[pair])
 if first[0].get('owner')=='675kPX9MHTjS2zt1qfr1NYHuzeLXfQM9H24wFSUt1Mp8':
  if evidence_sink is None:
   from R19_DEX_REGISTRY import UnsupportedPool
   raise UnsupportedPool('AMM v4: evidence required')
  from R19_R11_TRANSPORT import collect
  collect(pair,mint,keys,fetch,stopped,permit,evidence_sink,first=first)
  raise ValueError('AMM v4 research only')
 require_cpmm(first[0]);p=decode_pool(account(first[0],CPMM));ids=[pair,p['vault']]
 providers=['Helius','Alchemy']+(['Chainstack'] if 'Chainstack' in keys else [])
 with ThreadPoolExecutor(max_workers=len(providers)) as executor:
  futures={provider:executor.submit(rpc,provider,ids) for provider in providers}
  responses={provider:f.result() for provider,f in futures.items()}
 s,a=responses['Helius'];t,b=responses['Alchemy']
 pa,x=snapshot(a,mint);pb,y=snapshot(b,mint)
 extra={}
 if 'Chainstack' in responses:
  cs,cv=responses['Chainstack']
  if cs!=s or cv!=a:raise ValueError('snapshot mismatch')
  extra={'chainstack':cv,'chainstack_slot':cs}
 if stopped() or time.monotonic()-start>20 or s!=t or a!=b or pa!=p or pb!=p or x!=y:raise ValueError('snapshot mismatch')
 result={'value':x/1e9,'received':received,'source':'Helius + Alchemy / CPMM','slot':s,'pair':pair,'mint':mint,'vault':p['vault'],'sha256':hashlib.sha256(json.dumps(a,sort_keys=True).encode()).hexdigest(),'verified':True}

 if evidence_sink is not None:
  result['evidence_id']=evidence_sink({'pair':pair,'mint':mint,'accounts':ids,'slot':s,'helius':a,'alchemy':b,'result':result.copy(),**extra})
 return result


def reserve_accounts(pair,plan):
 return [pair]+plan.get('vaults',[plan['vault']])
def reserve_snapshot(pair,mint,rows):
 if rows[0].get('owner')=='pAMMBay6oceH9fJKBRHGP5D4bD4sWpmSwMn52FMfXEA':
  from R19_PUMPSWAP import snapshot as pump_snapshot
  return pump_snapshot(pair,mint,rows)
 return snapshot(rows,mint)

def u64_balance(vault):
 return int.from_bytes(vault[64:72],'little')+int.from_bytes(vault[113:121],'little')
def verify_batch(pairs,keys,fetch,stopped,evidence_sink,extended=False,orders=None,layout_cache=None,slot_history=None,route_hint=None,rpc_capacity=None,route_status=None):
 """Two-stage CPMM batch; preserve existing strict per-pool evidence contract."""
 pairs=list(dict.fromkeys(pairs))[:33]; out={}; plans={}
 providers=[k for k in ('Helius','Alchemy','Chainstack') if k in keys]
 if not pairs or len(providers)<2:return out
 received=time.time(); batch_started=time.monotonic()
 simulation=None; route=None
 def note(code,**detail):
  if route_status:route_status({"code":code,**detail})
 if route_hint:note("ROUTE_PRECHECK")
 if extended and route_hint and orders=={}:
  from R14_BRIDGE import available
  from R11_PAPER_QUOTES import USDC
  try:
   h=route_hint
   if 0<=received-h['received']<=180 and (h['pair'],h['mint']) in pairs and h['bridge']!=h['pair'] and len(pairs)<33:
    route=h.copy()
    from R57_EVIDENCE import runtime_status
    if not available() or runtime_status()=='ROUTE_SOLDERS_VERSION_UNREVIEWED':
     route['math57']=True
     note(runtime_status()+'_MATH_FALLBACK')
    pairs=list(dict.fromkeys([(h['pair'],h['mint']),(h['bridge'],USDC)]+pairs))
  except (KeyError,TypeError,ValueError,ImportError):pass
  if not route:
   from R57_EVIDENCE import runtime_status
   code=runtime_status()
   if code=="ROUTE_RUNTIME_READY":code="ROUTE_HINT_EXPIRED_OR_OUTSIDE_BATCH"
   note(code)
 def rpc(provider,ids,min_slot=None):
  if stopped():raise ValueError('STOP/limit')
  k=urllib.parse.quote(keys[provider]['key'],safe='')
  url=('https://mainnet.helius-rpc.com/?api-key=' if provider=='Helius' else 'https://solana-mainnet.g.alchemy.com/v2/')+k
  if provider=='Chainstack':
   from R19_SEVEN import chain_url
   url=chain_url(keys[provider]['key'])
  d=fetch(url,body={'jsonrpc':'2.0','id':7,'method':'getMultipleAccounts','params':[ids,{'encoding':'base64+zstd' if simulation or route and route.get('ids') and not route.get('math57') else 'base64','commitment':'finalized',**({'minContextSlot':min_slot} if min_slot else {})}]})
  if d.get('id')!=7 or 'error' in d:raise ValueError('RPC')
  r=d['result']; slot=r['context']['slot']; rows=r['value']
  if type(slot)!=int or slot<=0 or (min_slot is not None and slot<min_slot) or not isinstance(rows,list) or len(rows)!=len(ids):raise ValueError('schema')
  if simulation or route and route.get('ids') and not route.get('math57'):
   from R14_BRIDGE import decode
   rows=decode(rows)
  from R26_METADATA import canonical_account
  return slot,dict(zip(ids,map(canonical_account,rows)))
 # Cached pool bytes are address hints only, never evidence. One batch uses
 # either discovery + two final reads, or two/three final reads without discovery.
 cached=extended and layout_cache is not None and len(providers)>=2 and all((p,m) in layout_cache for p,m in pairs)
 first={p:layout_cache[(p,m)] for p,m in pairs} if cached else None
 first_slot=None
 start=int(received//20)%len(providers) if extended else 0
 order=slot_history.discovery_order(providers,start) if slot_history is not None else providers[start:]+providers[:start]
 # A discovery read consumes a slot; leave two final reads available.
 if rpc_capacity is not None and not cached:
  order=[p for p in order if rpc_capacity.get(p,0)>0 and sum(rpc_capacity.get(v,0)-(v==p)>0 for v in providers)>=2]
 for provider in ([] if cached else order):
  if provider not in keys or stopped():continue
  if rpc_capacity is not None and (rpc_capacity.get(provider,0)<=0 or sum(rpc_capacity.get(v,0)-(v==provider)>0 for v in providers)<2):continue
  try:
   if rpc_capacity is not None:rpc_capacity=dict(rpc_capacity);rpc_capacity[provider]-=1
   known={p:layout_cache[(p,m)] for p,m in pairs if layout_cache is not None and (p,m) in layout_cache}
   missing=list(dict.fromkeys(p for p,m in pairs if p not in known))
   first_slot,discovered=rpc(provider,missing)
   first={**known,**discovered};break
  except Exception:continue
 if first is None:
  if route:note("ROUTE_DISCOVERY_RPC_FAILED")
  return {p:{'reserve_diagnostic':{'status':'VETO','reason':'Brak odczytu identyfikacji puli RPC / limit'}} for p,m in pairs}
 for pair,mint in pairs:
  try:
   address(pair);address(mint)
   if first[pair].get('owner')=='pAMMBay6oceH9fJKBRHGP5D4bD4sWpmSwMn52FMfXEA':
    from R19_PUMPSWAP import plan as pump_plan
    plan=pump_plan(pair,mint,first[pair])
   elif first[pair].get('owner')=='675kPX9MHTjS2zt1qfr1NYHuzeLXfQM9H24wFSUt1Mp8':
    from R19_R11_AMM import inspect_pool
    plan=inspect_pool(first[pair],mint)
   else:
    require_cpmm(first[pair]); plan=decode_pool(account(first[pair],CPMM))
   if plan['other_mint']!=mint:raise ValueError('identity')
   plans[pair]=(mint,plan)
   if layout_cache is not None:layout_cache[(pair,mint)]=first[pair]
  except Exception as exc:
   from R19_DEX_REGISTRY import recognize
   try:kind=recognize(first[pair])
   except Exception:kind='Nieznana pula'
   try:
    from R13_PROOFS import dex_diagnostic
    reason=dex_diagnostic(first[pair],mint)
   except Exception:reason=None
   out[pair]={'reserve_diagnostic':{'status':'VETO','reason':reason or kind+': '+(str(exc) if isinstance(exc,ValueError) and str(exc).startswith('PumpSwap ') else 'nieobsługiwany format lub tożsamość')}}
 ids=list(dict.fromkeys(a for p,(m,v) in plans.items() for a in reserve_accounts(p,v)))
 if not ids:return out
 from R13_PROOFS import extra,structural
 if extended:
  from R17_CLOCK import CLOCK,chain_time
  from R14_CREATOR import accounts as creator_accounts
  from R15_PROOF import inspect as inspect15,token_vault
  # Pack a whole proof bundle per pool. Previously the batch could fill
  # almost all 100 slots with reserves/mints and leave no space for owner
  # or token vault observations. Never add RPC calls or exceed 100 accounts.
  packed=[CLOCK]
  if route:
   try:
    from R14_SVM import keys as route_keys
    if route.get('math57'):from R57_CPMM_MATH import keys as route_keys
    from R11_PAPER_QUOTES import USDC
    if route['pair'] not in plans or route['bridge'] not in plans:raise ValueError('route unavailable')
    wanted=list(dict.fromkeys(route_keys(route['pair'],route['mint'],first[route['pair']])+route_keys(route['bridge'],USDC,first[route['bridge']])))
    if len(wanted)>100:raise ValueError('route account budget')
    packed=list(dict.fromkeys(packed+wanted))
   except (ValueError,TypeError,KeyError,AttributeError):note("ROUTE_LAYOUT_OR_ACCOUNTS_UNAVAILABLE");route=None
  for pair,(mint,plan) in list(plans.items()):
   try:
    needed=reserve_accounts(pair,plan)+extra(first[pair],mint)
    if orders is not None:
     needed += [x[0] for x in creator_accounts(first[pair],mint)]+token_vault(first[pair],mint)
    combined=list(dict.fromkeys(packed+needed))
   except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError):
    del plans[pair]
    out[pair]={'reserve_diagnostic':{'status':'VETO','reason':'Brak spójnych adresów pakietu dowodów'}}
    continue
   if len(combined)>100:
    del plans[pair]
    out[pair]={'reserve_diagnostic':{'status':'VETO','reason':'Odroczono: limit 100 kont, pełny pakiet dowodów'}}
   else:packed=combined
  ids=packed
  if not plans:return out
  if route:
   try:
    from R14_SVM import keys as route_keys
    if route.get('math57'):from R57_CPMM_MATH import keys as route_keys
    from R11_PAPER_QUOTES import USDC
    if route['pair'] not in plans or route['bridge'] not in plans:raise ValueError('route unavailable')
    wanted=list(dict.fromkeys(route_keys(route['pair'],route['mint'],first[route['pair']])+route_keys(route['bridge'],USDC,first[route['bridge']])))
    if len(set(ids+wanted))>100:raise ValueError('route account budget')
    route['ids']=wanted;ids=list(dict.fromkeys(ids+wanted))
   except (ValueError,TypeError,KeyError,AttributeError):note("ROUTE_LAYOUT_OR_ACCOUNTS_UNAVAILABLE");route=None
  if orders:
   from R14_BRIDGE import target,available
   if available():simulation=target(first,plans,ids,orders)
   if simulation:ids=list(dict.fromkeys(ids+simulation[2]))
 # Discovery bytes are only layout hints. Age starts before final account reads,
 # still bounded by the independent on-chain Clock and total batch deadline.
 received=time.time()
 try:
  with ThreadPoolExecutor(max_workers=len(providers)) as ex:
   selected=providers
   if rpc_capacity is not None:
    selected=[p for p in providers if rpc_capacity.get(p,0)>0]
    if extended and not cached and len(selected)==3:selected=[p for p in selected if p!=provider]
   elif extended and len(providers)==3 and not cached:
    selected=[p for p in providers if p!=provider]
   if len(selected)<2:raise ValueError('Brak budżetu dwóch odczytów')
   # Start both finalized reads together, without relaxing exact-slot admission.
   import threading
   sync=threading.Barrier(len(selected),timeout=2)
   from R58_SLOT_SYNC import delays as slot_delays
   delays=slot_delays(slot_history.samples,selected) if slot_history is not None and not slot_history.explore() else {}
   def simultaneous(name):
    sync.wait()
    if delays.get(name):time.sleep(delays[name])
    if stopped():raise ValueError('STOP/limit')
    return rpc(name,ids,first_slot)
   futures={p:ex.submit(simultaneous,p) for p in selected}; responses={}
   for provider,f in futures.items():
    try:responses[provider]=f.result()
    except Exception:continue
  if slot_history is not None:slot_history.record({p:v[0] for p,v in responses.items()})
  for pair,(mint,plan) in plans.items():
   try:
    from itertools import combinations
    accounts=reserve_accounts(pair,plan); matched=None
    for left,right in sorted(combinations(responses,2),key=lambda p:abs(responses[p[0]][0]-responses[p[1]][0])):
     slot,rows=responses[left]; t,other=responses[right]
     if abs(slot-t)>2:continue
     a=[rows[k] for k in accounts]; b=[other[k] for k in accounts]
     if a!=b:continue
     matched=(left,right,slot,t,a,b);break
    if matched is None:raise ValueError('Brak dwóch zgodnych odczytów RPC w tym samym slocie')
    left,right,slot,t,a,b=matched
    if plan.get('kind')=='Raydium AMM v4':
     from R19_R11_AMM import compare
     if stopped() or time.monotonic()-batch_started>20 or any(cs!=slot or [rows[k] for k in accounts]!=a for cs,rows in responses.values()):raise ValueError('snapshot mismatch')
     from R19_R11_PDA import identity
     identity(pair,mint,a)
     research=compare(pair,mint,slot,a,t,b)
     if a[0]!=first[pair]:raise ValueError('identity')
     out[pair]={'reserve_diagnostic':dict(status='VETO',reason='AMM v4: wynik orientacyjny, brak weryfikacji programu',candidate_raw=research['candidate_raw'])}
     continue
    # For three reads, only an exact-slot quorum can qualify. An independent
    # response at another slot is not evidence for this snapshot. Any account
    # conflict at the quorum slot still vetoes the pool.
    active=responses
    if cached and slot==t:
     active={k:v for k,v in responses.items() if v[0]==slot}
    pa,x=reserve_snapshot(pair,mint,a)
    if stopped() or time.monotonic()-batch_started>20:raise ValueError('Dowód wygasł lub STOP')
    if {k:v for k,v in pa.items() if k!='fees'}!={k:v for k,v in plan.items() if k!='fees'}:raise ValueError('Zmiana tożsamości puli')
    if extended:
     # Recompute addresses from the final pool. Never carry extra evidence
     # forward from the hint; discard layout changes and re-identify next cycle.
     if set(extra(a[0],mint))!=set(extra(first[pair],mint)) or (orders is not None and (creator_accounts(a[0],mint)!=creator_accounts(first[pair],mint) or token_vault(a[0],mint)!=token_vault(first[pair],mint))):raise ValueError('Zmiana tożsamości puli')
    if layout_cache is not None:layout_cache[(pair,mint)]=a[0]
    for provider,(cs,rows) in active.items():
     if abs(cs-slot)>2 or abs(cs-t)>2 or [rows[k] for k in accounts]!=a:raise ValueError('Niezgodne dane kont RPC')
    result={'rpc_slots':{name:v[0] for name,v in active.items()},'value':x/1e9,'received':received,'source':left+' + '+right+' / '+plan.get('kind','CPMM'),'slot':slot,'slot_b':t,'consensus':'PAPER_BOUNDED_MATCH','pair':pair,'mint':mint,'vault':plan['vault'],'sha256':hashlib.sha256(json.dumps(a,sort_keys=True).encode()).hexdigest(),'verified':True}
    extras={}; clocks={}
    if extended:
     clocks={name:read.get(CLOCK) for name,(cs,read) in active.items()}
     stamp=chain_time(result['rpc_slots'],clocks)
     if stamp is not None:result['chain_time']=stamp
     if plan.get('kind','CPMM')=='CPMM':
      vault=account(a[1],TOKEN)
      if u64_balance(vault)>a[1].get('lamports',-1) or any(vault[72:76]+vault[129:133]):raise ValueError('CPMM backing')
     names=extra(a[0],mint)+[v[0] for v in creator_accounts(a[0],mint) if v[0] in ids]
     names+=[k for k in token_vault(a[0],mint) if k in ids]
     extras={name:{k:read[k] for k in names} for name,(cs,read) in active.items()}
     if any(v!=extras[left] for v in extras.values()):raise ValueError('Niezgodne dane kont RPC')
     result['structure']=inspect15(a[0],mint,extras[left])
    if simulation and simulation[0]==pair and result.get('structure',{}).get('mint') and not result['structure'].get('veto'):
     from R14_BRIDGE import run
     result['svm14']=run(simulation,{k:active[k] for k in (left,right)},received,stopped,result)
    route_bundle=None;route_replay=None
    if route and route['pair']==pair:
     note('ROUTE_SLOT_MISMATCH' if slot!=t else 'ROUTE_CLOCK_OR_STRUCTURE_VETO')
    if route and route.get('ids') and route.get('math57') and route['pair']==pair and slot==t and stamp is not None and not result.get('structure',{}).get('veto'):
     from R57_CPMM_MATH import roundtrip
     try:
      result['route57_math']=roundtrip(route,route['ids'],{k:active[k] for k in (left,right)},received,stopped);note('ROUTE_CPMM_MATH_NOT_VM')
     except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError):note('ROUTE_CPMM_MATH_UNSUPPORTED_OR_INVALID')
    if route and route.get('ids') and not route.get('math57') and route['pair']==pair and slot==t and stamp is not None and 0<=time.time()-stamp<=30 and not result.get('structure',{}).get('veto'):
     from R28_ROUTE_HINT import run_local,bundle_for,digest
     hint={k:v for k,v in route.items() if k!='ids'}; rr={k:active[k] for k in (left,right)}
     from R58_ROUTE_REPLAY import replay
     first_run,route_replay,replay_code=replay(hint,route['ids'],rr,received,stopped,runner=run_local)
     result['route28_diagnostic']=first_run
     note(replay_code)
     if first_run:
      route_bundle=bundle_for(hint,route['ids'],rr,received)
      if first_run.get('bundle_sha256')!=digest(route_bundle):raise ValueError('route binding')
    owner_reads=None
    if extended and slot==t and stamp is not None:
     from R28_EVIDENCE import batch_rows
     try:owner_reads=batch_rows(mint,{k:v[1] for k,v in active.items()},result['rpc_slots'])
     except (ValueError,TypeError,KeyError,AttributeError):pass
    result['evidence_id']=evidence_sink({'route28_bundle':route_bundle,'route29_replay':route_replay,'owner_reads28':owner_reads,'extra_reads':extras,'clock_reads':clocks,'pair':pair,'mint':mint,'accounts':accounts,'slot':slot,'slot_b':t,'providers':[left,right],'read_a':a,'read_b':b,'rpc_reads':{name:[v[1][k] for k in accounts] for name,v in active.items()},'result':result.copy()});out[pair]={'effective_wsol':result}
    if route_status and route_replay is not None and route_replay==result.get('route28_diagnostic'):
     report=__import__('R59_MAX').receipt(result,received)
     if report:route_status({'last_verified59':report})
   except Exception as exc:
    reason=str(exc) if (isinstance(exc,ValueError) and str(exc).startswith('PumpSwap ')) or str(exc) in ('Dowód wygasł lub STOP','Niezgodne sloty Helius/Alchemy','Niezgodne dane kont RPC','Zmiana tożsamości puli','Brak dwóch zgodnych odczytów RPC w tym samym slocie') else 'Niezgodne konta lub dowód rezerwy'
    if len(responses)>=2 and matched is None:
     reason='Rozbieżne konta lub sloty RPC: '+', '.join(k+' '+str(v[0]) for k,v in responses.items())
    if route and route['pair']==pair:
     from R60_MAX import quorum_diagnostic
     note('ROUTE_RESERVE_OR_QUORUM_FAILED',quorum60=quorum_diagnostic(responses,accounts))
    if len(responses)<2:reason='Brak odpowiedzi: '+', '.join(k for k in selected if k not in responses)
    if layout_cache is not None and 'tożsamości' in reason:layout_cache.pop((pair,mint),None)
    out[pair]={'reserve_diagnostic':{'status':'VETO','reason':reason,'attempt_slots':{name:v[0] for name,v in responses.items()}}}
 except Exception:
  for pair in plans:out[pair]={'reserve_diagnostic':{'status':'VETO','reason':'Brak odpowiedzi dostawcy RPC / limit'}}
 return out
