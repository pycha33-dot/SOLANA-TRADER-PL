"""Local append-only reserve evidence, no credentials or endpoint URLs."""
from contextlib import closing
import sqlite3, json, hashlib, time
from pathlib import Path

def persist(home, record):
    payload=json.dumps(record,sort_keys=True,separators=(',',':'),allow_nan=False)
    digest=hashlib.sha256(payload.encode()).hexdigest()
    with closing(sqlite3.connect(Path(home)/'reserve_evidence.sqlite3',timeout=3)) as db, db:
        db.execute('PRAGMA synchronous=FULL')
        db.execute('CREATE TABLE IF NOT EXISTS evidence (digest TEXT PRIMARY KEY, created REAL NOT NULL, payload TEXT NOT NULL)')
        db.execute('INSERT OR IGNORE INTO evidence VALUES (?,?,?)',(digest,time.time(),payload))
        row=db.execute('SELECT payload FROM evidence WHERE digest=?',(digest,)).fetchone()
        if row!=(payload,): raise ValueError('evidence mismatch')
    return digest


def validate_quote(home, q, now):
    """Replay persisted CPMM evidence; local integrity, not external attestation."""
    q.pop('_r27_owner_coverage',None)
    q.pop('_r28_lp',None)
    q.pop('_r28_route_audited',None)
    q.pop('_r29_route_bundle',None)
    try:
        from R19_RESERVE_RPC import reserve_snapshot, reserve_accounts
        a=q['provenance']['effective_wsol']; digest=a['evidence_id']
        path=Path(home)/'reserve_evidence.sqlite3'
        if not path.is_file(): return False
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=2)) as db:
            row=db.execute('SELECT payload FROM evidence WHERE digest=?',(digest,)).fetchone()
        if not row or hashlib.sha256(row[0].encode()).hexdigest()!=digest:return False
        r=json.loads(row[0]); result=r['result']; expected=dict(a);expected.pop('evidence_id')
        if result!=expected or r['pair']!=q['pairAddress'] or r['mint']!=q['baseToken']['address']:return False
        providers=r.get('providers',['Helius','Alchemy']); left=r.get('read_a',r.get('helius')); right=r.get('read_b',r.get('alchemy'))
        if providers not in (['Helius','Alchemy'],['Helius','Chainstack'],['Alchemy','Chainstack']):return False
        if not isinstance(left,list) or not isinstance(right,list):return False
        if type(r['slot']) is not int or r['slot']<=0 or r['slot']!=a['slot'] or left!=right:return False
        if 'structure' in a:
            from R13_PROOFS import structural
            reads=r['extra_reads']
            if set(reads)!=set(a['rpc_slots']) or any(v!=reads[providers[0]] for v in reads.values()):return False
            from R15_PROOF import inspect
            actual=inspect(left[0],r['mint'],reads[providers[0]])
            if actual!=a['structure']:return False
        if 'rpc_slots' in a:
            slots=a['rpc_slots'];reads=r['rpc_reads']
            if set(slots)!=set(reads) or not set(slots)<={'Helius','Alchemy','Chainstack'}:return False
            if [slots[p] for p in providers]!=[r['slot'],r['slot_b']]:return False
            if any(type(v)!=int or v<=0 for v in slots.values()) or max(slots.values())-min(slots.values())>2:return False
            if any(v!=left for v in reads.values()):return False
        if 'clock_reads' in r:
            from R17_CLOCK import chain_time
            stamp=chain_time(a.get('rpc_slots',{}),r['clock_reads'])
            if stamp!=a.get('chain_time'):return False
            if stamp is not None and not 0<=now-stamp<=30:return False
        elif 'chain_time' in a:return False
        if 'slot_b' in r:
            if type(r['slot_b']) is not int or r['slot_b']<=0 or abs(r['slot_b']-r['slot'])>2 or a.get('slot_b')!=r['slot_b'] or a.get('consensus')!='PAPER_BOUNDED_MATCH':return False
        elif 'slot_b' in a:return False
        if 'chainstack' in r and (r['chainstack']!=left or r.get('chainstack_slot')!=r['slot']):return False
        if not 0<=now-result['received']<=30:return False
        pool,x=reserve_snapshot(r['pair'],r['mint'],left)
        if 'structure' in a and pool.get('kind','CPMM')=='CPMM':
            from R19_RESERVE_RPC import account,TOKEN,u64_balance
            vault=account(left[1],TOKEN)
            if u64_balance(vault)>left[1].get('lamports',-1) or any(vault[72:76]+vault[129:133]):return False
        if r['accounts']!=reserve_accounts(r['pair'],pool) or a['source']!=' + '.join(providers)+' / '+pool.get('kind','CPMM'):return False
        valid=pool['vault']==a['vault'] and x>=0 and x/1e9==a['value']==q['evidence']['effective_wsol'] and hashlib.sha256(json.dumps(left,sort_keys=True).encode()).hexdigest()==a['sha256']
        if valid and a.get('route28_diagnostic') and r.get('route28_bundle'):
            try:
                from R28_ROUTE_HINT import digest
                from R28_ROUTE import resolve
                bundle=r['route28_bundle']; rt=a['route28_diagnostic']
                if digest(bundle)!=rt.get('bundle_sha256') or (bundle['pair'],bundle['mint'],bundle['slot'],bundle['received'])!=(r['pair'],r['mint'],r['slot'],a['received']):raise ValueError('route evidence binding')
                route_rows,configs,_,_=resolve(bundle,now)
                if 'costs30' in rt:
                    from R30_ROUTE_COST import calculate
                    if rt['costs30']!=calculate(route_rows,bundle['bridge'],configs[bundle['bridge']],bundle['amount'],rt['back_usdc'],rt['local_fee_lamports']):raise ValueError('route cost mismatch')
                if [route_rows[k] for k in r['accounts']]!=left:raise ValueError('route reserve mismatch')
                q['_r28_route_audited']=True
                if r.get('route29_replay')==rt:q['_r29_route_bundle']=bundle
            except (ValueError,TypeError,KeyError,AttributeError,IndexError):pass
        if valid and 'structure' in a:
            from R12_CONTROL import reserve_ok
            from R28_EVIDENCE import ownership,lp,batch_rows
            if reserve_ok(a,0) and type(a.get("chain_time")) is int and 0<=now-a["chain_time"]<=30:
                rows=dict(zip(r['accounts'],left))
                extras=r['extra_reads'][providers[0]]
                if all(k not in rows or rows[k]==v for k,v in extras.items()):
                    rows.update(extras)
                    try:
                        q['_r28_lp']=lp(left[0],r['mint'],rows)
                    except (ValueError,TypeError,KeyError,AttributeError,IndexError):pass
                    if not a['structure'].get('veto'):
                        try:
                            more=r.get('owner_reads28')
                            if more is not None:
                                if batch_rows(r['mint'],more,a['rpc_slots'])!=more:raise ValueError('owner mismatch')
                                add=more[providers[0]]
                                if any(k in rows and rows[k]!=v for k,v in add.items()):raise ValueError('owner conflict')
                                rows.update(add)
                            q['_r27_owner_coverage']=ownership(r['mint'],left[0],rows)
                        except (ValueError,TypeError,KeyError,AttributeError,IndexError):pass
        return valid
    except Exception:return False

def load_record(home,digest):
    path=Path(home)/'reserve_evidence.sqlite3'
    if not path.is_file() or not isinstance(digest,str) or len(digest)!=64:raise ValueError('proof')
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=2)) as db:
        row=db.execute('SELECT payload FROM evidence WHERE digest=?',(digest,)).fetchone()
    if not row or hashlib.sha256(row[0].encode()).hexdigest()!=digest:raise ValueError('proof digest')
    return json.loads(row[0])
