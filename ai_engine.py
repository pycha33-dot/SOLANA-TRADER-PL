"""BOT 6: bounded, deterministic, chronological validated logistic classifier. No network, no trade execution."""
import math

def sigmoid(z):
 z=max(-25.,min(25.,z))
 return 1./(1.+math.exp(-z))

def vector(features):
 if not isinstance(features,list) or len(features)!=7:return None
 try:return [1.]+[max(0.,min(5.,float(v)))/5. for v in features]
 except (ValueError,TypeError):return None

def fit(rows, epochs=35):
 w=[0.]*8
 for _ in range(epochs):
  for x,y in rows:
   err=sigmoid(sum(a*b for a,b in zip(w,x)))-y
   for j in range(8):w[j]-=.055*(err*x[j]+(.003*w[j] if j else 0.))
 return w

def assess(records, cfg):
 # Chronological split, only settled historical examples; never train on future labels.
 ordered=sorted((r for r in records if isinstance(r,dict)),key=lambda r:r.get('at',0))
 rows=[];unique=set()
 for r in ordered:
  x=vector(r.get('features'))
  if x is None:continue
  # A token can occur in shadow and real trades; deduplicate by mint and label window.
  key=(r.get('mint'),int(float(r.get('at',0))//900))
  if key in unique:continue
  unique.add(key)
  rows.append((x,1 if float(r.get('return_pct',0))>=float(cfg.get('ai_target_return_pct',3)) else 0))
 minimum=max(60,int(cfg.get('ai_min_examples',100)))
 if len(rows)<minimum:return {'active':False,'reason':'za malo danych','examples':len(rows)}
 split=int(len(rows)*.8);train,test=rows[:split],rows[split:]
 if len(set(y for _,y in train))<2 or len(set(y for _,y in test))<2:return {'active':False,'reason':'brak obu klas','examples':len(rows)}
 weights=fit(train)
 base=sum(y for _,y in train)/len(train)
 model_loss=sum(-(y*math.log(max(1e-9,sigmoid(sum(a*b for a,b in zip(weights,x)))))+(1-y)*math.log(max(1e-9,1-sigmoid(sum(a*b for a,b in zip(weights,x)))))) for x,y in test)/len(test)
 base_loss=sum(-(y*math.log(base)+(1-y)*math.log(1-base)) for _,y in test)/len(test)
 # A non-improving model remains inactive and cannot influence entry ranking.
 active=model_loss < base_loss-.005
 return {'active':active,'reason':'walidacja OK' if active else 'brak poprawy poza treningiem','examples':len(rows),'validation_loss':round(model_loss,4),'baseline_loss':round(base_loss,4),'weights':weights if active else []}

def probability(model,features):
 x=vector(features)
 if not model.get('active') or x is None:return None
 return sigmoid(sum(a*b for a,b in zip(model['weights'],x)))
