"""Atomic editing of actual execution configuration."""
from copy import deepcopy
from R56_RULES import validate
from R6_SETTINGS import amount

def update(db,key,kind,value):
    def edit(s):
        x=s['strategies'][key];d=deepcopy(x['definition'])
        if kind=='exit18':
            d['exit']=deepcopy(value)
        elif kind=='risk18':
            expected={'buy','daily_loss_usd','max_positions','max_slippage_pct','max_price_impact_pct'}
            if 'r44_cap_pct' in value and 'r44_cap_pct' in x:
                from R56_RULES import number
                if not number(value['r44_cap_pct'],.01,2):raise ValueError('Limit procentowy R44: 0,01–2')
                x['r44_cap_pct']=value['r44_cap_pct'];expected.add('r44_cap_pct')
            if set(value)!=expected:raise ValueError('Niepełne limity')
            d['execution'].update({k:value[k] for k in ('max_positions','max_slippage_pct','max_price_impact_pct')})
            buy=amount(value['buy']);daily=amount(value['daily_loss_usd'],0)
        else:raise ValueError('Operacja')
        validate(d)
        x['definition']=d
        if kind=='risk18':x.update(buy=buy,daily_loss_usd=daily)
        x['rule_revision']=x.get('rule_revision',0)+1
    db.change(edit)
