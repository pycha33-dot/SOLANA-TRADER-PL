"""Last-capture diagnostics only, never admission evidence."""
from collections import Counter
def summarize(s):
    out=[]
    rows=[r for r in s.get('scanner_rows',[]) if r.get('eligible')]
    from R19_POLICY import capacity
    for i,(k,x) in enumerate(s.get('strategies',{}).items(),1):
        m=Counter();v=Counter();seen=blocked=0
        for row in rows:
            strategy=next((a for a in row.get('strategies',[]) if a.get('id')==k),None)
            if strategy is None:continue
            seen+=1
            issues=strategy.get('details',[])
            if any(d.get('status') in ('MISSING','VETO','FAIL') for d in issues):blocked+=1
            missing={d.get('field') for d in issues if d.get('status')=='MISSING'}
            veto={d.get('field') for d in issues if d.get('status') in ('VETO','FAIL')}
            m.update(missing);v.update(veto)
        out.append(dict(index=i,name=x.get('name',''),enabled=x.get('enabled') is True,observed=seen,blocked=blocked,
                        missing=dict(m.most_common()),threshold=dict(v.most_common()),capacity=capacity(s,k,x)))
    return out
