"""Public Solana pool trades, partial observations only. No wallet qualification."""
import time, datetime, math
from R36_SMART import addr,signature,relevant
from R56_RULES import number
SOURCE='GeckoTerminal (raport częściowy)'
def timestamp(v):
    try:
        if not isinstance(v,str):return None
        dt=datetime.datetime.fromisoformat(v.replace('Z','+00:00'))
        return dt.timestamp() if dt.tzinfo is not None else None
    except (ValueError,OverflowError):return None
def positive(v):
    try:
        if isinstance(v,bool):return None
        n=float(v)
        return n if math.isfinite(n) and 0<n<=1e20 else None
    except (ValueError,TypeError,OverflowError):return None
def events(payload,mint,other,stamp):
    if not isinstance(payload,dict) or not isinstance(payload.get('data'),list) or len(payload['data'])>300:return []
    found={}
    for row in payload['data']:
        if not isinstance(row,dict) or row.get('type')!='trade':continue
        a=row.get('attributes')
        if not isinstance(a,dict) or a.get('is_anomalous') is True:continue
        maker=addr(a.get('tx_from_address'));sig=a.get('tx_hash'); ts=timestamp(a.get('block_timestamp'))
        f,t=a.get('from_token_address'),a.get('to_token_address')
        if (f,t)==(other,mint):side='buy'; price=positive(a.get('price_to_in_usd')); qty=positive(a.get('to_token_amount'))
        elif (f,t)==(mint,other):side='sell';price=positive(a.get('price_from_in_usd'));qty=positive(a.get('from_token_amount'))
        else:continue
        if not maker or not signature(sig) or ts is None or not 0<=stamp-ts<=900 or not price or not qty:continue
        k=(sig,maker);e=dict(maker=maker,signature=sig,timestamp=ts,side=side,price=price)
        if k not in found:found[k]=e
        elif found[k]!=e:found[k]=None
    return [v for v in found.values() if v is not None]
def valid_report(a,now,pair=None,mint=None):
    if not isinstance(a,dict) or a.get('source')!=SOURCE or not number(a.get('received')) or not 0<=now-a['received']<=30:return False
    v=a.get('value')
    if not isinstance(v,dict) or v.get('coverage')!='PARTIAL' or not addr(v.get('pair')) or not addr(v.get('mint')) or not addr(v.get('other')) or v['other']==v['mint']:return False
    if pair is not None and v['pair']!=pair or mint is not None and v['mint']!=mint:return False
    es=v.get('events')
    if not isinstance(es,list) or len(es)>300:return False
    unique=set()
    for e in es:
        if not isinstance(e,dict) or not addr(e.get('maker')) or not signature(e.get('signature')) or e.get('side') not in ('buy','sell') or not number(e.get('timestamp'),1,a['received']) or not 0<=a['received']-e['timestamp']<=900 or not positive(e.get('price')):return False
        k=(e['signature'],e['maker'])
        if k in unique:return False
        unique.add(k)
    return True
def buyer_bound(q,now):
    a=q.get('provenance',{}).get('smart36_report',{})
    if not valid_report(a,now,q.get('pairAddress'),q.get('baseToken',{}).get('address')):return None
    if a['value']['other']!=q.get('quoteToken',{}).get('address'):return None
    es=a['value']['events']
    return len({e['maker'] for e in es if e['side']=='buy' and 0<=now-e['timestamp']<=900}) if es else None
class Research:
    def __init__(self):self.cursor=0;self.last={}
    def collect(self,candidates,keys,read,stopped,pnl_allowed=lambda:False):
        if not candidates or stopped():return {}
        row=candidates[self.cursor%len(candidates)];self.cursor+=1
        pair=addr(row.get('pairAddress'));mint=addr(row.get('baseToken',{}).get('address'));other=addr(row.get('quoteToken',{}).get('address'))
        if not pair or not mint or not other or mint==other:return {}
        d,t=read('GeckoTerminal',pair+'-trades40','https://api.geckoterminal.com/api/v2/networks/solana/pools/'+pair+'/trades')
        if stopped() or not number(t):return {}
        es=events(d,mint,other,t)
        self.last={'received':t,'pair':pair,'buyers':len({e['maker'] for e in es if e['side']=='buy'}),'events':len(es)}
        return {pair:{'smart36_report':{'source':SOURCE,'received':t,'value':{'pair':pair,'mint':mint,'other':other,'events':es,'coverage':'PARTIAL','schema_status':'ROWS_VALIDATED' if es else 'NO_VALIDATED_ROWS'}}}}
