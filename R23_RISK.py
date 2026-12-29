"""Forward-only local market risk checks. No extra reads; no wallet.
Labels require continuous observations of the *same* pool and mint.
Negative evidence is never inferred from missing observations.
"""
import math
from R61_MARKET_SCHEMA import address
from crash_guard import assess as crash_assess
from ai_engine import vector, fit, sigmoid

def finite(v, lo=0, hi=1e15):
    return type(v) in (float,int) and math.isfinite(v) and lo<=v<=hi

def market_features(q):
    try:
        e=q['evidence']; liq=q['liquidity']['usd']; price=float(q['priceUsd']) if type(q['priceUsd']) in (int,float,str) else 0
        buys,sells,vol,change=e['buys5'],e['sells5'],e['volume5'],q['priceChange']['m5']
        if not (all(finite(v) for v in (buys,sells,vol)) and finite(liq,1) and finite(price,1e-15) and finite(change,-100,1e9)):
            return None
        m=dict(liq=liq,price=price,buys=buys,sells=sells,vol=vol,change=change)
        # Seven bounded features for the existing logistic classifier, no future information.
        f=[min(5,vol/liq),min(5,sells/max(1,buys)),min(5,max(0,(change+100)/100)),
           min(5,math.log10(liq)/2),min(5,(buys+sells)/20),
           min(5,buys/max(1,sells)),min(5,math.log10(max(1,vol))/2)]
        return m,f
    except (ValueError,TypeError,KeyError,OverflowError):return None

def fit_validated(records,cfg):
    """Non-overlapping chronological holdout with disjoint mints.
    Never turn an inactive model into PASS.
    """
    minimum=max(100,int(cfg.get('ai_min_examples',100)))
    unique={(r['mint'],int(r['start']//900)):r for r in records}
    ordered=sorted(unique.values(),key=lambda r:r['end'])
    if len(ordered)<minimum:return dict(active=False,reason='Za mało rozliczonych obserwacji',examples=len(ordered))
    split=int(len(ordered)*.8)
    test=ordered[split:]; boundary=min(r['start'] for r in test)
    test_mints={r['mint'] for r in test}
    train=[r for r in ordered[:split] if r['end']<boundary and r['mint'] not in test_mints]
    if len(train)<60 or len(test)<20:return dict(active=False,reason='Brak niezależnego zbioru walidacji',examples=len(ordered))
    def rows(data):
        return [(vector(r['f']), int(r['return_pct']>=float(cfg.get('ai_target_return_pct',3)))) for r in data]
    tr,te=rows(train),rows(test)
    if len(set(y for _,y in tr))!=2 or len(set(y for _,y in te))!=2:return dict(active=False,reason='Brak obu klas',examples=len(ordered))
    w=fit(tr);base=sum(y for _,y in tr)/len(tr)
    def loss(p,y):
        p=min(1-1e-9,max(1e-9,p))
        return -(y*math.log(p)+(1-y)*math.log(1-p))
    a=sum(loss(sigmoid(sum(i*j for i,j in zip(w,x))),y) for x,y in te)/len(te)
    b=sum(loss(base,y) for _,y in te)/len(te)
    active=a<b-.005
    return dict(active=active,reason='Walidacja chronologiczna OK' if active else 'Brak poprawy względem bazowej częstości',
                examples=len(ordered),train=len(tr),test=len(te),validation_loss=a,baseline_loss=b,
                baseline=base,weights=w if active else [])

def observe(state,quotes,received,now,cfg):
    """Observe each complete capture once. No retroactive labels or market fills."""
    if not finite(received) or not 0<=now-received<=30:return
    book=state.setdefault('r23_risk',dict(watch={},records=[],crash=[],model={},rev=0,model_rev=-1))
    watch,records,crashes=book['watch'],book['records'],book['crash']
    horizon=max(60,int(cfg.get('crash_guard_horizon_minutes',15))*60)
    # A missing window of observations invalidates the outcome. Do not label it safe.
    max_gap=180
    for mint,q in quotes.items():
        mf=market_features(q)
        if not mf:continue
        try:pair=address(q['pairAddress']);address(mint)
        except (ValueError,KeyError,TypeError):continue
        m,f=mf;k=pair+':'+mint; old=watch.get(k)
        if old and received<=old['last']:continue
        if not old or received-old['last']>max_gap:
            old=watch[k]=dict(start=received,last=received,price=m['price'],low=m['price'],f=f,m=m)
        else:
            old['last']=received;old['low']=min(old['low'],m['price'])
            if received-old['start']>=horizon:
                ret=100*(m['price']/old['price']-1)
                drop=100*(1-old['low']/old['price'])
                records.append(dict(mint=mint,pair=pair,start=old['start'],end=received,f=old['f'],return_pct=ret))
                from crash_guard import features
                crashes.append(dict(f=features(old['m']),crash=drop>=float(cfg.get('crash_guard_crash_drop_pct',90)),at=received,mint=mint))
                book['rev']+=1
                watch[k]=dict(start=received,last=received,price=m['price'],low=m['price'],f=f,m=m)
    for k in list(watch):
        if not 0<=received-watch[k]['last']<=max_gap:watch.pop(k)
    max_watch=int(cfg.get('crash_guard_max_watch',1500));max_examples=int(cfg.get('crash_guard_max_examples',3000))
    for k in sorted(watch,key=lambda k:watch[k]['last'])[:-max_watch]:watch.pop(k)
    del records[:-max_examples];del crashes[:-max_examples]
    if book['model_rev']!=book['rev']:
        book['model']=fit_validated(records,cfg);book['model_rev']=book['rev']

def project(state,q,cfg):
    """A local model checks risk only, not LP/ownership/sellability or safety guarantees."""
    mf=market_features(q)
    if not mf:return
    m,f=mf; b=state.get('r23_risk',{}); diag=q.setdefault('r16_diagnostic',{})
    e=q['evidence']
    # Preserve the existing score threshold and minimum neighbor count.
    unique={r['mint']:r for r in b.get('crash',[])}
    score,n,_=crash_assess({'crash_guard_examples':list(unique.values())},cfg,m)
    diag['crash_guard']={'score':score,'neighbors':n}
    if cfg.get('crash_guard_enabled',True):
        if score>=int(cfg.get('crash_guard_block_score',70)):e['crash_guard']=False
        elif n>=max(8,int(cfg.get('crash_guard_min_neighbors',15))):e['crash_guard']=True
    model=b.get('model',{})
    diag['ai']={k:v for k,v in model.items() if k!='weights'}
    if cfg.get('ai_enabled',True) and model.get('active'):
        x=vector(f)
        p=sigmoid(sum(a*z for a,z in zip(model['weights'],x)))
        diag['ai']['probability']=p
        # Independently validated improvement over the training base rate.
        e['ai']=p>model['baseline']
