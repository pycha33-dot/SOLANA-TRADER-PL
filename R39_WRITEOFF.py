"""Explicit PAPER accounting disposal, never a SELL and never network execution."""
from decimal import Decimal
import datetime,time

def dispose(db,key,value):
    if not isinstance(value,dict) or set(value)!={'mint','opened','raw','basis','confirm'} or value['confirm']!='ODPIS PAPER':
        raise ValueError('Wymagane świadome potwierdzenie odpisu PAPER')
    def apply(s):
        if not s.get('r16') or not s.get('stopped'):
            raise ValueError('Odpis księgowy PAPER wymaga STOP')
        x=s['strategies'].get(key,{})
        positions=x.get('state',{}).get('positions',{})
        p=positions.get(value['mint'])
        if not p:raise ValueError('Pozycja już nie istnieje')
        r=p.get('r8',{})
        basis=Decimal(str(r['basis']))
        if (type(value['raw']) is not str or value['raw']!=str(r['raw_qty']) or
            value['opened']!=r['opened'] or Decimal(str(value['basis']))!=basis or
            type(r['raw_qty']) is not int or r['raw_qty']<=0 or not basis.is_finite() or basis<0):
            raise ValueError('Pozycja zmieniła się — odśwież panel')
        stamp=time.time();mint=value['mint']
        row=dict(strategy=key,day=datetime.datetime.fromtimestamp(stamp,datetime.timezone.utc).date().isoformat(),
                 event=['WRITE_OFF_PAPER',p['symbol'],mint,None,0,float(-basis),'Ręczny odpis PAPER: bez SELL, bez odzyskania gotówki; koszt pozostały rozliczony jako strata księgowa'],
                 observed=stamp,paper=True,market_verified=False,pair=s.get('pool_pins',{}).get(mint),
                 entry_pool=p.get('r33_entry_pool'),entry_price=p.get('entry'),entry_time=r['opened'],
                 discarded_raw=str(r['raw_qty']),discarded_qty=r['qty'],remaining_basis=str(basis))
        s['history'].append(row)
        del positions[mint]
        # Never change cash, never clear seen mint or history.
        from R14_PORTFOLIO import mark
        mark(s,{},stamp,[])
        return row
    return db.change(apply)
