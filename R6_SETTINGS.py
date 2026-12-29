from decimal import Decimal, InvalidOperation
DEFAULT=dict(results=5,liquidity=3000,max_pair=259200,interval=120,automatic=False,bitquery=False,history=2000,retry=1,extra=5,min_pair=0,min_mint=0,max_mint=259200,candidates=30,mint_proof=False)
BOUNDS=dict(results=(1,100),liquidity=(0,10**12),max_pair=(0,315360000),interval=(15,86400),history=(100,2000),retry=(0,1),extra=(0,10),min_pair=(0,315360000),min_mint=(0,315360000),max_mint=(0,315360000),candidates=(1,300))
def settings(v):
 if set(v)!=set(DEFAULT):raise ValueError('Niepełne ustawienia')
 for k,x in v.items():
  if k in BOUNDS:
   if type(x)!=int or not BOUNDS[k][0]<=x<=BOUNDS[k][1]:raise ValueError(k)
  elif type(x)!=bool:raise ValueError(k)
 if v['min_pair']>v['max_pair'] or v['min_mint']>v['max_mint']:raise ValueError('Zakres wieku')
 return dict(v)
def amount(v,minimum=1):
 try:d=Decimal(str(v).replace(',','.'));c=d*100
 except (InvalidOperation,ValueError):raise ValueError('Kwota USD')
 if not c.is_finite() or not minimum<=c<=10**11 or c!=c.to_integral_value():raise ValueError('Kwota USD: maksymalnie dwa miejsca po przecinku')
 return int(c)/100

def eligible(q,c,now,preliminary=False):
 # Mint age cannot be inferred from pair age. Missing evidence blocks entry.
 from R26_METADATA import mint_reason
 if not preliminary and mint_reason(q,c,now):return False
 if q['liquidity']['usd']<c['liquidity']:return False
 age=now-q.get('pairCreatedAt',0)/1000
 return 'pairCreatedAt' in q and c['min_pair']<=age<=c['max_pair']
