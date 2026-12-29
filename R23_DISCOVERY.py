"""One retry of a missing pair in a later scheduled batch.
No extra endpoint, request, provider or limit. Persistent identity only.
"""
import sqlite3
from contextlib import closing
def init(db):
    db.execute('CREATE TABLE IF NOT EXISTS r23_missing(mint TEXT PRIMARY KEY, ts REAL NOT NULL, retried INTEGER NOT NULL)')
def pending(path,now,limit):
    with closing(sqlite3.connect(path,timeout=3)) as db,db:
        init(db);db.execute('DELETE FROM r23_missing WHERE ts<? OR ts>?',(now-900,now))
        return [r[0] for r in db.execute('SELECT mint FROM r23_missing WHERE retried=0 ORDER BY ts,mint LIMIT ?',(limit,))]
def record(path,batch,matched,retrying,now):
    with closing(sqlite3.connect(path,timeout=3)) as db,db:
        init(db)
        for mint in batch:
            if mint in matched:db.execute('DELETE FROM r23_missing WHERE mint=?',(mint,));continue
            if mint in retrying:
                db.execute('UPDATE r23_missing SET retried=1 WHERE mint=?',(mint,))
            else:
                db.execute('INSERT OR IGNORE INTO r23_missing VALUES(?,?,0)',(mint,now))
        db.execute('DELETE FROM r23_missing WHERE mint IN (SELECT mint FROM r23_missing ORDER BY ts DESC LIMIT -1 OFFSET 1200)')
def choose(groups,old,retries,requested,cfg,capacity):
    from R18_DISCOVERY import merge
    if capacity<=0:return []
    out=[]
    def add(items,n):
        count=0
        for mint in items:
            if count>=n or len(out)>=capacity:break
            if mint not in requested and mint not in out:out.append(mint);count+=1
    # Reserve existing slots, not additional API requests.
    if cfg['retry']:add(retries,min(capacity,max(1,cfg['extra'])))
    add(old,min(capacity-len(out),cfg['extra']))
    add(merge(groups,[],300),capacity-len(out))
    return out
