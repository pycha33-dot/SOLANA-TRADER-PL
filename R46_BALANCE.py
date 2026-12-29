"""Rebase virtual starting capital without rewriting a single trade."""
from decimal import Decimal
import time
from R8_EXEC import money
from R6_SETTINGS import amount

def realized(s):
    return sum((Decimal(str(r['event'][5])) for r in s['history']
                if r['event'][0].startswith('SELL') or r['event'][0]=='WRITE_OFF_PAPER'),Decimal(0))

def capital(s):
    basis=sum((Decimal(str(p['r8']['basis'])) for x in s['strategies'].values()
               for p in x['state']['positions'].values()),Decimal(0))
    return money(Decimal(str(s['cash']))+basis-realized(s))

def info(s):
    try:
        cap=capital(s)
        return {'initial_usd':float(cap),'realized_usd':float(realized(s)),
                'can_change':s.get('r16') is True and s['stopped'] and not any(x['state']['positions'] for x in s['strategies'].values()),
                'changes':len(s.get('paper46_capital_changes',[]))}
    except (KeyError,ValueError,TypeError,ArithmeticError):
        return {'initial_usd':None,'can_change':False,'changes':0}

def change(db,value):
    target=Decimal(str(amount(value,0)))
    def apply(s):
        if not s.get('r16') or not s['stopped']:raise ValueError('Zmiana kapitału PAPER wymaga STOP')
        if any(x['state']['positions'] for x in s['strategies'].values()):raise ValueError('Najpierw rozlicz wszystkie otwarte pozycje PAPER')
        old=capital(s); pnl=money(realized(s)); before=money(s['cash']); after=money(target+pnl)
        if not 0<=after<=Decimal('1000000000'):raise ValueError('Kapitał po uwzględnieniu P/L poza dopuszczalnym zakresem')
        if old==target:return
        s['cash']=float(after)
        s.setdefault('paper46_capital_changes',[]).append(dict(utc=time.time(),old_initial=str(old),new_initial=str(target),cash_before=str(before),cash_after=str(after),realized=str(pnl)))
        from R14_PORTFOLIO import mark
        mark(s,{},time.time(),[])
    return db.change(apply)
