from R6_SETTINGS import DEFAULT,settings,amount
import sys,json
from R7_STATS import stats
from pathlib import Path
from R71_ACTIVE import Active
from R71_R1_MANAGER import duplicate,edit_definition
from R59 import validate,SPEC
from R58 import num,BASE
from R62 import SOURCES
# Persistent offline process; stdin/stdout only.
db=Active(sys.argv[1])
from R16_PRO import migrate,enforce
migrate(db)
from R44_PROFILES import install
install(db)
for line in sys.stdin:
 try:
  a=json.loads(line); op=a['op']; k=a.get('key'); v=a.get('value'); result=None
  if op=='state':
   result=db.read();result['r7_stats']=stats(result);result['scanner']=result.get('scanner',dict(DEFAULT,automatic=True));result['sources']=SOURCES;result['spec']=SPEC;result['base_risk']={k:BASE.get(k,1) for k in ('quick_take_profit_net_pct','stop_loss_pct','trailing_activation_net_pct','trailing_drop_pct','trailing_min_net_profit_pct','max_open_positions','max_new_buys_per_scan')}
   from R46_BALANCE import info
   result['paper46_capital']=info(result)
   from R46_BLOCKERS import summarize
   result['blockers46']=summarize(result)
   for x in result['strategies'].values():
    for p in x['state']['positions'].values():
     if type(p.get('r8',{}).get('raw_qty')) is int:p['r8']['raw_qty39']=str(p['r8']['raw_qty'])
   if 'r23_risk' in result:
    result['r23_risk']={'model':{k:v for k,v in result['r23_risk']['model'].items() if k!='weights'},'observations':len(result['r23_risk']['records']),'watched':len(result['r23_risk']['watch'])}
  elif op=='r12_replay':
   from R12_REPLAY import save
   result=save(Path(sys.argv[1]).parent/'R12_TEST.sqlite3')
  elif op=='is_stopped':result=db.read()['stopped']
  elif op=='stop':db.stop(True)
  elif op=='start':
   def begin(s):
    if 'scanner' not in s:s['scanner']=dict(DEFAULT,automatic=True)
    s['stopped']=False
   db.change(begin)
  elif op=='scanner':
   cfg=settings(v)
   db.change(lambda s:s.update(scanner=cfg,scanner_rows=[],scanner45_counts={}))
  elif op=='balance':db.balance(amount(v,0))
  elif op=='add':
   if not isinstance(v,str) or not 1<=len(v.strip())<=120:raise ValueError('Nazwa strategii')
   result=db.add(v.strip())
   from R20_SETTINGS import initialize
   db.change(lambda s:initialize(s['strategies'][result],result))
  elif op=='remove':db.remove(k)
  elif op=='copy':result=duplicate(db,k,v)
  elif op=='strict42':
   from R20_SETTINGS import strict_all
   strict_all(db)
  elif op in ('strategy20','security20','rules20','rules25','policy24'):
   from R20_SETTINGS import update
   update(db,k,op,v)
  elif op in ('exit18','risk18'):
   from R18_SETTINGS import update
   update(db,k,op,v)
  elif op=='definition':edit_definition(db,k,v)
  elif op=='toggle':
   if v not in ('on','off','only','all_on','all_off'):raise ValueError('Stan strategii')
   def toggle(s):
    if v in ('on','off','only') and k not in s['strategies']:raise ValueError('Strategia')
    for i,x in s['strategies'].items():
     if v in ('only','all_on','all_off') or i==k:
      x['enabled']=v=='all_on' or (v=='only' and i==k) or v=='on'
      if 'definition' in x:x['definition']['enabled']=x['enabled']
   db.change(toggle)
  elif op=='risk':db.risk(k,v)
  elif op=='review':result=db.review(v)
  elif op=='report':result=db.import_report(v['source'],v['mint'],v['path'])
  elif op in ('close34','cancel34'):
   from R34_MANUAL import request
   request(db,k,v,op=='cancel34')
  elif op=='writeoff39':
   from R39_WRITEOFF import dispose
   result=dispose(db,k,v)
  elif op=='market34':
   from R34_MARK import market
   market(db,v)
  elif op=='sample38':
   import time
   from R14_PORTFOLIO import mark
   def sample(s):
    if not s['stopped']:mark(s,{},time.time(),[])
   db.change(sample)
  elif op=='consume':result=db.consume(v)
  elif op=='save':
   if v['profile']!='PRO':raise ValueError('R16: tylko PAPER PRO SECURITY')
   from R19_POLICY import validate_choices
   validate_choices(v['profile'],v['filters']);name=v['name'].strip();buy=amount(v['buy'])
   if not name or type(v['enabled']) is not bool:raise ValueError('Nazwa lub stan')
   def update(s):
    x=s['strategies'][k]
    if x['state']['positions'] and x['profile']!=v['profile']:raise ValueError('Otwarte pozycje')
    x.update(r19_choices=True,daily_loss_usd=amount(v.get('daily_loss_usd',x.get('daily_loss_usd',0)),0),name=name,buy=buy,enabled=v['enabled'],profile=v['profile'],filters=v['filters']);s.setdefault('policy_audit',[]).append(dict(strategy=k,profile=v['profile'],filters=v['filters']))
    if 'definition' in x:x['definition'].update(name=name,enabled=x['enabled'])
   db.change(update)
  else:raise ValueError('Niedozwolona operacja')
  print(json.dumps({'ok':True,'result':result},ensure_ascii=True,allow_nan=False),flush=True)
 except Exception as e:print(json.dumps({'ok':False,'error':str(e)},ensure_ascii=True),flush=True)
db.stop(True)
