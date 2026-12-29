"""Authenticated Jupiter quota discovery, using only response headers.
No credentials stored: hash of key binds observation in local SQLite.
"""
import hashlib,sqlite3,time
from contextlib import closing
def fingerprint(key):return hashlib.sha256(key.encode()).hexdigest() if isinstance(key,str) and key else ''
def effective(db,now,key=None):
    try:
        row=db.execute('SELECT digest, cap, stamp FROM r36_jupiter WHERE id=1').fetchone()
        if row and 0<=now-row[2]<=86400 and (key is None or fingerprint(key)==row[0]):return min(60,max(0,row[1]))
    except sqlite3.OperationalError:pass
    return 10
def observe(path,key,headers,now=None):
    if path is None or not key:return
    now=time.time() if now is None else now
    try:
        used=int(headers['x-ratelimit-current']);left=int(headers['x-ratelimit-remaining'])
        if used<1 or not 1<=used+left<=100000:return
        cap=min(60,used+left)
    except (ValueError,TypeError,KeyError):return
    with closing(sqlite3.connect(path,timeout=3)) as db,db:
        db.execute('CREATE TABLE IF NOT EXISTS r36_jupiter(id INTEGER PRIMARY KEY,digest TEXT,cap INTEGER,stamp REAL)')
        db.execute('INSERT OR REPLACE INTO r36_jupiter VALUES(1,?,?,?)',(fingerprint(key),cap,now))
        db.execute('CREATE TABLE IF NOT EXISTS r37_jupiter_header(id INTEGER PRIMARY KEY,digest TEXT,used INT,left INT,stamp REAL)')
        db.execute('INSERT OR REPLACE INTO r37_jupiter_header VALUES(1,?,?,?,?)',(fingerprint(key),used,left,now))
    if left<=0:
        from R15_API import pause
        try:
            delay=int(headers['x-ratelimit-reset'])-now
            if not 0<=delay<=60:raise ValueError('reset')
            pause(path,'Jupiter',max(1, __import__('math').ceil(delay)),precise=True)
        except (KeyError,ValueError,TypeError):pause(path,'Jupiter',60)
def pacing(path):
    if path is None:return
    with closing(sqlite3.connect(path,timeout=2)) as db:
        try:t=db.execute("SELECT max(ts) FROM api_attempts WHERE provider='Jupiter'").fetchone()[0]
        except sqlite3.OperationalError:return
    if t is not None:
        delay=1.02-(time.time()-t)
        if 0<delay<=1.02:time.sleep(delay)

def pnl_allowed(home):
    # A new endpoint consumes 30 CU; don't assume that a key is cost-free.
    # User may allocate a fixed number of free calls for this month; no auto-renewal.
    import json,datetime
    now=time.time()
    try:
        cfg=json.loads((home/'R36_BIRDEYE_PNL_FREE.json').read_text(encoding='utf-8'))
        month=datetime.datetime.fromtimestamp(now,datetime.timezone.utc).strftime('%Y-%m')
        if cfg.get('month_utc')!=month or cfg.get('no_paid_overage') is not True:return False
        cap=cfg.get('free_calls')
        if type(cap) is not int or not 1<=cap<=300:return False
        with closing(sqlite3.connect(home/'budget.sqlite3',timeout=1)) as db,db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('CREATE TABLE IF NOT EXISTS r36_pnl_attempts(ts REAL)')
            db.execute('DELETE FROM r36_pnl_attempts WHERE ts<?',(now-32*86400,))
            if db.execute('SELECT count(*) FROM r36_pnl_attempts WHERE ts>?',(now-86400,)).fetchone()[0]>=10:return False
            if db.execute('SELECT count(*) FROM r36_pnl_attempts WHERE ts>?',(now-31*86400,)).fetchone()[0]>=cap:return False
            db.execute('INSERT INTO r36_pnl_attempts VALUES (?)',(now,))
            return True
    except (OSError,ValueError,TypeError,AttributeError,sqlite3.Error):return False

def header_status(path,key,now):
    result={'configured':bool(key),'confirmed':False,'cap':10}
    try:
        with closing(sqlite3.connect(path,timeout=1)) as db:
            result['cap']=effective(db,now,key)
            row=db.execute('SELECT digest,used,left,stamp FROM r37_jupiter_header WHERE id=1').fetchone()
            if key and row and row[0]==fingerprint(key) and 0<=now-row[3]<=86400:
                result.update(confirmed=True,provider_used=row[1],provider_remaining=row[2],provider_cap=row[1]+row[2],observed=row[3],age_sec=int(now-row[3]))
    except (sqlite3.Error,OSError):pass
    return result
