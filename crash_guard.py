"""Forward-only, conservative PAPER crash-risk screening. No guaranteed prediction."""
import time, math

def _n(x):
 try:
  x=float(x)
  return x if math.isfinite(x) else 0.0
 except (TypeError,ValueError):return 0.0

def features(m):
 liq=max(1.,_n(m.get('liq'))); buys=max(0.,_n(m.get('buys'))); sells=max(0.,_n(m.get('sells')))
 return [min(10.,_n(m.get('vol'))/liq),min(5.,sells/max(1.,buys)),max(-100.,min(1000.,_n(m.get('change')))),math.log10(max(1.,liq)),min(100.,buys+sells)]

def observe(st,c,quotes,metrics):
 if not c.get('crash_guard_enabled',True):return
 now=time.time(); watched=st.setdefault('crash_guard_watch',{}); labels=st.setdefault('crash_guard_examples',[])
 horizon=max(60.,_n(c.get('crash_guard_horizon_minutes',15))*60)
 max_watch=max(100,int(c.get('crash_guard_max_watch',1500)))
 for mint,p in quotes.items():
  m=metrics(p);price=_n(m.get('price'))
  if price<=0:continue
  history=watched.setdefault(mint,[])
  # Only record distinct forward observations, never manufacture a crash from missing quotes.
  if not history or (now-history[-1]['at']>=10 and price!=history[-1]['price']):
   history.append({'at':now,'price':price,'f':features(m)})
  if len(history)>30:del history[:-30]
  for old in history[:-1]:
   if old.get('labelled'):continue
   age=now-old['at']; drawdown=1-price/old['price']
   if 0<age<=horizon and drawdown>=_n(c.get('crash_guard_crash_drop_pct',90))/100:
    labels.append({'f':old['f'],'crash':True,'at':now,'mint':mint,'drop_pct':round(drawdown*100,3)})
    old['labelled']=True
   elif age>=horizon:
    # Label negative examples only after the full observation window.
    labels.append({'f':old['f'],'crash':False,'at':now,'mint':mint})
    old['labelled']=True
  watched[mint]=[x for x in history if now-x['at']<=horizon+120 and not x.get('labelled')]
 for mint in list(watched):
  if not watched[mint]:del watched[mint]
 if len(watched)>max_watch:
  for mint in sorted(watched,key=lambda k:watched[k][-1]['at'])[:len(watched)-max_watch]:del watched[mint]
 max_examples=max(200,int(c.get('crash_guard_max_examples',3000)))
 if len(labels)>max_examples:del labels[:-max_examples]

def assess(st,c,m):
 if not c.get('crash_guard_enabled',True):return 0,0,'wylaczony'
 f=features(m);ratio, seller,change,logliq,trades=f
 score=0
 if _n(m.get('liq'))<3000:score+=35
 elif _n(m.get('liq'))<7500:score+=20
 if ratio>12:score+=25
 elif ratio>7:score+=12
 if seller>1.8:score+=25
 elif seller>1.2:score+=12
 if change>150:score+=25
 elif change>65:score+=15
 if change< -35:score+=35
 elif change< -15:score+=20
 if trades<10:score+=10
 examples=st.get('crash_guard_examples',[])
 # Historical neighbors are labels from earlier observations only.
 neighbors=[]
 for e in examples:
  x=e.get('f')
  if not isinstance(x,list) or len(x)!=5:continue
  dist=abs(f[0]-x[0])/4+abs(f[1]-x[1])/2+abs(f[2]-x[2])/100+abs(f[3]-x[3])/2+abs(f[4]-x[4])/100
  if dist<=1.5:neighbors.append((dist,bool(e.get('crash'))))
 neighbors.sort(key=lambda v:v[0]);neighbors=neighbors[:60]
 minimum=max(8,int(c.get('crash_guard_min_neighbors',15)))
 if len(neighbors)>=minimum:
  crash_rate=sum(v[1] for v in neighbors)/len(neighbors)
  score=max(score,round(100*crash_rate))
 return min(100,int(score)),len(neighbors),'heurystyka + historyczne obserwacje PAPER'
