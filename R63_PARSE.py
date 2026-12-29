"""Source-specific research observations, never trusted PRO evidence."""
from R63_COLLECTOR import decode,mint_check
import math

def parse(source,mint,raw):
 mint_check(mint);o=decode(raw);out={}
 def number(k,v,hi=1e15):
  if v is None:return
  if isinstance(v,bool):raise ValueError(k)
  v=float(v)
  if not math.isfinite(v) or not 0<=v<=hi:raise ValueError(k)
  out[k]=v
 if source=='DexScreener':
  if not isinstance(o,list):raise ValueError('pairs')
  rows=[p for p in o if p.get('chainId')=='solana' and p.get('baseToken',{}).get('address')==mint]
  out['matching_pools']=len(rows)
 elif source=='GeckoTerminal':
  a=o['data']['attributes'];
  if a['address']!=mint:raise ValueError('mint mismatch')
  number('price_usd',a.get('price_usd'));number('reserve_usd',a.get('total_reserve_in_usd'))
 elif source=='Raydium':
  rows=o['data']['data'];out['matching_pools']=sum(any(p.get(k,{}).get('address')==mint for k in ('mintA','mintB')) for p in rows)
 elif source in ('RugCheck','FluxRPC'):
  if o.get('mint')!=mint:raise ValueError('mint mismatch')
  number('risk_score',o.get('score'));number('holders',o.get('totalHolders'))
  out['pool_lp_reports']=[{'pool':p.get('pubkey'),'reported_locked_pct':p.get('lp',{}).get('lpLockedPct')} for p in o.get('markets',[])]
 elif source=='Jupiter':
  rows=[p for p in o if p.get('id')==mint]
  if len(rows)!=1:raise ValueError('mint mismatch')
  a=rows[0];number('holders',a.get('holderCount'));number('top_holders_pct',a.get('audit',{}).get('topHoldersPercentage'),100)
 elif source=='Birdeye':
  if o.get('success') is not True:raise ValueError('API failure')
  a=o['data'];
  if a.get('address')!=mint:raise ValueError('unbound response')
  number('reported_top10_fraction',a.get('top10HolderPercent'),1)
 elif source in ('Helius','Alchemy','Solana'):
  if o.get('error') or o.get('jsonrpc')!='2.0':raise ValueError('RPC failure')
  r=o['result'];number('slot',r['context']['slot']);out['account_count']=len(r['value']) if isinstance(r['value'],list) else None
 else:raise ValueError('source')
 return {'source':source,'mint':mint,'observations':out,'qualified':False,'freshness_verified':False}
