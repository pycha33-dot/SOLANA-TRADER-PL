"""Persistent method-specific scheduling; no additional calls or PASS claims."""
import sqlite3
from contextlib import closing
from pathlib import Path
from R50_SCHEDULER import PROVIDERS
METHODS={'getProgramAccounts','getMultipleAccounts','getSignaturesForAddress','getTransaction'}
PAUSE={'RPC_ACCESS_DENIED':1800,'RPC_METHOD_UNAVAILABLE':1800,'RPC_HISTORY_UNAVAILABLE':600,'RPC_RATE_LIMIT':120}
def connect(home):
    db=sqlite3.connect(Path(home)/'r29_schedule.sqlite3',timeout=2)
    db.execute('CREATE TABLE IF NOT EXISTS r56_method_pause(provider TEXT,method TEXT,until_ts REAL,code TEXT,PRIMARY KEY(provider,method))')
    return db
def record(home,provider,method,code,now):
    if provider not in PROVIDERS or method not in METHODS:return
    if code not in PAUSE:return
    with closing(connect(home)) as db,db:
        db.execute('INSERT INTO r56_method_pause VALUES (?,?,?,?) ON CONFLICT(provider,method) DO UPDATE SET until_ts=max(until_ts,excluded.until_ts),code=excluded.code',(provider,method,now+PAUSE[code],code))
def paused(home,now):
    with closing(connect(home)) as db,db:
        return {(p,m):(t,c) for p,m,t,c in db.execute('SELECT provider,method,until_ts,code FROM r56_method_pause WHERE until_ts>?',(now,))}
def choose(home,kind,keys,cap,now,slot_history,cursor):
    blocks=paused(home,now)
    if kind=='census':
        from itertools import combinations
        choices=[]
        for pair in combinations(PROVIDERS,2):
            point=next(p for p in PROVIDERS if p not in pair)
            if all(p in keys and cap(p,10)>0 and (p,'getProgramAccounts') not in blocks for p in pair) and point in keys and cap(point,1)>0 and (point,'getMultipleAccounts') not in blocks:
                choices.append(pair)
        # Prefer historically available Helius/Alchemy, rotate if unavailable.
        from R61_ACQUISITION_MAX import rank
        return rank(home,choices,kind,now,cursor)
    method={'lp':'getMultipleAccounts','transaction':'getTransaction','signatures':'getSignaturesForAddress'}[kind]
    available=[p for p in PROVIDERS if p in keys and cap(p,1 if kind=='lp' else 2)>0 and (p,method) not in blocks]
    if len(available)<2:return None
    if kind=='lp' and slot_history is not None:
        from R55_ACQUISITION import provider_pair
        return provider_pair(available,slot_history.samples,cursor)
    # Historical finalized signatures/transactions do not have a live
    # context slot. Select available providers independently of reserve slots.
    from itertools import combinations
    from R61_ACQUISITION_MAX import rank
    if kind=='lp':return tuple(available[:2])
    return rank(home,list(combinations(available,2)),kind,now,cursor)
def summary(home,now):
    return [{'provider':p,'method':m,'seconds':max(0,int(t-now+0.999)),'code':c} for (p,m),(t,c) in sorted(paused(home,now).items())]
