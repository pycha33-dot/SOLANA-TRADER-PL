"""Additive, one-time PAPER strategy migration; no fund movement or network."""
import copy,json
from pathlib import Path
from R56_RULES import validate
from R20_FILTERS import defaults
def install(db):
    # Only the offline IPC engine needs R58. The active server imports
    # size_ok, and must never install the process-wide R57 offline hook.
    from R58 import bot, BASE
    defs=json.loads(Path(__file__).with_name('R44_STRATEGIES.json').read_text(encoding='utf-8'))
    def edit(s):
        if s.get('r44_profiles_installed'):return
        if s.get('stopped') is not True:raise ValueError('STOP required')
        for d in defs:
            validate(d)
            if d['id'] in s['strategies']:continue
            s['strategies'][d['id']]=dict(name=d['name'],enabled=False,buy=.5,daily_loss_usd=1.,profile='PRO',filters=defaults('PRO'),state=bot.default_state(BASE),definition=copy.deepcopy(d),r19_choices=True,r24_rules_enabled=True,r25_rules_off=[],r44_cap_pct=2)
        s['r44_profiles_installed']=True
    db.change(edit)

def size_ok(s,x):
    from decimal import Decimal
    from R56_RULES import number
    cap=x.get('r44_cap_pct')
    if not number(cap,.01,2):return False
    # Conservative liquid cash only; never count unverified market prices.
    return Decimal(str(x['buy']))<=Decimal(str(s['cash']))*Decimal(str(cap))/100
