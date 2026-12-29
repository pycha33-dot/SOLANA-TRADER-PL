import copy,json,sys,subprocess,threading,time,secrets,webbrowser,os,tempfile
from pathlib import Path
from http.server import HTTPServer,BaseHTTPRequestHandler
from R19_CONNECTION import Connections
from R19_ENRICH import Enricher
ROOT=Path(__file__).resolve().parent
class App:
 def __init__(self,home):
  self.home=Path(home);self.home.mkdir(exist_ok=True);
  import R19_CONNECTION
  R19_CONNECTION._ledger=self.home/"budget.sqlite3"
  self.keys=Connections(self.home);self.enricher=Enricher(self.keys,evidence_home=self.home);self.lock=threading.Lock();self.token=secrets.token_urlsafe(32);self.done=threading.Event();self.market=[];self.market_received=None;self.market_cycles=0;self.seen_mints=set();self.new_mints=0;self.cycle_seconds=0;self.error='';self.scan45={'stage':'IDLE','stop_reason':'STARTUP_STOP','last_worker_code':None,'fault_count':0};self.proc=subprocess.Popen([sys.executable,'-X','utf8','-u',str(ROOT/'R5_ENGINE.py'),str(self.home/'paper.sqlite3')],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True,encoding='utf-8');self.call({'op':'state'})
  from R33_QUEUE import Schedule
  self.schedule33=Schedule();self.exit38_lock=threading.Lock();self.exit38_wake=threading.Event();self.exit38_thread=None;self.exit38_epoch=0
  self.ready=threading.Event();self.bg_lock=threading.Lock();self.bg_event=threading.Event();self.latest=None;self.status51={'route_probe':'NOT_ATTEMPTED'};self.status52={'route_probe':'WAITING_CAPTURE','attempts':0,'hints':0,'counts':{}};self.exit_processed=False;self.cycle_closed=False;self.enriched={};self.quotes={};self.bg=threading.Thread(target=self.background,daemon=True);self.bg.start()
 def jupiter_ceiling(self):
  import sqlite3
  from contextlib import closing
  from R36_RATE import effective
  with self.keys._lock:key=self.keys._values.get('Jupiter',{}).get('key','')
  with closing(sqlite3.connect(self.home/'budget.sqlite3',timeout=1)) as db:return effective(db,time.time(),key)
 def call(self,a,expected_epoch=None):
  with self.lock:
   if expected_epoch is not None and expected_epoch!=self.exit38_epoch:return []
   if a['op'] in ('start','stop'):
    self.exit38_epoch+=1
    if a['op']=='start':self.error='';self.scan45.update(stage='WAIT',stop_reason=None)
    else:self.scan45.update(stage='STOP',stop_reason=a.get('_reason45','MANUAL_STOP'))
   self.proc.stdin.write(json.dumps(a)+'\n');self.proc.stdin.flush();r=json.loads(self.proc.stdout.readline())
   if not r['ok']:raise ValueError(r['error'])
   return r['result']
 def stopped(self):
  return self.done.is_set() or self.call({'op':'is_stopped'})
 def publish(self,data,expected=None):
  with self.bg_lock:
   if expected is not None and (not self.latest or self.latest['received_unix']!=expected or self.done.is_set()):return
   now=time.time()
   for pair,item in data.items():
    old=self.enriched.get(pair,{})
    fields=old.get("fields",{}) if old.get("mint")==item["mint"] else {}
    if "reserve_diagnostic" in item["fields"] and "effective_wsol" not in item["fields"]:fields.pop("effective_wsol",None)
    if "effective_wsol" in item["fields"]:fields.pop("reserve_diagnostic",None)
    for k,v in item["fields"].items():
     if k=="reserve_diagnostic" or v.get("received",0)>=fields.get(k,{}).get("received",0):fields[k]=copy.deepcopy(v)
    self.enriched[pair]={"mint":item["mint"],"fields":fields}
   self.enriched={p:{"mint":i["mint"],"fields":{k:v for k,v in i["fields"].items() if k=="reserve_diagnostic" or 0<=now-v.get("received",0)<=30}} for p,i in self.enriched.items()}

   while len(self.enriched)>600:self.enriched.pop(next(iter(self.enriched)))
 def merge_quotes(self,incoming):
  for mint,proofs in incoming.items():
   target=self.quotes.setdefault(mint,{})
   for field,value in proofs.items():
    if field=='buy' and isinstance(value,dict):target.setdefault(field,{}).update(value)
    else:target[field]=value
  from R28_ROUTE_HINT import find
  h=find(incoming,time.time())
  if h:self.enricher.route_hint=h
 def early_buy(self,o,evidence,epoch=None):
  # Called while the same capture is still open; serialize with final commit.
  if not any(v.get('buy') for v in evidence.values()):return
  with self.bg_lock:
   if (epoch is not None and epoch!=self.exit38_epoch) or self.done.is_set() or self.cycle_closed or not self.latest or self.latest['received_unix']!=o['received_unix']:return
   if not 0<=time.time()-o['received_unix']<=28:return
   stage=copy.deepcopy(o)
   stage.update(r28r1_early=True,enrichment=copy.deepcopy(self.enriched),paper_quotes=copy.deepcopy(self.quotes))
   self.call({'op':'consume','value':stage},expected_epoch=epoch)
   self.market=o['pairs'];self.market_received=o['received_unix']
 def exit_pass(self):
  if not self.exit38_lock.acquire(False):return False
  try:
   if self.stopped():return False
   epoch=self.exit38_epoch
   def cancelled():return self.exit38_epoch!=epoch or self.stopped()
   st=self.call({'op':'state'})
   if cancelled():return False
   if not any(x['state']['positions'] for x in st['strategies'].values()):return False
   from R33_QUEUE import remaining
   from R19_POLICY import may_schedule_buy
   from R11_PAPER_QUOTES import collect
   from R22_CYCLE import sell_envelope
   available=lambda:remaining(self.home/'budget.sqlite3')
   with self.keys._lock:keys=dict(self.keys._values)
   if not keys.get('Jupiter',{}).get('key') or not available():return False
   budget=self.schedule33.sell_budget(available(),may_schedule_buy(st),ceiling=self.jupiter_ceiling())
   if not budget:return False
   def commit(m,q):
    if cancelled():return
    env=sell_envelope(self.call({'op':'state'}),{m:q},time.time())
    if env:self.call({'op':'consume','value':env},expected_epoch=epoch)
   collect({'exit_cursor':self.schedule33.exit_cursor},st,keys,self.enricher.fetch,cancelled,'sell',available=available,max_calls=budget,schedule=self.schedule33,on_sell=commit)
   return True
  finally:self.exit38_lock.release()
 def exit_loop(self):
  last=0
  while not self.done.is_set():
   self.exit38_wake.wait(1);self.exit38_wake.clear()
   try:
    self.exit_pass()
    if time.monotonic()-last>=20 and not self.stopped():
     self.call({'op':'sample38'});last=time.monotonic()
   except Exception:
    if not self.done.is_set():self.error='SELL: błąd obsługi kolejki; brak potwierdzonej sprzedaży'
 def background(self):
  from R11_PAPER_QUOTES import collect
  while not self.done.is_set():
   if not self.bg_event.wait(.5):continue
   self.bg_event.clear();o=None
   try:
    if self.stopped():continue
    with self.bg_lock:o=copy.deepcopy(self.latest)
    if not o or not 0<=time.time()-o['received_unix']<=30:continue
    epoch=self.exit38_epoch
    def cancelled():
     if self.exit38_epoch!=epoch or self.stopped():return True
     with self.bg_lock:return not self.latest or self.latest['received_unix']!=o['received_unix']
    st=self.call({'op':'state'})
    with self.keys._lock:keys=dict(self.keys._values)
    held=any(x['state']['positions'] for x in st['strategies'].values())
    from R19_POLICY import may_schedule_buy
    can_buy=may_schedule_buy(st) and not o.get('exit_only')
    from R33_QUEUE import remaining
    available=lambda:remaining(self.home/'budget.sqlite3')
    cycle=self.market_cycles
    o['buy_cursor']=cycle
    if held:
     self.exit_pass()
     with self.bg_lock:
      if self.latest and self.latest['received_unix']==o['received_unix']:
       self.exit_processed=True
       if o.get('exit_only'):self.ready.set()
     st=self.call({'op':'state'})
     can_buy=may_schedule_buy(st) and not o.get('exit_only')
    if o.get('exit_only'):continue
    # Quote once, as soon as the reserve batch completes; slow history/risk
    # providers must not delay the quote until after the consumer deadline.
    attempted=threading.Event();quote_lock=threading.Lock()
    def quote_ready(fields):
     with quote_lock:
      if not can_buy or attempted.is_set() or cancelled() or time.time()-o['received_unix']>22:return
      from R19_POLICY import may_quote_before_rpc
      
      # Request only if already published input metrics qualify; if not,
      # the final collection phase can try without spending extra calls.
      candidate=copy.deepcopy(o)
      # The callback only contains RPC fields. Merge already published fresh
      # metadata so decimals and market hints are available to the same quote.
      with self.bg_lock:candidate['enrichment']=copy.deepcopy(self.enriched);candidate['route_hint54']=copy.deepcopy(h or focus_hint or self.enricher.route_hint)
      ready=any('effective_wsol' in it['fields'] for it in candidate['enrichment'].values()) or any(x.get('enabled') and may_quote_before_rpc(x) for x in st['strategies'].values())
      evidence=collect(candidate,st,keys,self.enricher.fetch,cancelled,'buy',on_attempt=attempted.set,available=available,schedule=self.schedule33) if ready else {}
      with self.bg_lock:
       if epoch==self.exit38_epoch and not self.done.is_set() and self.latest and self.latest['received_unix']==o['received_unix']:self.merge_quotes(evidence)
      self.early_buy(o,evidence,epoch)
    # R52: research before slow enrichment, on the first and then every
    # third capture. No dependency on reserve callbacks/risk/metadata.
    from R50_SCHEDULER import eligible_hint
    from R52_ACQUISITION import probe,pin
    h=None;focus_hint=copy.deepcopy(self.enricher.route_hint);status='NORMAL_CYCLE';probe_error=None;details=[]
    if not can_buy:status='NO_ENTRY_CAPACITY'
    elif held:status='SELL_PRIORITY'
    elif eligible_hint(self.enricher.route_hint,o['pairs'],time.time()):status='HINT_ALREADY_VISIBLE'
    elif cycle%3==0:
     try:h,status=probe(o,st,keys,self.enricher.fetch,cancelled,available,attempted.set,self.schedule33,self.enricher.layout18,on_detail=details.append,prefer_local=cycle%6==0 and cycle>0,allow_unknown=True,on_discovery=lambda identity:pin(self.home/'budget.sqlite3',identity,time.time()))
     except Exception as exc:
      status='PROBE_INTERNAL_ERROR'
      import traceback
      frame=next((f for f in reversed(traceback.extract_tb(exc.__traceback__)) if __import__('os').path.basename(f.filename) in ('R52_ACQUISITION.py','R50_SCHEDULER.py','R61_MARKET_SCHEMA.py','R5_SERVER.py')),None)
      probe_error={'type':type(exc).__name__ if type(exc).__module__=='builtins' else 'InternalError','module':__import__('os').path.basename(frame.filename) if frame else None,'line':frame.lineno if frame else None}
    if not cancelled():
     with self.bg_lock:
      stats=self.status52
      stats['cycle_status']=status;stats['cycle']=cycle
      if status!='NORMAL_CYCLE':stats['route_probe']=status;stats['last_error']=probe_error
      stats['counts'][status]=stats['counts'].get(status,0)+1
      if details:
       stats['route_detail']=details[-1];codes=stats.setdefault('route_detail_counts',{});codes[details[-1]]=codes.get(details[-1],0)+1
      stats['attempts']+=int(attempted.is_set())
      if h:
       stats['hints']+=1;self.enricher.route_hint=h
     if h and not cancelled():
      try:pin(self.home/'budget.sqlite3',h,time.time())
      except (ValueError,OSError,__import__('sqlite3').Error):pass
    # Do not make a provider callback wait on Jupiter. One bounded
    # quote worker per capture; pending requests are coalesced.
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=1) as quote_pool:
     quote_jobs=[];submit_lock=threading.Lock()
     def schedule_quote(fields):
      with submit_lock:
       if attempted.is_set() or any(not f.done() for f in quote_jobs):return
       quote_jobs[:]=[quote_pool.submit(quote_ready,fields)]
     def publish_current(data):
      if cancelled():return
      self.publish(data,o["received_unix"])
      if any("risk_score" in it["fields"] for it in data.values()):schedule_quote(data)
     data=self.enricher.collect(o,st,cancelled,publish_current,schedule_quote)
     if cancelled():continue
     publish_current(data)
    if cancelled():continue
    with self.bg_lock:
     o['enrichment']=copy.deepcopy(self.enriched);o['route_hint54']=copy.deepcopy(h or focus_hint or self.enricher.route_hint)
     latest_quotes=copy.deepcopy(self.quotes)
    # A previously attempted quote must be re-evaluated after LP/risk
    # enrichment, not silently skipped. This uses the same commit guards.
    if attempted.is_set():
     self.early_buy(o,latest_quotes,epoch)
     continue
    with self.keys._lock:keys=dict(self.keys._values)
    if time.time()-o['received_unix']>29:continue
    if cycle%3==1 and time.time()-o['received_unix']<=22:
     quote_ready(o['enrichment'])
     if attempted.is_set():continue
    with quote_lock:
     if not can_buy or attempted.is_set():continue
     quotes=collect(o,st,keys,self.enricher.fetch,cancelled,'buy',on_attempt=attempted.set,available=available,schedule=self.schedule33)
     if not cancelled():
      with self.bg_lock:
       if self.latest and self.latest['received_unix']==o['received_unix']:self.merge_quotes(quotes)
      self.early_buy(o,quotes,epoch)
   except Exception:
    if not self.done.is_set():self.error='Uzupełnianie danych: błąd odczytu'
   finally:
    with self.bg_lock:
     if self.latest and o and self.latest['received_unix']==o['received_unix']:self.ready.set()
 def loop(self):
  while not self.done.wait(.5):
   epoch=None
   try:
    if self.stopped():continue
    epoch=self.exit38_epoch
    self.scan45['stage']='COLLECT'
    for key in ('discovery48','discovery49','worker_error49','worker_line49'):self.scan45.pop(key,None)
    cycle_start=time.monotonic()
    with tempfile.TemporaryFile() as f:
     p=subprocess.Popen([sys.executable,str(ROOT/'R71_ACTIVE_WORKER.py'),str(self.home/'paper.sqlite3'),str(self.home/'budget.sqlite3')],stdout=f,stderr=subprocess.DEVNULL)
     try:
      deadline=time.monotonic()+25
      while p.poll() is None and epoch==self.exit38_epoch and not self.stopped() and time.monotonic()<deadline:time.sleep(.15)
     finally:
      if p.poll() is None:p.kill();p.wait()
     if epoch!=self.exit38_epoch or self.stopped():continue
     o=None
     self.scan45['last_worker_code']=p.returncode
     if p.returncode==75:
      f.seek(0)
      try:self.error=json.loads(f.read(4096)).get('reason','Przerwa odczytu')
      except (ValueError,TypeError,AttributeError):self.error='Przerwa kolektora – niepoprawny raport'
     elif p.returncode:
      import re
      code='WORKER_EXIT_OR_TIMEOUT';line=None
      f.seek(0)
      try:
       failure=json.loads(f.read(4096));candidate=failure.get('worker_error49','')
       if isinstance(candidate,str) and re.fullmatch(r'INTERNAL(?:_AttributeError|_TypeError|_KeyError|_ImportError|_NameError)?|STOP|COOLDOWN_OR_QUOTA|HTTP_[0-9]{3}|TIMEOUT|TRANSPORT|SQLITE|SCHEMA_OR_VALUE|QUOTA',candidate):code=candidate
       v=failure.get('worker_line49');line=v if type(v) is int and 0<v<100000 else None
      except (ValueError,TypeError,AttributeError):pass
      self.scan45.update(worker_error49=code,worker_line49=line)
      self.error='Błąd kolektora: '+code+' • BUY VETO'
     else:
      f.seek(0);raw=f.read(8000001)
      try:
       if len(raw)>8000000:raise ValueError('Limit danych')
       o=json.loads(raw)
       if not isinstance(o,dict) or not isinstance(o.get('pairs'),list) or not isinstance(o.get('received_unix'),(int,float)):raise ValueError('Schemat danych')
      except (ValueError,TypeError):o=None;self.error='Niepoprawny raport kolektora – BUY VETO'
    if o and isinstance(o.get('discovery48'),dict):self.scan45['discovery48']=o['discovery48']
    if o and isinstance(o.get('discovery49'),dict):self.scan45['discovery49']=o['discovery49']
    if o and o.get('reason') in ('Brak kandydatów w tym cyklu','Odczyt par DEX niedostępny'):self.error=o['reason']
    fresh=bool(o and o['pairs'] and 0<=time.time()-o['received_unix']<=30)
    if epoch!=self.exit38_epoch:continue
    if fresh:
     self.call({'op':'market34','value':o},expected_epoch=epoch)
     self.market_received=o['received_unix']
     mints={r['baseToken']['address'] for r in o['pairs'] if isinstance(r,dict) and isinstance(r.get('baseToken'),dict) and isinstance(r['baseToken'].get('address'),str)}
     self.new_mints=len(mints-self.seen_mints);self.seen_mints.update(mints)
    else:self.new_mints=0
    if not fresh:
     if not self.error:self.error='Brak świeżych par w tym cyklu'
     st=self.call({'op':'state'})
     mints=sorted({m for x in st['strategies'].values() for m in x['state']['positions']})
     # Empty market envelope: only real fresh sell quotes may close held positions.
     # No fabricated market pair or entry permission.
     o=dict(source='DexScreener',qualification='UNVERIFIED_RESEARCH_ONLY',received_unix=time.time(),profiles=mints[:300],pairs=[],exit_only=True) if mints else None
    if o:
     self.scan45['stage']='ENRICH'
     with self.bg_lock:
      self.latest=copy.deepcopy(o);self.quotes={};self.exit_processed=False;self.cycle_closed=False;self.ready.clear()
     self.bg_event.set()
     end=min(time.time()+24,o['received_unix']+26)
     while time.time()<end and not self.ready.wait(.15):
      if self.done.is_set():break
     if epoch!=self.exit38_epoch or self.stopped():continue
     with self.bg_lock:
      self.cycle_closed=True;processed=self.exit_processed
      o['enrichment']=copy.deepcopy(self.enriched) if fresh else {};o['paper_quotes']=copy.deepcopy(self.quotes)
      if processed:o['r27_exit_processed']=True
     # The oldest market receipt can expire while enrichment is running.
     # A slow provider must not turn a routine stale capture into engine STOP.
     # Preserve only separately fresh sell quotes for positions already held.
     if not 0<=time.time()-o['received_unix']<=29:
      fresh=False
      self.error='Dane rynku wygasły podczas uzupełniania; BUY VETO'
      from R22_CYCLE import sell_envelope
      o=None if processed else sell_envelope(self.call({'op':'state'}),o.get('paper_quotes',{}),time.time())
     if o and not (processed and o.get('exit_only')):
      # A capture may expire between the deadline check and IPC.
      self.scan45['stage']='DECIDE'
      try:self.call({'op':'consume','value':o},expected_epoch=epoch)
      except ValueError as exc:
       if str(exc)!='stale or invalid capture':raise
       fresh=False;self.error='Dane rynku wygasły podczas decyzji; BUY VETO'
     if fresh:
      self.market=o['pairs'];self.market_received=o['received_unix'];self.error=''
     else:self.market=[]
    self.market_cycles+=1;self.cycle_seconds=round(time.monotonic()-cycle_start,1)
    delay=self.call({'op':'state'})['scanner']['interval']
    with self.lock:
     if epoch!=self.exit38_epoch:continue
     self.scan45['stage']='WAIT'
    if not self.call({'op':'state'})['scanner']['automatic']:self.call({'op':'stop','_reason45':'SINGLE_CYCLE'},expected_epoch=epoch)
    until=cycle_start+delay
    while not self.done.wait(.25) and time.monotonic()<until:
     if self.stopped():break
   except Exception as e:
    if epoch is not None and epoch!=self.exit38_epoch:continue
    # Keep genuine unexpected errors fail-closed. Never export arbitrary
    # exception messages (potential keys/URLs). Ordinary provider failures
    # are handled above and do not stop the scanner.
    stage=self.scan45['stage']
    kind='OFFLINE_IMPORT' if isinstance(e,PermissionError) and str(e)=='R57 OFFLINE STOP' else 'IPC_OR_RUNTIME'
    self.scan45['fault_count']+=1
    self.scan45['last_fault_stage']=stage
    self.error='STOP: '+kind+' ('+stage+')'
    try:self.call({'op':'stop','_reason45':kind},expected_epoch=epoch)
    except Exception:break
 def close(self):
  self.done.set();self.exit38_wake.set();self.bg_event.set();self.call({'op':'stop'});self.bg.join(30);
  if self.exit38_thread:self.exit38_thread.join(30)
  self.proc.stdin.close();self.proc.wait(timeout=10);self.proc.stdout.close()
def server(app):
 class Handler(BaseHTTPRequestHandler):
  def send(self,b,typ='application/json',status=200):
   self.send_response(status);self.send_header('Content-Type',typ);self.send_header('Content-Length',str(len(b)));self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.send_header('Content-Security-Policy',"default-src 'self'; frame-ancestors 'none'; base-uri 'none'");self.end_headers();self.wfile.write(b)
  def valid(self):return self.headers.get('Host')==f'127.0.0.1:{self.server.server_port}'
  def do_GET(self):
   if not self.valid():return self.send(b'{}',status=403)
   files={'/':('R5.html','text/html; charset=utf-8'),'/style.css':('R5.css','text/css'),'/app.js':('R5.js','application/javascript')}
   if self.path not in files:return self.send(b'{}',status=404)
   name,typ=files[self.path];b=(ROOT/name).read_bytes()
   if self.path=='/' and getattr(app,'offline',False):b=b.replace(b'<title>',b'<title>R15 OFFLINE | ').replace(b'R62 MAX ACCELERATION',b'R15 OFFLINE').replace(b'id="start"',b'id="start" disabled')
   self.send(b.replace(b'__TOKEN__',app.token.encode()) if self.path=='/' else b,typ)
  def do_POST(self):
   if not self.valid() or self.headers.get('Origin')!=f'http://127.0.0.1:{self.server.server_port}' or self.headers.get('X-Token')!=app.token or self.path!='/api':return self.send(b'{}',status=403)
   try:
    n=int(self.headers.get('Content-Length','0'))
    if not 0<n<=100000:raise ValueError('Limit')
    a=json.loads(self.rfile.read(n));op=a['op']
    if op=='r12_replay' and getattr(app,'offline',False):
     report=app.call({'op':'r12_replay'})
     return self.send(json.dumps({'ok':True,'result':report}).encode())
    if op in ('observe','start','api_test','api_save','api_remove','close34','cancel34','writeoff39','wallet38_budget') and getattr(app,'offline',False):raise ValueError('R15 offline – sieć i klucze wyłączone')
    if op in ('diagnostic41','diagnostic42','diagnostic43','diagnostic44','diagnostic45','diagnostic46','diagnostic47','diagnostic48','diagnostic49','diagnostic50','diagnostic51','diagnostic52','diagnostic53','diagnostic54','diagnostic55','diagnostic56','diagnostic57','diagnostic58','diagnostic59','diagnostic60','diagnostic61','diagnostic62'):
     if not app.stopped():raise ValueError('Najpierw STOP')
     from R43_DIAGNOSTIC import report
     from R13_DATA import usage
     from R15_API import transport,pauses
     path=app.home/'budget.sqlite3'
     data=report(app.call({'op':'state'}),app.keys.status(),usage(path),transport(path),pauses(path),app.enricher.wallet37.status(),app.enricher.smart36.last.copy(),app.market_cycles,app.new_mints,len(app.seen_mints))
     if op=='diagnostic44':data['version']='R44'
     if op in ('diagnostic45','diagnostic46','diagnostic47','diagnostic48','diagnostic49','diagnostic50','diagnostic51','diagnostic52','diagnostic53','diagnostic54','diagnostic55','diagnostic56','diagnostic57','diagnostic58','diagnostic59','diagnostic60','diagnostic61','diagnostic62'):
      data['version']={'diagnostic45':'R45','diagnostic46':'R46','diagnostic47':'R47','diagnostic48':'R48','diagnostic49':'R49','diagnostic50':'R50','diagnostic51':'R51','diagnostic52':'R52','diagnostic53':'R53','diagnostic54':'R54','diagnostic55':'R55','diagnostic56':'R56','diagnostic57':'R57','diagnostic58':'R58','diagnostic59':'R59','diagnostic60':'R60','diagnostic61':'R61','diagnostic62':'R62'}[op];data['scanner_runtime']=app.scan45.copy();data['first_stage_counts']=app.call({'op':'state'}).get('scanner45_counts',{})
     if op in ('diagnostic46','diagnostic47','diagnostic48','diagnostic49','diagnostic50','diagnostic51','diagnostic52','diagnostic53','diagnostic54','diagnostic55','diagnostic56','diagnostic57','diagnostic58','diagnostic59','diagnostic60','diagnostic61','diagnostic62'):
      wallet=app.enricher.wallet37.status();state=app.call({'op':'state'})
      data['budget_confirmed']=wallet['budget_confirmed'];data['budget_month_utc']=wallet['budget_month_utc'];data['paper46_capital']=state['paper46_capital'];data['strategy_blockers46']=[{k:v for k,v in row.items() if k not in ('name','capacity')} for row in state['blockers46']]
     if op in ('diagnostic47','diagnostic48','diagnostic49','diagnostic50','diagnostic51','diagnostic52','diagnostic53','diagnostic54','diagnostic55','diagnostic56','diagnostic57','diagnostic58','diagnostic59','diagnostic60','diagnostic61','diagnostic62'):
      data['archive_status']['INVALID_ARCHIVE']=wallet['wallets'].get('INVALID_ARCHIVE',0)
      import math
      prices={(r.get('mint'),r.get('pair')):r.get('price') for r in state.get('scanner_rows',[])}
      for r in data['last_scanner_rows']:
       v=prices.get((r['mint'],r['pair']))
       r['price_usd']=v if type(v) in (int,float) and math.isfinite(v) and v>0 else None
     if op in ('diagnostic48','diagnostic49','diagnostic50','diagnostic51','diagnostic52','diagnostic53','diagnostic54','diagnostic55','diagnostic56','diagnostic57','diagnostic58','diagnostic59','diagnostic60','diagnostic61','diagnostic62'):
      from R48_RPC_BUDGET import capacity,RPC
      data['rpc_capacity48']={k:capacity(path,k) for k in RPC}
     if op in ('diagnostic50','diagnostic51','diagnostic52','diagnostic53','diagnostic54','diagnostic55','diagnostic56','diagnostic57','diagnostic58','diagnostic59','diagnostic60','diagnostic61','diagnostic62'):
      data['acquisition50']=app.enricher.status50.copy();data['smart_money_qualification50']=wallet['qualification50']
      if op in ('diagnostic51','diagnostic52','diagnostic53','diagnostic54','diagnostic55','diagnostic56','diagnostic57','diagnostic58','diagnostic59','diagnostic60','diagnostic61','diagnostic62'):data['acquisition51']=app.status51.copy()
      if op in ('diagnostic52','diagnostic53','diagnostic54','diagnostic55','diagnostic56','diagnostic57','diagnostic58','diagnostic59','diagnostic60','diagnostic61','diagnostic62'):data['acquisition52']=copy.deepcopy(app.status52)
      if op in ('diagnostic53','diagnostic54','diagnostic55','diagnostic56','diagnostic57','diagnostic58','diagnostic59','diagnostic60','diagnostic61','diagnostic62'):data['acquisition53']=copy.deepcopy(app.status52)
      if op in ('diagnostic54','diagnostic55','diagnostic56','diagnostic57','diagnostic58','diagnostic59','diagnostic60','diagnostic61','diagnostic62'):data['acquisition54']=copy.deepcopy(app.status52);data['research54']=app.enricher.research29.status54()
      if op in ('diagnostic55','diagnostic56','diagnostic57','diagnostic58','diagnostic59','diagnostic60','diagnostic61','diagnostic62'):data['acquisition55']=copy.deepcopy(app.status52);data['research55']=app.enricher.research29.status55();data['route55']=app.enricher.route55.copy()
      if op in ('diagnostic56','diagnostic57','diagnostic58','diagnostic59','diagnostic60','diagnostic61','diagnostic62'):data['acquisition56']=copy.deepcopy(app.status52);data['research56']=app.enricher.research29.status56();data['route56']=app.enricher.route55.copy()
     if op in ('diagnostic57','diagnostic58','diagnostic59','diagnostic60','diagnostic61','diagnostic62'):
      from R57_EVIDENCE import runtime_status
      data['r57_runtime']=runtime_status();data['r57_history_queue_ttl_sec']=3600
      data['r57_gross_wallet_sample']=(wallet.get('last_sample') or {}).get('gross_closed_sample57')
      if op in ('diagnostic58','diagnostic59','diagnostic60','diagnostic61','diagnostic62'):data['r58_replay']=app.enricher.route55.copy();data['r58_rpc_slots']=app.enricher.research29.slots58.copy()
     if op in ('diagnostic59','diagnostic60','diagnostic61','diagnostic62'):
      data['r59_dex_discovered']=__import__('R59_MAX').dex_inventory(app.market)
      data['r59_slot_samples']={k:len(v) for k,v in app.enricher.research29.slot_samples58.items()}
      data['r59_gross_deployed']=(wallet.get('last_sample') or {}).get('gross_deployed59')
     if op in ('diagnostic60','diagnostic61','diagnostic62'):
      from R60_MAX import blocker_summary
      data['r60_reserve_calibration']={'samples':len(app.enricher.slot_history.samples),'turns':app.enricher.slot_history.turns,'explore':app.enricher.slot_history.explore()}
      data['r60_blockers']=blocker_summary(data)
      if op in ('diagnostic61','diagnostic62'):
       from R61_ACQUISITION_MAX import scores,gate_breakdown
       data['r61_rpc_method_outcomes']=[dict(provider=p,method=m,attempts=v[0],ok=v[1]) for (p,m),v in sorted(scores(app.home,time.time()).items())]
       data['r61_census_observation']=dict(app.enricher.research29.census61)
       data['r61_gate_breakdown']=gate_breakdown(data)
     return self.send(json.dumps({'ok':True,'result':data},allow_nan=False).encode())
    if op=='wallet38_budget':
     if not app.stopped():raise ValueError('Najpierw STOP')
     from R38_DEXCHECK import configure_history
     configure_history(app.home,a.get('value'))
     return self.send(json.dumps({'ok':True,'result':app.enricher.wallet37.status()}).encode())
    if op=='api_test':
     if not app.stopped():raise ValueError('Najpierw STOP. Testy korzystają z limitu skanera.')
     app.keys.schedule(a.get('key'),public=a.get('value')=='public' and a.get('key')=='GoPlus Labs');return self.send(json.dumps({'ok':True,'result':app.keys.status()}).encode())
    if op in ('api_save','api_remove'):
     app.enricher.public_until=0
     r=app.keys.change(op,a.get('key'),a.get('value'));return self.send(json.dumps({'ok':True,'result':r}).encode())
    if op not in ('state','stop','start','balance','add','remove','copy','strategy20','security20','rules20','rules25','policy24','strict42','exit18','risk18','close34','cancel34','writeoff39','review','report','scanner','toggle'):raise ValueError('Operacja niedozwolona')
    a.pop('_reason45',None)
    r=app.call(a)
    if op in ('start','close34','cancel34'):app.exit38_wake.set()
    if op=='stop':
     with app.bg_lock:app.latest=None;app.quotes={};app.enriched={};app.ready.set()
    if op=='state':
     from R13_DATA import usage
     from R14_BRIDGE import available
     r['svm14']=available()
     if getattr(app,'offline',False):
      archive=json.loads((ROOT/'R14_LAB.json').read_text(encoding='utf8'))
      sim=archive['simulation']
      r['lab13']=dict(slot=sim['slot'],qty=sim['sold_raw'],reserve=archive['reserve_raw']/1e9)
     from R15_API import transport,pauses
     r['gp15']=getattr(app.enricher,'gp_mode','BRAK ODCZYTU')
     r['transport15']=transport(app.home/'budget.sqlite3')
     r['pauses15c']=pauses(app.home/'budget.sqlite3')
     r.update(api_usage=usage(app.home/'budget.sqlite3'),provider_errors=app.enricher.issues.copy())
     from R48_RPC_BUDGET import capacity,RPC
     r['rpc_capacity48']={k:capacity(app.home/'budget.sqlite3',k) for k in RPC}
     r['acquisition50']=app.enricher.status50.copy();r['acquisition51']=app.status51.copy();r['acquisition52']=copy.deepcopy(app.status52);r['acquisition53']=copy.deepcopy(app.status52);r['acquisition54']=copy.deepcopy(app.status52);r['research54']=app.enricher.research29.status54();r['acquisition55']=copy.deepcopy(app.status52);r['research55']=app.enricher.research29.status55();r['route55']=app.enricher.route55.copy();r['research56']=app.enricher.research29.status56()
     r['api_usage'].setdefault('Jupiter',[0,app.jupiter_ceiling()])
     r['api_usage']['Jupiter'][1]=app.jupiter_ceiling()
     from R36_RATE import header_status
     with app.keys._lock:jupkey=app.keys._values.get('Jupiter',{}).get('key','')
     r['jupiter37']=header_status(app.home/'budget.sqlite3',jupkey,time.time())
     if app.enricher.wallet37:r['wallet37']=app.enricher.wallet37.status()
     r['gecko40']=app.enricher.smart36.last.copy()
     r['sell38']=app.schedule33.sell_results.copy()
    if op=='state':r.update(api_keys=app.keys.status(),market=app.market,collector_error=app.error,market_received=app.market_received,market_cycles=app.market_cycles,unique_mints=len(app.seen_mints),new_mints=app.new_mints,cycle_seconds=app.cycle_seconds,scanner_runtime45=app.scan45.copy())
    self.send(json.dumps({'ok':True,'result':r},allow_nan=False).encode())
   except Exception as e:self.send(json.dumps({'ok':False,'error':str(e)}).encode(),status=400)
 return HTTPServer(('127.0.0.1',0),Handler)
def main():
 from R7_LOCK import instance
 offline='--offline' in sys.argv
 home=Path.home()/('SOLANA_R13_OFFLINE' if offline else 'SOLANA_R71_ACTIVE');home.mkdir(exist_ok=True)
 with instance(home):
  app=App(home);app.offline=offline;app.call({'op':'stop','_reason45':'STARTUP_STOP'});s=server(app);
  if not offline:
   app.exit38_thread=threading.Thread(target=app.exit_loop,daemon=True);app.exit38_thread.start()
  t=threading.Thread(target=app.done.wait if offline else app.loop,daemon=True);t.start();url=f'http://127.0.0.1:{s.server_port}/';print(url,flush=True);webbrowser.open(url)
  try:s.serve_forever()
  except KeyboardInterrupt:pass
  finally:app.done.set();t.join(30);app.close();s.server_close()
if __name__=='__main__':main()
