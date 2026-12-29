"""Scheduling only. No changes to filters, quotas, or transaction permissions."""
def bought_by_all(mint,state):
    active=[x for x in state.get('strategies',{}).values() if x.get('enabled')]
    return bool(active) and all(mint in x.get('state',{}).get('seen',[]) for x in active)

def useful(row,state):
    mint=row['baseToken']['address']
    if any(mint in x.get('state',{}).get('positions',{}) for x in state.get('strategies',{}).values()):
        return True
    return not bought_by_all(mint,state)

def reserve_lane(turn,history_due):
    # At least half the allocated batches remain for fresh reserve proofs.
    # History may use its own turn only; if not due, reuse for reserve.
    if turn%4==0 and history_due:return 'history'
    if turn%4==2:return 'research'
    return 'reserve'

def fair_order(groups,old,retries,served,state):
    # Do not discard existing scanner candidates: put recently served and
    # already bought mints behind fresh ones. Held positions are handled first.
    fresh=lambda m: (bought_by_all(m,state),served.get(m,0))
    return [sorted(g,key=fresh) for g in groups],sorted(old,key=fresh),sorted(retries,key=fresh)

def gecko_discovery_turn(path,now):
    """One attempt per 60 seconds across process restarts; no retry refund."""
    import sqlite3
    with sqlite3.connect(path,timeout=3) as db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('CREATE TABLE IF NOT EXISTS r41_gecko_discovery (id INT PRIMARY KEY, ts REAL NOT NULL)')
        last=db.execute('SELECT ts FROM r41_gecko_discovery WHERE id=1').fetchone()
        if last and now-last[0]<60:return False
        db.execute('INSERT OR REPLACE INTO r41_gecko_discovery VALUES(1,?)',(now,))
        return True
