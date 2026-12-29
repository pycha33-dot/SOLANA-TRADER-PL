"""Bounded historical diagnostics; observed token transfers are not identity proofs."""
import json,sqlite3
from pathlib import Path
from contextlib import closing
from R61_MARKET_SCHEMA import address
from R19_RESERVE_RPC import TOKEN

def queue(home,now,replace=None,pop=False,visible=None,ack=None,rotate=None):
    with closing(sqlite3.connect(Path(home)/'r29_schedule.sqlite3',timeout=2)) as db,db:
        db.execute('CREATE TABLE IF NOT EXISTS r30_queue (id INTEGER PRIMARY KEY,payload TEXT NOT NULL)')
        db.execute('BEGIN IMMEDIATE')
        row=db.execute('SELECT payload FROM r30_queue WHERE id=1').fetchone()
        jobs=json.loads(row[0]) if row else []
        jobs=[j for j in jobs if 0<=now-j['queued']<=(3600 if j.get('history57') is True else 600)]
        if replace == []:jobs=[]
        elif replace is not None:
            # Keep still-valid unfinished transactions when discovery rotates.
            # Same signature on another pair is a different evidence binding.
            seen={(j.get('pair'),j.get('mint'),j.get('target',j.get('mint')),j['signature']) for j in jobs}
            for j in replace:
                ident=(j.get('pair'),j.get('mint'),j.get('target',j.get('mint')),j['signature'])
                if ident not in seen and len(jobs)<20:
                    jobs.append(j);seen.add(ident)
        if ack is not None:jobs=[j for j in jobs if j!=ack]
        if rotate is not None and rotate in jobs:
            jobs.remove(rotate);jobs.append(rotate)
        first=next((j for j in jobs if visible is None or (j['pair'],j['mint']) in visible),None)
        if pop and first is not None:jobs.remove(first)
        db.execute('INSERT OR REPLACE INTO r30_queue VALUES(1,?)',(json.dumps(jobs,separators=(',',':')),))
        return first

def transfers(msg,meta,keys,pre,post,mint):
    owners={}
    for i in set(pre)|set(post):
        a,b=pre.get(i),post.get(i)
        if a and b and a[0]!=b[0]:continue
        owners[keys[i]]=(a or b)[0]
    instructions=list(msg.get('instructions',[]))
    for group in meta.get('innerInstructions') or []:instructions.extend(group['instructions'])
    if len(instructions)>1000:raise ValueError('instruction budget')
    edges=[];alerts=[]
    for i in instructions:
        if i.get('programId')!=TOKEN or not isinstance(i.get('parsed'),dict):continue
        p=i['parsed'];kind=p.get('type');info=p.get('info',{})
        if kind in ('transfer','transferChecked'):
            src,dst=info.get('source'),info.get('destination')
            if src not in owners or dst not in owners or (kind=='transferChecked' and info.get('mint')!=mint):continue
            qty=info.get('amount') if kind=='transfer' else info.get('tokenAmount',{}).get('amount')
            if isinstance(qty,str) and qty.isdigit() and 0<int(qty)<2**64:
                edges.append(dict(source=owners[src],destination=owners[dst],raw=int(qty)))
        elif kind in ('mintTo','mintToChecked','freezeAccount','setAuthority','burn','burnChecked'):
            if info.get('mint')==mint or info.get('account') in owners:alerts.append(kind)
    return edges[:128],sorted(set(alerts))

def index(home,record,digest):
    """Persist only references to raw independently checked history."""
    with closing(sqlite3.connect(Path(home)/'r29_schedule.sqlite3',timeout=2)) as db,db:
        db.execute('CREATE TABLE IF NOT EXISTS r30_samples(pair TEXT,mint TEXT,sig TEXT,digest TEXT,stamp REAL,PRIMARY KEY(pair,mint,sig))')
        db.execute('INSERT OR REPLACE INTO r30_samples VALUES(?,?,?,?,?)',(record['pair'],record['mint'],record['signature'],digest,record['received']))
        db.execute('DELETE FROM r30_samples WHERE stamp<?',(record['received']-86400,))

def summary(home,pair,mint,now):
    from R19_RESERVE_EVIDENCE import load_record
    from R29_RESEARCH import history_result
    with closing(sqlite3.connect(Path(home)/'r29_schedule.sqlite3',timeout=2)) as db:
        ids=db.execute('SELECT digest FROM r30_samples WHERE pair=? AND mint=? AND stamp BETWEEN ? AND ? ORDER BY stamp DESC LIMIT 20',(pair,mint,now-600,now)).fetchall()
    owners=set();edges=set();alerts=set();count=0
    for (digest,) in ids:
        try:
            r=load_record(home,digest)
            if r['kind']!='transaction' or (r['pair'],r['mint'])!=(pair,mint) or not 0<=now-r['received']<=600:continue
            v=history_result(r,r['received'],home)
            owners.update(v['owner_deltas_raw'])
            edges.update((e['source'],e['destination']) for e in v['observed_transfers'])
            alerts.update(v['observed_alerts']);count+=1
        except (ValueError,TypeError,KeyError,AttributeError,IndexError):continue
    return dict(sampled_transactions=count,observed_owners=len(owners),observed_directed_edges=len(edges),observed_alerts=sorted(alerts),historical=True,complete=False)
