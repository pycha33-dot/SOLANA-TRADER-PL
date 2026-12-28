import json,copy,uuid
from pathlib import Path
from R56_RULES import validate,number,OPS
from R58 import BASE,bot
from R59 import defaults

def seed(db):
 def f(s):
  if s.get('r56_seeded'):return
  for d in json.loads(Path(__file__).with_name('R56_STRATEGIES.json').read_text(encoding='utf-8')):
   validate(d)
   if d['id'] not in s['strategies']:
    s['strategies'][d['id']]=dict(name=d['name'],enabled=False,buy=3,profile='STANDARD',filters=defaults('STANDARD'),state=bot.default_state(BASE),definition=d)
  s['r56_seeded']=True
 db.change(f)

def rules_pass(x,q):
 d=x.get('definition')
 if d is None:return True
 validate(d)
 e=q.get('evidence',{}); m={'liquidity_usd':q.get('liquidity',{}).get('usd'),'market_cap_usd':q.get('marketCap'),'change_5m_pct':q.get('priceChange',{}).get('m5')}
 if number(e.get('age_minutes')):m['age_hours']=e['age_minutes']/60
 if number(e.get('buys5')) and number(e.get('sells5')) and e['sells5']>0:m['buy_sell_ratio']=e['buys5']/e['sells5']
 return all(number(m.get(r['field'])) and OPS[r['op']](m[r['field']],r['value']) for r in d['rules'])

def duplicate(db,k,name):
 def f(s):
  x=copy.deepcopy(s['strategies'][k]);x.update(name=name,enabled=False,state=bot.default_state(BASE));n=uuid.uuid4().hex
  if 'definition' in x:x['definition'].update(id=n,name=name,enabled=False)
  s['strategies'][n]=x
  return n
 return db.change(f)

def edit_definition(db,k,d):
 validate(d)
 def f(s):
  x=s['strategies'][k]
  if d['id']!=k:raise ValueError('Id strategii nie może się zmienić')
  new=copy.deepcopy(d);new['enabled']=x['enabled'];new['name']=x['name'];x['definition']=new
  x['rule_revision']=x.get('rule_revision',0)+1
 db.change(f)
