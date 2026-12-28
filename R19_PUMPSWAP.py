"""PumpSwap constant-product vault reserve, not a sellability proof."""
import hashlib, struct
from R19_RESERVE import b58, WSOL
PROGRAM='pAMMBay6oceH9fJKBRHGP5D4bD4sWpmSwMn52FMfXEA'
ATA='ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL'
TOKEN22='TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb'
def plan(pair,mint,row):
 from R19_RESERVE_RPC import account,un58
 from R19_R11_PDA import pda
 raw=account(row,PROGRAM)
 if len(raw)<211 or len(raw)>4096 or raw[:8]!=hashlib.sha256(b'account:Pool').digest()[:8]:raise ValueError('PumpSwap layout')
 if pda([b'pool',raw[9:11],raw[11:43],raw[43:75],raw[75:107]],PROGRAM)!=(pair,raw[8]):raise ValueError('PumpSwap PDA')
 if len(raw) not in (211,243,244,245,261,269,270,271,287) and (len(raw)<287 or any(raw[287:])):raise ValueError('PumpSwap unknown layout suffix')
 if any(raw[271:]) and len(raw)<287:raise ValueError('PumpSwap truncated fees')
 mints=[b58(raw[o:o+32]) for o in (43,75)]; vaults=[b58(raw[o:o+32]) for o in (139,171)]
 if set(mints)!={mint,WSOL} or mint==WSOL or len(set(vaults+[pair]))!=3:raise ValueError('PumpSwap identity')
 return dict(kind='PumpSwap',vault=vaults[mints.index(WSOL)],vaults=vaults,mints=mints,other_mint=mint)
def vault_layout(raw,owner):
 from R19_RESERVE_RPC import TOKEN
 if owner==TOKEN:return len(raw)==165
 if owner!=TOKEN22:return False
 if len(raw)==165:return True
 if len(raw)<170 or raw[165]!=2:return False
 # Only ImmutableOwner is approved; other extensions require separate semantics.
 pos=166; seen=set()
 while pos<len(raw):
  if not any(raw[pos:]):break
  if len(raw)-pos<4:return False
  kind,size=struct.unpack_from('<HH',raw,pos);pos+=4
  if kind!=7 or size!=0 or kind in seen:return False
  seen.add(kind)
 return bool(seen)
def snapshot(pair,mint,rows):
 from R19_RESERVE_RPC import account,un58,TOKEN
 from R19_R11_PDA import pda
 p=plan(pair,mint,rows[0]); amounts=[]
 if len(rows)!=3:raise ValueError('PumpSwap accounts')
 for m,v,row in zip(p['mints'],p['vaults'],rows[1:]):
  owner=row.get('owner')
  if owner not in (TOKEN,TOKEN22) or (m==WSOL and owner!=TOKEN):raise ValueError('PumpSwap token program')
  raw=account(row,owner)
  if not vault_layout(raw,owner) or b58(raw[:32])!=m or b58(raw[32:64])!=pair or raw[108]!=1:raise ValueError('PumpSwap vault identity/layout')
  if pda([un58(pair),un58(owner),un58(m)],ATA)[0]!=v:raise ValueError('PumpSwap vault ATA')
  if raw[72:76]!=bytes(4) or raw[129:133]!=bytes(4):raise ValueError('PumpSwap vault authority')
  amount=struct.unpack_from('<Q',raw,64)[0]
  if m==WSOL:
   if raw[109:113]!=b'\x01\0\0\0' or type(row.get('lamports'))!=int or row['lamports']<amount+struct.unpack_from('<Q',raw,113)[0]:raise ValueError('PumpSwap native backing')
  elif raw[109:113]!=bytes(4):raise ValueError('PumpSwap nonnative')
  amounts.append(amount)
 if min(amounts)<=0:raise ValueError('PumpSwap empty vault')
 raw=account(rows[0],PROGRAM)
 virtual=int.from_bytes(raw[245:261],'little',signed=True) if len(raw)>=261 else 0
 fees=sum(int.from_bytes(raw[o:o+8],'little') for o in (271,279)) if len(raw)>=287 else 0
 # Base reserves are raw vault balance in PumpSwap; virtual and fee
 # adjustments are exclusively quote-side. Never apply them to WSOL base.
 if p['mints'][0]==WSOL:return p,amounts[0]
 balance=amounts[1]; effective=balance+virtual; real=balance-fees
 if not 0<=effective<2**64 or real<0:raise ValueError('PumpSwap reserve arithmetic')
 return p,min(real,effective)
