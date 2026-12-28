"""Historical research intake, existing PAPER engine; no network or LIVE."""
import json, hashlib, time
from pathlib import Path
from R61 import normalize, address, WSOL
from R64 import Runtime
from R59 import evaluate
from R63_PARSE import parse
from R62 import SOURCES

def inspect_capture(path):
    with Path(path).open('rb') as f: raw=f.read(1100001)
    if len(raw)>1100000: raise ValueError('size')
    o=json.loads(raw,parse_constant=lambda x: (_ for _ in ()).throw(ValueError(x)))
    if o['source']!='DexScreener' or o['qualification']!='UNVERIFIED_RESEARCH_ONLY': raise ValueError('source')
    mints=[address(m) for m in o['profiles']]; received=float(o['received_unix'])
    if not 1<=len(mints)<=30 or len(set(mints))!=len(mints) or not 0<received<1e11 or len(o['pairs'])>300: raise ValueError('schema')
    rows=[]; quotes={}; rejected=[]
    for p in o['pairs']:
        m=p['baseToken']['address']; address(m); address(p['pairAddress'])
        if m not in mints: continue
        try:
            q=normalize(json.dumps([p],allow_nan=False).encode(),received,received)[m]
            reserve=float(p['liquidity']['quote'])
            if not 0<=reserve<=1e15: raise ValueError('reserve')
            rows.append({'mint':m,'symbol':q['baseToken']['symbol'],'pool':q['pairAddress'],'reported_wsol':reserve,'price_usd':q['priceUsd'],'qualification':'RESEARCH_ONLY'})
            if m not in quotes or q['liquidity']['usd']>quotes[m]['liquidity']['usd']: quotes[m]=q
        except (ValueError,KeyError,TypeError,OverflowError): rejected.append(m)
    return {'sha256':hashlib.sha256(raw).hexdigest(),'received':received,'profiles':len(mints),'pairs':len(o['pairs']),'rows':rows,'rejected':rejected,'missing':sorted(set(mints)-{p['baseToken']['address'] for p in o['pairs']}),'quotes':quotes}

class ResearchRuntime(Runtime):
    def review(self,path):
        report=inspect_capture(path)
        def apply(s):
            decisions=[]
            for k,x in s['strategies'].items():
                for m,q in report['quotes'].items():
                    ok,checks=evaluate(x['filters'],q['evidence'])
                    decisions.append({'strategy':k,'mint':m,'filters':checks,'decision':'RESEARCH_ONLY_NO_FILL'})
            s['r71_review']={k:v for k,v in report.items() if k!='quotes'}
            s['r71_review']['decisions']=decisions
            s['r71_review']['missing_sources']=[x for x in SOURCES if x!='DexScreener']
            return s['r71_review']
        return self.change(apply)
    def import_report(self,source,mint,path):
        with Path(path).open('rb') as f: raw=f.read(524289)
        observation=parse(source,mint,raw)
        self.ingest(source,mint,raw)
        return observation
