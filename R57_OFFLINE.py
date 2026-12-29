"""Offline integration of the original 6.6.31 step engine; no market release."""
import sys

def guard(event,args):
    if event.startswith(('socket.','subprocess.')) or event in ('os.system','os.spawn','os.exec','os.posix_spawn'):
        raise PermissionError('R57 OFFLINE STOP')
sys.addaudithook(guard)
import bot, R54_GATES, json, sqlite3, pathlib, math, argparse
ROOT=pathlib.Path(__file__).resolve().parent

def veto(mint,usd):
    return False,'R54: brak kwalifikacji insiderow, LP i stanowej symulacji'

def cycle(db,quotes):
    c=json.loads((ROOT/'config.json').read_text())
    c.update(execution_mode='PAPER',require_swap_risk_gate=True,paper_auto_release_enabled=False,profit_stale_quote_exit_enabled=False,paper_unpriced_quarantine_enabled=False,paper_stale_isolation_enabled=False)
    if not math.isfinite(float(c['initial_cash_usd'])) or float(c['initial_cash_usd'])<=0: raise ValueError('saldo')
    db.execute('BEGIN IMMEDIATE')
    try:
        row=db.execute('SELECT state FROM wallet WHERE id=1').fetchone()
        st=json.loads(row[0]) if row else bot.default_state(c)
        if st['positions']: raise ValueError('STOP: brak kwalifikacji sprzedazy')
        events,n=bot.step(st,c,quotes,risk_checker=veto)
        if events or st['positions']: raise ValueError('STOP: unexpected trade')
        db.execute('INSERT OR REPLACE INTO wallet VALUES(1,?)',(json.dumps(st,allow_nan=False),))
        db.commit(); return {'cash_usd':st['cash'],'positions':0,'decision':'VETO','eligible':n,'events':events}
    except BaseException:
        db.rollback();raise

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--test',action='store_true');a=ap.parse_args()
    db=sqlite3.connect(':memory:' if a.test else ROOT/'r57_wallet.sqlite3')
    db.execute('CREATE TABLE IF NOT EXISTS wallet(id INTEGER PRIMARY KEY,state TEXT NOT NULL)');db.commit()
    result=cycle(db,{})
    assert result['decision']=='VETO' and result['positions']==0
    assert cycle(db,{})['cash_usd']==result['cash_usd']
    print(json.dumps(result));print('R57 OFFLINE EMPTY CYCLE PASS; MARKET BLOCKED')
if __name__=='__main__':main()
