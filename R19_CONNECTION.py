import ctypes as c, os, json, time, threading, urllib.request as u, urllib.error, urllib.parse, tempfile
from pathlib import Path
from R19_KEYS import Keys, PROVIDERS
SOL='So11111111111111111111111111111111111111112'
class Blob(c.Structure):
 _fields_=[('size',c.c_uint32),('data',c.POINTER(c.c_ubyte))]
def dpapi(data, decrypt=False):
 if os.name!='nt':raise ValueError('DPAPI niedostępne')
 buf=c.create_string_buffer(data); src=Blob(len(data),c.cast(buf,c.POINTER(c.c_ubyte))); dst=Blob()
 fn=c.windll.crypt32.CryptUnprotectData if decrypt else c.windll.crypt32.CryptProtectData
 if not fn(c.byref(src),None,None,None,None,1,c.byref(dst)):raise ValueError('Błąd DPAPI')
 try:return c.string_at(dst.data,dst.size)
 finally:c.windll.kernel32.LocalFree(dst.data)
class NoRedirect(u.HTTPRedirectHandler):
 def redirect_request(self,*a,**kw):return None

_ledger=None
from R12_QUEUE import lane
from R15_API import pause,explain,fallback,record
def request(url,headers=None,body=None):
 from R11_API_LEDGER import provider_for
 provider=provider_for(url)
 if not provider:raise ValueError('Nieznane API')
 if provider in ('Raydium','Meteora'):
  p=urllib.parse.urlsplit(url)
  expected='/pools/info/list-v2' if provider=='Raydium' else '/pools'
  if p.path!=expected or p.username or p.password or p.port not in (None,443) or p.fragment or body is not None or headers or _ledger is None:raise ValueError('Tylko publiczny odczyt listy pul z limitem')
 with lane(provider).claim():
  if provider=='Jupiter':
   from R36_RATE import pacing
   pacing(_ledger)
  try:data=_request(url,headers,body)
  except urllib.error.HTTPError as e:
   if provider in ('Raydium','Meteora') and e.code in (401,402,403):pause(_ledger,provider,1800)
   if provider=='Jupiter' and e.code==400:
    from R39_DIAGNOSTIC import http_error
    http_error(e)
   if provider=='Birdeye' and e.code==400:
    from R15B_API import birdeye_error
    birdeye_error(e,url)
    if any(v in e.r15_safe for v in ("limit lub kredyty","dostęp w planie")):pause(_ledger,provider,1800)
   record(_ledger,provider,("HTTP "+str(e.code)+" • "+explain(e)) if provider in ("Raydium","Meteora") else explain(e))
   if e.code==429:
    delay=(e.headers or {}).get('Retry-After')
    if provider=='Jupiter':
     from R36_RATE import observe
     observe(_ledger,(headers or {}).get('x-api-key'),e.headers or {})
    precise=False
    if provider=='Jupiter' and not delay:
     try:
      seconds=int(e.headers['x-ratelimit-reset'])-time.time()
      if not 0<=seconds<=60:raise ValueError('reset')
      delay=max(1,__import__('math').ceil(seconds));precise=True
     except (KeyError,TypeError,ValueError):pass
    pause(_ledger,provider,delay,precise=precise)
   raise
  except Exception as e:
   record(_ledger,provider,("HTTP "+str(e.code)+" • "+explain(e)) if provider in ("Raydium","Meteora") else explain(e))
   raise
  record(_ledger,provider,'JSON')
  return data

def _request(url,headers=None,body=None):
 from R11_API_LEDGER import provider_for
 if _ledger is not None:
  from R11_API_LEDGER import claim,HOSTS
  from R11_API_LEDGER import provider_for
  method=body.get('method') if isinstance(body,dict) else None
  units=10 if method in ('getProgramAccounts','getTransactionsForAddress') else 2 if method in ('getSignaturesForAddress','getTransaction') else 1
  claim(_ledger,provider_for(url),units,reserve_census=True,jupiter_key=(headers or {}).get('x-api-key',''),transport=True,paprika_keyless=provider_for(url)=='DexPaprika' and not (headers or {}).get('Authorization'))
 req=u.Request(url,data=None if body is None else json.dumps(body).encode(),headers={'Accept':'application/json',**({'Content-Type':'application/json'} if body is not None or provider_for(url)=='Birdeye' else {}),**(headers or {})})
 with u.build_opener(u.ProxyHandler({}),NoRedirect()).open(req,timeout=8) as r:
  method=body.get('method') if isinstance(body,dict) else None
  cap=8*1048576 if provider_for(url)=='Helius' and method=='getTransactionsForAddress' else 4*1048576 if method=='getProgramAccounts' and provider_for(url) in ('Helius','Alchemy','Chainstack') else 1048576
  raw=r.read(cap+1)
  if len(raw)>cap:raise ValueError('Limit odpowiedzi')
  result=json.loads(raw)
  if provider_for(url)=='Jupiter':
   from R36_RATE import observe
   observe(_ledger,(headers or {}).get('x-api-key'),getattr(r,'headers',{}))
  return result

def probe(n,v,mint=SOL):
 k=urllib.parse.quote(v['key'],safe='')
 if n=='DexPaprika':
  from R19_SEVEN import paprika
  d=paprika(request,v['key'],'/usage')
  if not isinstance(d,dict) or not isinstance(d.get('plan'),str) or d['plan'].lower()=='keyless':raise ValueError('Klucz niepotwierdzony')
  return {}
 if n in ('Alchemy','Helius','Chainstack'):
  url='https://solana-mainnet.g.alchemy.com/v2/'+k if n=='Alchemy' else 'https://mainnet.helius-rpc.com/?api-key='+k
  if n=='Chainstack':
   from R19_SEVEN import chain_url
   url=chain_url(v['key'])
  d=request(url,body={'jsonrpc':'2.0','id':1,'method':'getSlot','params':[{'commitment':'finalized'}]})
  if d.get('id')!=1 or type(d.get('result')) is not int or d['result']<=0:raise ValueError('RPC odrzucone')
  return {}
 if n=='Jupiter':
  d=request('https://api.jup.ag/tokens/v2/search?query='+mint,{'x-api-key':v['key']})
  return next(x for x in d if x.get('id')==mint)
 if n=='Birdeye':
  d=request('https://public-api.birdeye.so/defi/price?address='+mint,{'X-API-KEY':v['key'],'x-chain':'solana'})
  if d.get('success') is not True or not isinstance(d.get('data',{}).get('value'),(int,float)):raise ValueError('Brak ceny')
  return d['data']
 if n=='GoPlus Labs':return goplus(v,mint)
 raise ValueError('Dostawca')
class GoPlusError(ValueError):pass
_GP_LOCK=threading.Lock()
_GP_CACHE={}
_GP_LAST={}
def gp_check(d,stage):
 if not isinstance(d,dict):raise GoPlusError(stage+': nieprawidłowy JSON')
 code=d.get('code')
 if code!=1:
  if code==4029:pause(_ledger,'GoPlus')
  labels={2:'dane częściowe',4010:'App Key nie istnieje',4011:'podpis wygasł lub powtórzony',4012:'błędny podpis',4023:'brak tokena dostępu',4029:'limit API',5006:'błędne parametry',2021:'brak danych tokena'}
  raise GoPlusError(stage+': '+('kod '+str(code)+' – '+labels.get(code,'odmowa API')) if type(code) is int else stage+': brak kodu API')
 return d.get('result',d.get('data',d))
def gp_request(stage,*args,**kwargs):
 try:return request(*args,**kwargs)
 except urllib.error.HTTPError as e:raise GoPlusError(stage+': HTTP '+str(e.code)) from None
 except Exception as e:raise GoPlusError(stage+' • '+explain(e)) from None
def goplus(v,mint,public=False):
 import hashlib
 with _GP_LOCK:
  headers={}
  if not public:
   if not v.get('key') or not v.get('secret'):raise GoPlusError('Brak App Key lub App Secret')
   ident=hashlib.sha256((v['key']+'\0'+v['secret']).encode()).digest()
   cached=_GP_CACHE.get(ident)
   if cached and time.monotonic()<cached[1]:token=cached[0]
   else:
    ts=int(time.time())
    if _GP_LAST.get(ident)==ts:raise GoPlusError('Autoryzacja: poczekaj na nowy znacznik czasu')
    _GP_LAST[ident]=ts
    sig=hashlib.sha1((v['key']+str(ts)+v['secret']).encode()).hexdigest()
    r=gp_check(gp_request('Pobranie Access Token','https://api.gopluslabs.io/api/v1/token',body={'app_key':v['key'],'time':ts,'sign':sig}),'Pobranie Access Token')
    from R15B_API import access
    token=access(r)
    if not isinstance(token,str) or not token or any(ord(x)<33 or ord(x)>126 for x in token):raise GoPlusError('Pobranie Access Token: brak poprawnego tokena')
    ttl=r.get('expires_in',300)
    if isinstance(ttl,str) and ttl.isdecimal():ttl=int(ttl)
    if type(ttl) is not int or ttl<=0:ttl=60
    _GP_CACHE.clear();_GP_CACHE[ident]=(token,time.monotonic()+max(0,min(ttl,300)-30))
   headers={'Authorization':'Bearer '+token}
  url='https://api.gopluslabs.io/api/v1/solana/token_security?'+urllib.parse.urlencode({'contract_addresses':mint})
  try:r=gp_check(gp_request('Raport Solana',url,headers),'Raport Solana')
  except GoPlusError as exc:
   if not public and fallback(exc):_GP_CACHE.pop(ident,None)
   raise
  if not isinstance(r,dict) or not isinstance(r.get(mint),dict) or not r[mint]:raise GoPlusError('Raport Solana: brak danych dla mint')
  return r[mint]
class Connections(Keys):
 def __init__(self,home):
  super().__init__();self.path=Path(home)/'api_keys.dpapi';self.info={};self.pending=set();self.last={};self.error=''
  if self.path.exists():
   try:self._values=json.loads(dpapi(self.path.read_bytes(),True))
   except Exception:self.error='Nie można odszyfrować kluczy; zapis zablokowany'
 def status(self):
  with self._lock:return {n:dict(configured=n in self._values,secret_required=extra,state='NIESPRAWDZONE' if n in self._values else 'BRAK KLUCZA',**{})|self.info.get(n,{})|{'storage_error':self.error,'secret_saved':bool(self._values.get(n,{}).get('secret'))} for n,extra in PROVIDERS.items()}
 def change(self,op,name,value=None):
  if self.error:raise ValueError(self.error)
  if name not in PROVIDERS:raise ValueError('Dostawca')
  with self._lock:
   old=dict(self._values)
   if op=='api_remove':self._values.pop(name,None)
   elif op=='api_save':
    fields=['key','secret'] if PROVIDERS[name] else ['key']
    if not isinstance(value,dict) or any(not isinstance(value.get(f),str) or not 1<=len(value[f])<=2048 or any(not 33<=ord(ch)<=126 for ch in value[f]) for f in fields):raise ValueError('Nieprawidłowy klucz')
    if name=='Chainstack':
     from R19_SEVEN import chain_url
     chain_url(value['key'])
    self._values[name]={f:value[f] for f in fields}
   else:raise ValueError('Operacja')
   try:
    encrypted=dpapi(json.dumps(self._values).encode());fd,p=tempfile.mkstemp(dir=self.path.parent)
    try:
     with os.fdopen(fd,'wb') as f:f.write(encrypted);f.flush();os.fsync(f.fileno())
     os.replace(p,self.path)
    finally:
     if os.path.exists(p):os.unlink(p)
   except Exception:self._values=old;raise ValueError('Nie zapisano klucza: błąd szyfrowania lub zapisu')
   self.info.pop(name,None)
  return self.status()
 def schedule(self,name=None,automatic=False,public=False):
  with self._lock:
   for n in ([name] if name else PROVIDERS):
    if (n not in self._values and not (public and n=='GoPlus Labs')) or n in self.pending or time.monotonic()-self.last.get(n,-1e9)<(300 if automatic else 15):continue
    self.pending.add(n);self.last[n]=time.monotonic();v=self._values.get(n,{});self.info[n]={'state':'SPRAWDZANIE','last_ok':self.info.get(n,{}).get('last_ok')};threading.Thread(target=self.run,args=(n,v,public),daemon=True).start()
 def run(self,n,v,public=False):
  t=time.monotonic();state='POŁĄCZONO'
  try:
   if n=='GoPlus Labs':
    public=public or not v
    try:
     if public:raise GoPlusError('Tryb publiczny')
     goplus(v,SOL)
    except GoPlusError as err:
     if not public and not fallback(err):raise
     goplus({},SOL,public=True);state='POŁĄCZONO PUBLICZNIE' if public else 'POŁĄCZONO PUBLICZNIE • '+str(err)
   else:probe(n,v)
  except urllib.error.HTTPError as e:state=explain(e)
  except GoPlusError as e:state=str(e)
  except Exception as e:state=explain(e)
  with self._lock:
   self.pending.discard(n)
   if n!='GoPlus Labs' and not public and self._values.get(n) is not v:return
   last=self.info.get(n,{}).get('last_ok');self.info[n]={'state':state,'ms':round((time.monotonic()-t)*1000),'last_ok':time.strftime('%Y-%m-%d %H:%M:%S UTC',time.gmtime()) if state=='POŁĄCZONO' else last}
