"""Offline replay candidate; STANDARD is an estimate, PRO remains fail closed."""
import R57_OFFLINE  # installs offline audit guard before engine import
import bot,json,sqlite3,math,uuid,time
from pathlib import Path
ROOT=Path(__file__).parent
BASE=json.loads((ROOT/'original_config.json').read_text(encoding='utf-8'))
BASE.update(require_swap_risk_gate=True,paper_auto_release_enabled=False,profit_stale_quote_exit_enabled=False,paper_unpriced_quarantine_enabled=False,paper_stale_isolation_enabled=False,broad_main_enabled=False,shadow_main_enabled=False)
def num(x,lo,hi):
 x=float(x)
 if not math.isfinite(x) or not lo<=x<=hi: raise ValueError('Nieprawidlowa wartosc')
 return x
class Engine:
 def __init__(self,path,initial=50):
  self.db=sqlite3.connect(path,isolation_level=None); self.db.execute('CREATE TABLE IF NOT EXISTS state(id INTEGER PRIMARY KEY, data TEXT NOT NULL)'); self.db.execute('INSERT OR IGNORE INTO state VALUES(1,?)',(json.dumps(dict(cash=num(initial,0,1e9),strategies={},mode='STANDARD',history=[],seen=[],stopped=True)),)); self.stop(True)
 def read(self): return json.loads(self.db.execute('SELECT data FROM state WHERE id=1').fetchone()[0])
 def change(self,fn):
  self.db.execute('BEGIN IMMEDIATE')
  try:
   s=self.read(); result=fn(s); self.db.execute('UPDATE state SET data=? WHERE id=1',(json.dumps(s,allow_nan=False),));self.db.commit();return result
  except BaseException:self.db.rollback();raise
 def stop(self,value=True): self.change(lambda s:s.update(stopped=bool(value)))
 def mode(self,value):
  if value not in ('STANDARD','PRO'):raise ValueError('mode')
  def f(s):
   if any(x['state']['positions'] for x in s['strategies'].values()):raise ValueError('Najpierw rozlicz pozycje')
   s.update(mode=value,stopped=True)
  self.change(f)
 def add(self,name):
  if not name.strip():raise ValueError('nazwa')
  k=uuid.uuid4().hex; self.change(lambda s:s['strategies'].update({k:dict(name=name,enabled=False,liq=50,ins=5,buy=3,state=bot.default_state(BASE))}));return k
 def edit(self,k,name,enabled,liq,ins,buy):
  if not name.strip():raise ValueError('nazwa')
  self.change(lambda s:s['strategies'][k].update(name=name,enabled=bool(enabled),liq=num(liq,0.000001,1e12),ins=num(ins,0,100),buy=num(buy,0.01,1e9)))
 def remove(self,k):
  def f(s):
   if s['strategies'][k]['state']['positions']:raise ValueError('Otwarte pozycje')
   del s['strategies'][k]
  self.change(f)
 def tick(self,event,quotes):
  def f(s):
   if s['stopped'] or s['mode']=='PRO' or event in s['seen']:return []
   out=[]
   for k,x in s['strategies'].items():
    st=x['state'];st['cash']=s['cash']; c=dict(BASE,buy_usd=x['buy']);
    def gate(m,u):
     q=quotes[m]; l=q.get('effective_wsol'); i=q.get('insider_pct');
     try:
      if l is not None and num(l,0,1e12)<x['liq']:return False,'liquidity'
      if i is not None and num(i,0,100)>x['ins']:return False,'insiders'
     except ValueError:return False,'invalid'
     return x['enabled'],'STANDARD estimate; unknown evidence not qualified'
    ev,_=bot.step(st,c,quotes,risk_checker=gate);s['cash']=st['cash'];out.extend([dict(strategy=k,mode=s['mode'],event=e) for e in ev])
   s['history'].extend(out);s['seen'].append(event);return out
  return self.change(f)
