"""R59 read-only diagnostics and bounded acquisition helpers. No gate bypass."""
import sqlite3,json,time
from pathlib import Path
from contextlib import closing

def load_slots(home,now):
    result={'lp':[],'census':[],'reserve':[]}
    try:
        with closing(sqlite3.connect(Path(home)/'r29_schedule.sqlite3',timeout=2)) as db:
            db.execute('CREATE TABLE IF NOT EXISTS r59_slots(kind TEXT,stamp REAL,body TEXT)')
            for kind,body in db.execute('SELECT kind,body FROM r59_slots WHERE stamp BETWEEN ? AND ? ORDER BY stamp',(now-3600,now)):
                if kind in result:
                    v=json.loads(body)
                    if isinstance(v,dict) and set(v)<={'Helius','Alchemy','Chainstack'} and len(v)>=2 and all(type(s) is int and s>0 for s in v.values()):result[kind].append(v)
    except (sqlite3.Error,OSError,ValueError,TypeError):pass
    return {k:v[-12:] for k,v in result.items()}

def save_slots(home,kind,slots,now):
    if kind not in ('lp','census','reserve') or len(slots)<2 or not set(slots)<={'Helius','Alchemy','Chainstack'} or not all(type(v) is int and v>0 for v in slots.values()):return
    try:
        with closing(sqlite3.connect(Path(home)/'r29_schedule.sqlite3',timeout=2)) as db,db:
            db.execute('CREATE TABLE IF NOT EXISTS r59_slots(kind TEXT,stamp REAL,body TEXT)')
            db.execute('INSERT INTO r59_slots VALUES(?,?,?)',(kind,now,json.dumps(slots,sort_keys=True)))
            db.execute('DELETE FROM r59_slots WHERE stamp<? OR stamp>?',(now-3600,now))
            db.execute('DELETE FROM r59_slots WHERE rowid IN (SELECT rowid FROM r59_slots WHERE kind=? ORDER BY stamp DESC,rowid DESC LIMIT -1 OFFSET 12)',(kind,))
    except (sqlite3.Error,OSError):pass

def route_status(q,now):
    """Report exact next missing condition without turning a quote into a VM proof."""
    from R26_PROOFS import fresh
    a=q.get('provenance',{}).get('effective_wsol',{})
    rt=a.get('route28_diagnostic');b=q.get('_r29_route_bundle')
    if not rt:return {'code':'NO_VM_RESULT'}
    if not q.get('_r28_route_audited') or not b:return {'code':'VM_REPLAY_UNBOUND'}
    if not fresh(b.get('received'),now):return {'code':'VM_REPLAY_EXPIRED'}
    try:
        n=b['amount'];p=q.get('paper_quotes',{}).get('buy',{}).get(str(n))
        out={'code':'VM_REPLAY_NEEDS_QUOTE','slot':b['slot'],'amount_raw':n,'bought_raw':rt['bought_raw'],'back_raw':rt['back_usdc'],'qualified':False}
        if not p:return out
        from R16_PRO import quote_fields
        from R28_ROUTE_HINT import hint
        try:f=quote_fields(p,b['mint'],n,now);h=hint(b['mint'],b['pair'],p,n,now)
        except (ValueError,KeyError,TypeError,ArithmeticError,AttributeError):return dict(out,code='QUOTE_INVALID_OR_ROUTE_UNSUPPORTED')
        if h['bridge']!=b['bridge']:return dict(out,code='QUOTE_BRIDGE_MISMATCH')
        if f['raw_qty']!=rt['bought_raw'] or rt['sold_raw']!=rt['bought_raw']:return dict(out,code='QUOTE_BUY_AMOUNT_MISMATCH',quote_bought_raw=f['raw_qty'])
        if f['back']!=rt['back_usdc']:return dict(out,code='QUOTE_SELL_STATE_MISMATCH',quote_back_raw=f['back'])
        return dict(out,code='VM_AND_QUOTES_MATCH_LP_OWNERSHIP_FEES_REQUIRED')
    except (KeyError,TypeError,ValueError,AttributeError):return {'code':'VM_RECEIPT_INVALID'}

def replay_ready(reserve,now):
    rt=reserve.get('route28_diagnostic')
    return (isinstance(rt,dict) and rt.get('qualified') is False and rt.get('live') is False and rt.get('actual_trades')==0 and rt.get('rollback') is True
            and type(rt.get('bought_raw')) is int and rt['bought_raw']>0 and rt.get('sold_raw')==rt['bought_raw']
            and type(rt.get('in_usdc')) is int and rt['in_usdc']>0 and 0<=now-reserve.get('received',0)<=30)

def closed_stats(values):
    """Gross return on sampled deployed principal, not portfolio ROI."""
    if not values:return {'gross_return_on_deployed_pct':None,'deployed_raw':0,'closed_cycles':0,'qualified':False}
    invested=sum(n for n,v in values);pnl=sum(v for n,v in values)
    return {'gross_return_on_deployed_pct':100*pnl/invested if invested>0 else None,'deployed_raw':invested,'closed_cycles':len(values),'qualified':False}

def dex_inventory(rows):
    """Count unique pools discovered by the existing feeds, not proof of DEX type."""
    from R61_MARKET_SCHEMA import address
    out={'Raydium':set(),'Meteora':set()}
    for row in rows:
        try:
            dex=row.get('dexId','').lower()
            name={'raydium':'Raydium','meteora':'Meteora'}.get(dex)
            if name:out[name].add(address(row['pairAddress']))
        except (ValueError,TypeError,KeyError,AttributeError):continue
    return {k:len(v) for k,v in out.items()}

def receipt(result,received):
    """Fixed numeric evidence summary for diagnostics; never re-admit stale data."""
    rt=result.get('route28_diagnostic')
    if not isinstance(rt,dict):return None
    if not replay_ready(result,received):return None
    vals={k:rt.get(k) for k in ('slot','in_usdc','bought_raw','sold_raw','back_usdc','local_fee_lamports')}
    if any(type(vals[k]) is not int or vals[k]<=0 for k in ('slot','in_usdc','bought_raw','sold_raw','back_usdc')):return None
    if type(vals['local_fee_lamports']) is not int:vals['local_fee_lamports']=None
    return dict(vals,received=received,qualified=False,roundtrip_loss_pct=100*(vals['in_usdc']-vals['back_usdc'])/vals['in_usdc'])
