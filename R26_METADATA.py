"""Existing Jupiter response: explicitly distinguish reports from chain proof."""
from datetime import datetime
import math

def iso(value):
    if not isinstance(value,str):return None
    try:
        d=datetime.fromisoformat(value.replace('Z','+00:00'))
        return d.timestamp() if d.tzinfo is not None else None
    except (ValueError,TypeError,OverflowError,OSError):return None

def observed(a,stamp):
    if 'updatedAt' not in a:return stamp
    t=iso(a['updatedAt'])
    return t if t is not None and 0<t<=stamp else None

def report(a,stamp):
    t=iso(a.get('createdAt'))
    if t is not None and 0<t<=stamp:
        return {'mint_created_report':dict(value=t,source='Jupiter (report)',received=stamp)}
    return {}

def mint_reason(q,c,now):
    b=q.get('_r31_mint_age',{})
    if b and 0<b['created']<=b['observed']<=now and now-b['observed']<=30:
        if not c['min_mint']<=now-b['created']<=c['max_mint']:return 'Wiek mintu poza zakresem (dowód RPC)'
        return None
    if c['mint_proof']:return 'Oczekiwanie na dowód RPC utworzenia i aktualnego mintu SPL'
    a=q.get('provenance',{}).get('mint_created_report',{})
    t=a.get('value'); r=a.get('received')
    if a.get('source')=='Jupiter (report)' and type(t) in (float,int) and type(r) in (float,int) and math.isfinite(t) and 0<t<=r<=now and now-r<=30:
        if not c['min_mint']<=now-t<=c['max_mint']:return 'Wiek mintu poza zakresem (raport Jupiter)'
    elif c['min_mint']>0:return 'Brak aktualnego raportu wieku mintu'
    return None

def canonical_account(a):
    # RPC space is redundant metadata; reject contradictions before dropping it.
    if not isinstance(a,dict) or 'space' not in a:return a
    import base64
    d=a['data']
    if not isinstance(d,list) or len(d)!=2 or d[1]!='base64':raise ValueError('encoding')
    size=a['space']
    if type(size) is not int or size!=len(base64.b64decode(d[0],validate=True)):raise ValueError('space')
    return {k:v for k,v in a.items() if k!='space'}
