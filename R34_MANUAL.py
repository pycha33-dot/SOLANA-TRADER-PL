"""Persistent individual PAPER exit requests; no network or transaction methods."""
import time
def pending(state):
    return any(p.get('r34_close_requested') for x in state['strategies'].values() for p in x['state']['positions'].values())
def request(db,key,value,cancel=False):
    if not isinstance(value,dict) or set(value)!= {'mint','opened'}:raise ValueError('Nieprawidłowa identyfikacja pozycji')
    def change(s):
        if s['stopped']:raise ValueError('STOP – ręczna sprzedaż zatrzymana')
        p=s['strategies'].get(key,{}).get('state',{}).get('positions',{}).get(value['mint'])
        if not p or 'raw_qty' not in p.get('r8',{}) or p['r8']['opened']!=value['opened']:raise ValueError('Pozycja nieaktualna lub bez dokładnej ilości')
        if cancel:p.pop('r34_close_requested',None)
        else:p.setdefault('r34_close_requested',time.time())
    db.change(change)
