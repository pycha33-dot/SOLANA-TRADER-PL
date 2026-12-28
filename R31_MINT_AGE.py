"""Historical creation evidence; positive only for a verified current legacy SPL mint."""
import sqlite3
from pathlib import Path
from contextlib import closing
from R19_RESERVE_RPC import TOKEN
from R12_CONTROL import reserve_ok
from R61_MARKET_SCHEMA import address

SYSTEM='11111111111111111111111111111111'

def creation(msg,meta,mint,slot,stamp):
    """Recognize a successful atomic System CreateAccount + legacy InitializeMint.
    No inference from account first seen, pair age, or Jupiter report.
    CPI ordering is reconstructed from the inner instruction index.
    """
    top=msg.get('instructions',[])
    groups=meta.get('innerInstructions')
    if not isinstance(top,list) or len(top)>1000 or not isinstance(groups,list):return None
    inner={}
    for g in groups:
        i=g['index']
        if type(i) is not int or not 0<=i<len(top) or i in inner:return None
        inner[i]=g['instructions']
    ins=[j for i,x in enumerate(top) for j in [x,*inner.get(i,[])]]
    if len(ins)>1000:return None
    created=[];initialized=[]
    for i,x in enumerate(ins):
        p=x.get('parsed')
        if not isinstance(p,dict):continue
        info=p.get('info',{})
        if x.get('programId')==SYSTEM and p.get('type')=='createAccount' and info.get('newAccount')==mint:
            if info.get('owner')!=TOKEN or type(info.get('space')) is not int or info['space']!=82:return None
            if type(info.get('lamports')) is not int or info['lamports']<=0:return None
            created.append((i,address(info['source'])))
        if x.get('programId')==TOKEN and p.get('type') in ('initializeMint','initializeMint2') and info.get('mint')==mint:
            d=info.get('decimals')
            if type(d) is not int or not 0<=d<=18:return None
            authority=address(info['mintAuthority'])
            freeze=address(info['freezeAuthority']) if info.get('freezeAuthority') is not None else None
            initialized.append((i,d,authority,freeze))
    if len(created)!=1 or len(initialized)!=1 or created[0][0]>=initialized[0][0]:return None
    return dict(mint=mint,slot=slot,created=stamp,decimals=initialized[0][1],roles=dict(creation_funder=created[0][1],initial_mint_authority=initialized[0][2],initial_freeze_authority=initialized[0][3]))

def index(home,r,digest,birth):
    if not birth:return
    with closing(sqlite3.connect(Path(home)/'r29_schedule.sqlite3',timeout=2)) as db,db:
        db.execute('CREATE TABLE IF NOT EXISTS r31_birth (mint TEXT,digest TEXT,stamp REAL,PRIMARY KEY(mint,digest))')
        db.execute('INSERT OR IGNORE INTO r31_birth VALUES(?,?,?)',(r['mint'],digest,r['received']))
        db.execute('DELETE FROM r31_birth WHERE rowid IN (SELECT rowid FROM r31_birth ORDER BY stamp DESC,rowid DESC LIMIT -1 OFFSET 2000)')

def replay(home,mint,now):
    from R19_RESERVE_EVIDENCE import load_record
    from R29_RESEARCH import history_result
    with closing(sqlite3.connect(Path(home)/'r29_schedule.sqlite3',timeout=2)) as db:
        ids=db.execute('SELECT digest FROM r31_birth WHERE mint=? LIMIT 5',(mint,)).fetchall()
    if not ids or len(ids)>=5:return None
    found=[]
    for (digest,) in ids:
        r=load_record(home,digest)
        if r['kind']!='transaction' or r['mint']!=mint or r.get('target')!=mint or not 0<r['block_time']<=r['received']<=now:return None
        result=history_result(r,r['received'],home)['birth']
        if result is None:return None
        found.append(dict(result,signature=r['signature']))
    if any(v!=found[0] for v in found):return None
    return found[0]

def bind(q,now):
    # The caller runs this only after replay of current reserve accounts.
    b=q.get('_r31_birth')
    a=q.get('provenance',{}).get('effective_wsol',{})
    m=a.get('structure',{}).get('mint',{})
    slot=a.get('slot');stamp=a.get('chain_time')
    if not b or not reserve_ok(a,0) or not 0<=now-a.get('received',0)<=30 or m.get('token2022') is not False or m.get('decimals')!=b['decimals']:return None
    if type(slot) is not int or type(stamp) is not int or not 0<b['slot']<=slot or not 0<b['created']<=stamp<=now or now-stamp>30:return None
    return dict(b,observed=min(stamp,a['received']),source='Helius + Alchemy / history; current SPL verified')

def cursor(home,mint,now,update=None):
    """At most five pages per 3600s window; preserve cursor between windows; not proof."""
    with closing(sqlite3.connect(Path(home)/'r29_schedule.sqlite3',timeout=2)) as db,db:
        db.execute('CREATE TABLE IF NOT EXISTS r31_cursor(mint TEXT PRIMARY KEY,first REAL,pages INTEGER,before TEXT)')
        db.execute('BEGIN IMMEDIATE')
        db.execute('DELETE FROM r31_cursor WHERE first<? OR first>?',(now-30*86400,now))
        # Reset only the hourly allowance, not the previously verified cursor.
        db.execute('UPDATE r31_cursor SET first=?,pages=0 WHERE first<?',(now,now-3600))
        row=db.execute('SELECT first,pages,before FROM r31_cursor WHERE mint=?',(mint,)).fetchone()
        first,pages,before=row or (now,0,None)
        if update is not None:
            # Empty string marks no further common page; no invented completion.
            if pages<5:
                db.execute('INSERT OR REPLACE INTO r31_cursor VALUES(?,?,?,?)',(mint,first,pages+1,update))
            return None
        return (pages<5 and before!='',before)

def choose(home,rows,now):
    with closing(sqlite3.connect(Path(home)/'r29_schedule.sqlite3',timeout=2)) as db,db:
        db.execute('CREATE TABLE IF NOT EXISTS r31_birth (mint TEXT,digest TEXT,stamp REAL,PRIMARY KEY(mint,digest))')
        db.execute('CREATE TABLE IF NOT EXISTS r31_cursor(mint TEXT PRIMARY KEY,first REAL,pages INTEGER,before TEXT)')
        db.execute('DELETE FROM r31_cursor WHERE first<? OR first>?',(now-30*86400,now))
        # Reset only the hourly allowance, not the previously verified cursor.
        db.execute('UPDATE r31_cursor SET first=?,pages=0 WHERE first<?',(now,now-3600))
        states={m:(p,b) for m,p,b in db.execute('SELECT mint,pages,before FROM r31_cursor')}
        births={m for (m,) in db.execute('SELECT DISTINCT mint FROM r31_birth')}
    choices=[]
    for row in rows:
        mint=row['baseToken']['address']
        if mint in births:continue
        pages,before=states.get(mint,(0,None))
        if pages<5 and before!='':choices.append((before is None,row))
    return min(choices,key=lambda item:item[0])[1] if choices else None

def page_progress(left,right,before):
    """Advance only across identical, ordered finalized pages.
    None = retry current page, '' = identical exhausted page.
    Failed transactions may be skipped, never interpreted as creation.
    """
    from R29_RESEARCH import signature_rows
    if left==right==[]:return ''
    try:
        a,b=signature_rows(left),signature_rows(right)
        if list(a.items())!=list(b.items()):return None
        slots=[v[0] for v in a.values()]
        if any(x<y for x,y in zip(slots,slots[1:])) or before in a:return None
        return next(reversed(a)) if len(a)==20 else ''
    except (ValueError,TypeError,KeyError,AttributeError):return None
