"""Read-only, method-specific provider reliability and partial census telemetry.
Never grants evidence or changes request limits. No credentials in records.
"""
import sqlite3, math
from pathlib import Path
from contextlib import closing

PROVIDERS=('Helius','Alchemy','Chainstack')
METHODS=('getProgramAccounts','getMultipleAccounts','getSignaturesForAddress','getTransaction')
CODES=('RPC_OK','RPC_RATE_LIMIT','RPC_ACCESS_DENIED','RPC_METHOD_UNAVAILABLE','RPC_HISTORY_UNAVAILABLE')
WINDOW=3600

def _connect(home):
    db=sqlite3.connect(Path(home)/'r29_schedule.sqlite3',timeout=2)
    db.execute('CREATE TABLE IF NOT EXISTS r61_rpc_outcomes(provider TEXT,method TEXT,stamp REAL,code TEXT)')
    return db

def remember(home,provider,method,code,now):
    if provider not in PROVIDERS or method not in METHODS:return
    code=code if code in CODES else 'RPC_OTHER_FAILURE'
    with closing(_connect(home)) as db,db:
        db.execute('INSERT INTO r61_rpc_outcomes VALUES(?,?,?,?)',(provider,method,now,code))
        db.execute('DELETE FROM r61_rpc_outcomes WHERE stamp<?',(now-WINDOW,))

def scores(home,now):
    with closing(_connect(home)) as db:
        rows=db.execute('SELECT provider,method,code,COUNT(*) FROM r61_rpc_outcomes WHERE stamp BETWEEN ? AND ? GROUP BY provider,method,code',(now-WINDOW,now)).fetchall()
    results={}
    for p,m,c,n in rows:
        a=results.setdefault((p,m),[0,0]);a[0]+=n;a[1]+=n if c=='RPC_OK' else 0
    return results

def rank(home,choices,kind,now,cursor):
    """Prefer successful methods, periodically explore permitted alternatives.
    No extra calls, no ignored method pause, no different quorum."""
    if not choices:return None
    if len(choices)==1:return choices[0]
    s=scores(home,now)
    def rate(p,m):
        n,ok=s.get((p,m),(0,0))
        return (ok+1)/(n+2)
    def risk(pair):
        if kind=='census':
            point=next(p for p in PROVIDERS if p not in pair)
            return rate(pair[0],'getProgramAccounts')*rate(pair[1],'getProgramAccounts')*rate(point,'getMultipleAccounts')
        method={'signatures':'getSignaturesForAddress','transaction':'getTransaction'}[kind]
        return rate(pair[0],method)*rate(pair[1],method)
    if not s:return choices[0]
    if cursor>0 and cursor%4==0:return choices[(cursor//4)%len(choices)]
    return max(choices,key=risk)

def census_observation(jobs,reads,statuses):
    """Telemetry only: reply shape/count/slot, no claim of completeness."""
    out={}
    for p,(method,_) in jobs.items():
        row={'method':method,'status':statuses.get(p,'NOT_READ')}
        value=reads.get(p)
        if isinstance(value,dict):
            slot=value.get('context',{}).get('slot') if isinstance(value.get('context'),dict) else None
            if type(slot) is int and slot>0:row['slot']=slot
            if isinstance(value.get('value'),list):row['returned_rows']=len(value['value'])
        out[p]=row
    return {'providers':out,'qualified':False,'complete_census_not_inferred':True}

def gate_breakdown(report):
    """Distinguish UNKNOWN/MISSING from measured VETO without changing gate."""
    from collections import defaultdict
    fields=defaultdict(lambda: {'missing_pairs':0,'veto_pairs':0,'fail_pairs':0})
    for row in report.get('last_scanner_rows',[]):
        seen={(d['field'],d['status']) for d in row.get('details',[]) if d.get('status') in ('MISSING','VETO','FAIL')}
        for field,status in seen:fields[field][status.lower()+'_pairs']+=1
    return dict(sorted(fields.items()))
