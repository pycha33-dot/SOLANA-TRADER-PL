"""Section-scoped edits. Never replace another section with an old form."""
from copy import deepcopy
from R56_RULES import validate
from R19_POLICY import validate_choices
from R25_RULE_MODES import disabled_indices

def update(db,key,kind,value):
    def edit(s):
        x=s['strategies'][key]
        if kind=='security20':
            validate_choices('PRO',value)
            x.update(filters=deepcopy(value),r19_choices=True)
            s.setdefault('policy_audit',[]).append(dict(strategy=key,profile='PRO',filters=deepcopy(value)))
        elif kind=='policy24':
            if value not in ('test','strict','rules_on','rules_off','filters_on','filters_off'):raise ValueError('Nieznana polityka PAPER')
            if value in ('test','strict','filters_on','filters_off'):
                f=deepcopy(x['filters'])
                for a in f.values():a['mode']='off' if value in ('test','filters_off') else 'required'
                validate_choices('PRO',f)
                x.update(filters=f,r19_choices=True,r24_flexible_route=value in ('test','filters_off'))
                if value in ('test','strict'):x['r24_rules_enabled']=value=='strict'
            else:x['r24_rules_enabled']=value=='rules_on'
            if value not in ('filters_on','filters_off'):x['r25_rules_off']=[]
            s.setdefault('policy_audit',[]).append(dict(strategy=key,profile='PRO',action=value,filters=deepcopy(x['filters']),rules_enabled=x.get('r24_rules_enabled',True),flexible=x.get('r24_flexible_route',False)))
        elif kind=='strategy20':
            if set(value)!= {'name','enabled'} or type(value['enabled']) is not bool or not isinstance(value['name'],str) or not 1<=len(value['name'].strip())<=120:
                raise ValueError('Nazwa lub stan strategii')
            x.update(name=value['name'].strip(),enabled=value['enabled'])
            x['definition'].update(name=x['name'],enabled=x['enabled'])
            validate(x['definition'])
        elif kind in ('rules20','rules25'):
            d=deepcopy(x['definition'])
            if kind=='rules25':
                if not isinstance(value,dict) or set(value)!= {'rules','off'} or not isinstance(value['off'],list):
                    raise ValueError('Nieprawidłowe tryby reguł')
                d['rules']=deepcopy(value['rules'])
                if not isinstance(d['rules'],list) or any(type(i) is not int or not 0<=i<len(d['rules']) for i in value['off']) or len(set(value['off']))!=len(value['off']):
                    raise ValueError('Nieprawidłowe indeksy reguł')
                # The editor cannot reassign existing rule identities.
                if [r.get('field') for r in d['rules'] if isinstance(r,dict)] != [r['field'] for r in x['definition']['rules']]:
                    raise ValueError('Zmiana tożsamości reguł')
                validate(d)
                x.update(definition=d,r24_rules_enabled=True,r25_rules_off=sorted(value['off']))
            else:
                d['rules']=deepcopy(value);validate(d)
                if [r['field'] for r in d['rules']]!=[r['field'] for r in x['definition']['rules']]:
                    x['r25_rules_off']=[]
                x['definition']=d
            s.setdefault('policy_audit',[]).append(dict(strategy=key,action=kind,rules=deepcopy(d['rules']),rules_off=disabled_indices(x)))
        else:raise ValueError('Nieznana sekcja')
        x['rule_revision']=x.get('rule_revision',0)+1
        # Do not present a previous policy verdict as a fresh verdict.
        s.get('rule_diagnostics',{}).pop(key,None)
        s.get('r16_filter_results',{}).pop(key,None)
        for row in s.get('scanner_rows',[]):
            row['strategies']=[r for r in row.get('strategies',[]) if r.get('id')!=key]
            if 'security' in row:row['security']['blockers']=['Zmiana ustawień – oczekiwanie na nową ocenę']
    db.change(edit)


def initialize(x,key):
    from R16_PRO import enforce
    from R6_SETTINGS import DEFAULT
    import json
    from pathlib import Path
    template=json.loads(Path(__file__).with_name('R56_STRATEGIES.json').read_text(encoding='utf-8'))[0]
    template.update(id=key,name=x['name'],enabled=False,rules=[dict(field='liquidity_usd',op='>=',value=DEFAULT['liquidity'])])
    validate(template)
    x.update(definition=template,enabled=False)
    enforce(x)


def strict_all(db):
    """Atomic opt-in; thresholds and positions remain unchanged."""
    def edit(s):
        if s.get('stopped') is not True:raise ValueError('Najpierw STOP')
        for k,x in s['strategies'].items():
            f=deepcopy(x['filters'])
            for a in f.values():a['mode']='required'
            validate_choices('PRO',f)
            x.update(filters=f,r19_choices=True,r24_flexible_route=False,r24_rules_enabled=True,r25_rules_off=[],enabled=True)
            x['definition']['enabled']=True
            x['rule_revision']=x.get('rule_revision',0)+1
            s.setdefault('policy_audit',[]).append(dict(strategy=k,action='R42_STRICT_ALL',filters=deepcopy(f),rules_enabled=True))
        s['scanner_rows']=[]
        s['rule_diagnostics']={}
        s['r16_filter_results']={}
    db.change(edit)
