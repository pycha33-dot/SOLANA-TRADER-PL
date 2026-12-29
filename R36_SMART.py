"""DexCheck public pair reports and optional existing Birdeye wallet report.
These are partial observations, never proof of wallet qualification.
"""
import math,time
from urllib.parse import urlencode
from R61_MARKET_SCHEMA import address
from R56_RULES import number

BASE=None  # retired endpoint
SMART={'wallet_roi_30d_pct','wallet_win_rate_pct','wallet_closed_trades','wallet_max_drawdown_pct','signal_age_sec','entry_price_drift_pct','smart_wallets','unique_buyers_15m'}
def relevant(state):
    from R25_RULE_MODES import active_rules
    return any(s.get('enabled') and s.get('definition') and any(r['field'] in SMART for r in active_rules(s)) for s in state.get('strategies',{}).values())

def shape(payload):
    # Safe schema hint, not raw response, credentials or arbitrary text.
    known={'data','items','pair','pair_id','maker','tx_hash','timestamp','side','price_usd','amount_token','address','wallet','trader','transactions','result','success','error'}
    return sorted({k for obj in [payload,*(rows(payload)[:1])] if isinstance(obj,dict) for k in obj if k in known})

def rows(payload):
    if isinstance(payload,dict):
        if payload.get('success') is False:return []
        payload=payload.get('data')
        if isinstance(payload,dict):payload=payload.get('items')
    return payload if isinstance(payload,list) else []

def addr(value):
    try:return address(value)
    except (ValueError,TypeError,AttributeError):return None

def signature(v):
    alphabet='123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz'
    if not isinstance(v,str) or not 64<=len(v)<=88:return False
    n=0
    for ch in v:
        if ch not in alphabet:return False
        n=n*58+alphabet.index(ch)
    return (n.bit_length()+7)//8+len(v)-len(v.lstrip('1'))==64

def trades(payload,pair,stamp):
    found={}
    for row in rows(payload):
        if not isinstance(row,dict) or row.get('pair',row.get('pair_id'))!=pair:continue
        maker=addr(row.get('maker'));sig=row.get('tx_hash'); ts=row.get('timestamp')
        if not maker or not signature(sig) or row.get('side') not in ('buy','sell') or not number(ts,1,stamp) or stamp-ts>900:continue
        if not number(row.get('price_usd'),1e-30,1e15) or not number(row.get('amount_token'),1e-30,1e20):continue
        k=(sig,maker)
        event={'maker':maker,'signature':sig,'timestamp':ts,'side':row['side'],'price':row['price_usd']}
        if k not in found:found[k]=event
        elif found[k]!=event:found[k]=None
    return [v for v in found.values() if v is not None]

def top_wallets(payload,pair):
    return {maker for r in rows(payload) if isinstance(r,dict) and r.get('pair',r.get('pair_id'))==pair and (maker:=addr(r.get('maker')))}

def pnl_report(payload):
    try:
        if payload.get('success') is not True:return None
        s=payload['data']['summary'];c=s['counts'];p=s['pnl'];flow=s['cashflow_usd']
        w,l=c['total_win'],c['total_loss']
        if type(w) is not int or type(l) is not int or min(w,l)<0:return None
        result={'reported_closed_tokens':w+l,'reported_win_rate_pct':100*w/(w+l) if w+l else None}
        profit=p.get('realized_profit_usd');sold=flow.get('total_sold')
        if number(profit,-1e15,1e15) and number(sold,0,1e15) and sold-profit>0:result['reported_realized_cost_return_pct']=100*profit/(sold-profit)
        return result
    except (KeyError,AttributeError,TypeError):return None

class Research:
    def __init__(self):
        from R40_SMART import Research as Current
        self.current=Current()
    def collect(self,*args,**kwargs):return self.current.collect(*args,**kwargs)
def buyer_bound(q,now):
    from R40_SMART import buyer_bound as current
    return current(q,now)
