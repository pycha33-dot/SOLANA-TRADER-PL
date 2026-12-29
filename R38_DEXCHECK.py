"""One public read-only connectivity diagnostic, or local Free budget setting."""
import json,os,tempfile,time
from R15_API import explain
from R36_SMART import BASE,shape
from R37_WALLET import MONTH_CAP,_month
from urllib.parse import urlencode
def probe(fetch):
    """Legacy operation retired; never performs a network request."""
    return dict(label='Źródło wyłączone w R40',stamp=time.time())
def configure_history(home,v):
    if not isinstance(v,dict) or set(v)!={'pages','confirmed'} or type(v['pages']) is not int or not 0<=v['pages']<=MONTH_CAP or (v['pages'] and v['confirmed'] is not True):raise ValueError('Potwierdź wyłącznie dostępny bezpłatny budżet Helius bez płatnych przekroczeń')
    payload=dict(month_utc=_month(time.time()),no_paid_overage=v['confirmed'] is True,free_pages=v['pages'])
    fd,tmp=tempfile.mkstemp(dir=home)
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as f:json.dump(payload,f);f.flush();os.fsync(f.fileno())
        os.replace(tmp,home/'R37_HELIUS_HISTORY_FREE.json')
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
