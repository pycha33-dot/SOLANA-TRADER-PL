"""Conservative proof of a canonical Pump -> PumpSwap migration event.
Not a proof of LP lock duration, support, or current liquidity.
Uses an already verified two-provider finalized transaction.
"""
import hashlib
from R19_R11_PDA import pda
from R19_RESERVE_RPC import un58
from R19_RESERVE import WSOL,ALPHABET
from R19_PUMPSWAP import PROGRAM
PUMP='6EF8rrecthR5Dkzon8Nwu78hRvfCKubJ14M5uBEwF6P'
def decode(v):
    if not isinstance(v,str) or not 1<=len(v)<=2048:raise ValueError('data')
    n=0
    for ch in v:n=58*n+ALPHABET.index(ch)
    return bytes(len(v)-len(v.lstrip('1')))+n.to_bytes((n.bit_length()+7)//8,'big')
def disc(s):return hashlib.sha256(('global:'+s).encode()).digest()[:8]
def canonical(mint):
    authority=pda([b'pool-authority',un58(mint)],PUMP)[0]
    pair=pda([b'pool',bytes(2),un58(authority),un58(mint),un58(WSOL)],PROGRAM)[0]
    return authority,pair
def verify(record):
    try:
        if record['kind']!='transaction':return None
        a,b=(record['reads'][p] for p in ('Helius','Alchemy'))
        if a!=b:return None
        tx=a['transaction'];meta=a['meta'];msg=tx['message']
        if meta['err'] is not None or tx['signatures'][0]!=record['signature'] or a['slot']!=record['slot'] or a['blockTime']!=record['block_time']:return None
        mint=record['mint'];pair=record['pair'];auth,expected=canonical(mint)
        if pair!=expected:return None
        keys=[x['pubkey'] if isinstance(x,dict) else x for x in msg['accountKeys']]
        idx=keys.index(pair)
        # migrate is idempotent: a later no-op must NOT reset migration age.
        if meta['preBalances'][idx]!=0 or not meta['postBalances'][idx]>0:return None
        for i,ix in enumerate(msg['instructions']):
            if ix.get('programId')!=PUMP or decode(ix.get('data'))[:8]!=disc('migrate') or not {pair,mint,auth}<=set(ix.get('accounts',[])):continue
            for group in meta['innerInstructions']:
                if group['index']!=i:continue
                for cpi in group['instructions']:
                    if cpi.get('programId')!=PROGRAM:continue
                    data=decode(cpi.get('data'))
                    if data[:10]!=disc('create_pool')+bytes(2) or not {pair,mint,auth,WSOL}<=set(cpi.get('accounts',[])):continue
                    return dict(mint=mint,pair=pair,signature=record['signature'],slot=a['slot'],block_time=a['blockTime'],source='Helius + Alchemy / Pump migrate')
    except (ValueError,TypeError,KeyError,AttributeError,IndexError):return None
    return None

def index(home,record,digest,event):
    if event is None:return
    import sqlite3
    from contextlib import closing
    with closing(sqlite3.connect(home/'r29_schedule.sqlite3',timeout=2)) as db,db:
        db.execute('CREATE TABLE IF NOT EXISTS r37_migration(pair TEXT,mint TEXT,digest TEXT,stamp REAL,PRIMARY KEY(pair,mint,digest))')
        db.execute('INSERT OR IGNORE INTO r37_migration VALUES (?,?,?,?)',(record['pair'],record['mint'],digest,record['received']))
        db.execute('DELETE FROM r37_migration WHERE rowid IN (SELECT rowid FROM r37_migration ORDER BY stamp DESC LIMIT -1 OFFSET 2000)')
def replay(home,q,now):
    import sqlite3
    from contextlib import closing
    from R19_RESERVE_EVIDENCE import load_record
    from R29_RESEARCH import history_result
    from R12_CONTROL import reserve_ok
    pair=q['pairAddress'];mint=q['baseToken']['address'];a=q.get('provenance',{}).get('effective_wsol',{})
    if not reserve_ok(a,0) or not 0<=now-a.get('received',0)<=30 or not a.get('source','').endswith(' / PumpSwap'):return None
    with closing(sqlite3.connect(home/'r29_schedule.sqlite3',timeout=1)) as db:
        ids=db.execute('SELECT digest FROM r37_migration WHERE pair=? AND mint=? LIMIT 5',(pair,mint)).fetchall()
    if not ids or len(ids)>=5:return None
    events=[]
    for (digest,) in ids:
        r=load_record(home,digest)
        if (r['pair'],r['mint'])!=(pair,mint) or not 0<r['block_time']<=r['received']<=now:return None
        e=history_result(r,r['received'],home).get('migration')
        if not e or e['slot']>a['slot']:return None
        events.append(e)
    if any(e!=events[0] for e in events):return None
    # Current identity comes from replayed pool reserve; event time remains original.
    return dict(events[0],received=a['received'])
