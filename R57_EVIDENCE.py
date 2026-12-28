"""R57: persistent references and bounded, explicitly incomplete attribution."""
import sqlite3,math
from pathlib import Path
from contextlib import closing
from decimal import Decimal
from R61_MARKET_SCHEMA import address

HISTORY_TTL=3600
def _db(home):
    db=sqlite3.connect(Path(home)/'r29_schedule.sqlite3',timeout=2)
    db.execute('CREATE TABLE IF NOT EXISTS r57_proofs(kind TEXT, mint TEXT, pair TEXT, digest TEXT, received REAL, PRIMARY KEY(kind,mint,pair))')
    return db

def remember(home,record,digest):
    kind=record['kind']
    if kind not in ('census','lp'):return
    mint=address(record['mint']);pair='' if kind=='census' else address(record['pair'])
    if len(digest)!=64 or any(c not in '0123456789abcdef' for c in digest):raise ValueError('digest')
    with closing(_db(home)) as db,db:
        db.execute('INSERT INTO r57_proofs VALUES(?,?,?,?,?) ON CONFLICT(kind,mint,pair) DO UPDATE SET digest=excluded.digest,received=excluded.received WHERE excluded.received>=r57_proofs.received',(kind,mint,pair,digest,record['received']))
        db.execute('DELETE FROM r57_proofs WHERE received<?',(record['received']-86400,))

def reference(home,kind,mint,pair,now):
    with closing(_db(home)) as db:
        row=db.execute('SELECT digest,received FROM r57_proofs WHERE kind=? AND mint=? AND pair=?',(kind,mint,'' if kind=='census' else pair)).fetchone()
    if not row or not 0<=now-row[1]<=86400:return None
    return dict(evidence_id=row[0],received=row[1],kind=kind,source='R57 saved evidence')

def attribution(home,mint,owners,birth,slot,stamp,supply,now):
    """Known creation-role holdings and sampled transfer neighbours, not insiders."""
    from R19_RESERVE_EVIDENCE import load_record
    from R29_RESEARCH import history_result
    if not birth or birth['mint']!=mint or birth['slot']>slot or birth['created']>stamp or not supply:return None
    roles={address(x) for x in birth['roles'].values() if x is not None}
    if not roles:return None
    try:
        with closing(sqlite3.connect(Path(home)/'r29_schedule.sqlite3',timeout=2)) as db:
            ids=db.execute('SELECT DISTINCT digest FROM r30_samples WHERE mint=? AND stamp BETWEEN ? AND ? ORDER BY stamp DESC LIMIT 20',(mint,now-86400,now)).fetchall()
    except sqlite3.Error:ids=[]
    neighbours=set();sample_edges=set();count=0
    for (digest,) in ids:
        try:
            r=load_record(home,digest)
            if r['kind']!='transaction' or r['mint']!=mint or not 0<=now-r['received']<=86400:continue
            v=history_result(r,r['received'],home)
            if v['slot']>slot:continue
            for edge in v['observed_transfers']:
                a,b=edge['source'],edge['destination']
                sample_edges.add((a,b))
                if a in roles and b not in roles:neighbours.add(b)
                if b in roles and a not in roles:neighbours.add(a)
            count+=1
        except (ValueError,TypeError,KeyError,AttributeError,IndexError,OSError):continue
    second={b for a,b in sample_edges if a in neighbours}|{a for a,b in sample_edges if b in neighbours}
    second-=roles|neighbours
    direct=sum(owners.get(x,0) for x in roles);near=sum(owners.get(x,0) for x in neighbours)
    return dict(creation_role_addresses=len(roles),creation_role_raw=direct,creation_role_pct=100*direct/supply,
                sampled_neighbours=len(neighbours),sampled_neighbours_raw=near,
                sample_transactions=count,slot=slot,complete=False,qualification=False,
                sampled_second_hop_addresses=len(second),sampled_second_hop_raw=sum(owners.get(x,0) for x in second),
                note='Transfer nie dowodzi wspólnej kontroli; brak pełnego grafu.')

def equity_metrics(points,start,end):
    """Time-weighted ROI/DD for externally reconciled USD observations.
    Does not obtain prices or qualify a wallet. Flow is external net USD
    since prior point, assumed at interval end; timestamps must be daily or finer.
    """
    if not isinstance(points,list) or len(points)<2 or end-start!=30*86400:raise ValueError('window')
    if points[0]['time']!=start or points[-1]['time']!=end:raise ValueError('coverage')
    nav=peak=Decimal(1);dd=Decimal(0);prev=None
    for p in points:
        if p.get('reconciled') is not True:raise ValueError('unreconciled')
        if type(p['time']) is not int:raise ValueError('time')
        equity=Decimal(str(p['equity_usd']));flow=Decimal(str(p['external_flow_usd']))
        if not equity.is_finite() or not flow.is_finite() or equity<=0:raise ValueError('equity')
        if prev is None:
            if flow:raise ValueError('opening flow')
        else:
            if not 0<p['time']-prev[0]<=86400 or equity-flow<=0:raise ValueError('gap or flow')
            nav*= (equity-flow)/prev[1];peak=max(peak,nav);dd=max(dd,1-nav/peak)
        prev=(p['time'],equity)
    return dict(sample_roi_pct=str((nav-1)*100),sample_drawdown_pct=str(dd*100),qualified=False,method='daily-or-finer TWR, end-of-period flows; sample only')

def runtime_status():
    import importlib.util
    from importlib.metadata import version,PackageNotFoundError
    try:
        if importlib.util.find_spec('solders') is None:return 'ROUTE_SOLDERS_MISSING'
        if version('solders')!='0.29.0':return 'ROUTE_SOLDERS_VERSION_UNREVIEWED'
        from R14_BRIDGE import available
        return 'ROUTE_RUNTIME_READY' if available() else 'ROUTE_ZSTD_MISSING'
    except (ImportError,ValueError,PackageNotFoundError,AttributeError):return 'ROUTE_RUNTIME_UNVERIFIED'
