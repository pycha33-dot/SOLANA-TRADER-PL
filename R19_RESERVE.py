"""Offline CPMM layout candidate; no network or qualification side effects."""
import hashlib, struct
WSOL='So11111111111111111111111111111111111111112'
ALPHABET='123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz'
def b58(raw):
 n=int.from_bytes(raw,'big'); s=''
 while n:n,r=divmod(n,58);s=ALPHABET[r]+s
 return '1'*(len(raw)-len(raw.lstrip(b'\0')))+s

def decode_pool(raw):
 if len(raw)!=637 or raw[:8]!=hashlib.sha256(b'account:PoolState').digest()[:8]:raise ValueError('unsupported layout')
 keys=[b58(raw[8+i*32:40+i*32]) for i in range(10)]
 if raw[329]&4:raise ValueError('swap disabled')
 if keys[2]==keys[3] or keys[5]==keys[6]:raise ValueError('duplicate accounts')
 if WSOL not in keys[5:7]:raise ValueError('no WSOL')
 side=keys[5:7].index(WSOL)
 if raw[331+side]!=9:raise ValueError('WSOL decimals')
 fees=[struct.unpack_from('<Q',raw,o+8*side)[0] for o in (341,357,397)]
 return dict(vault=keys[2+side],mint=keys[5+side],other_mint=keys[6-side],token_program=keys[7+side],fees=fees)

def effective_raw(pool, vault):
 """Arithmetic only. Caller must independently verify program, authority and snapshot."""
 if len(vault)!=165 or b58(vault[:32])!=WSOL or vault[108]!=1:raise ValueError('invalid WSOL vault')
 amount=struct.unpack_from('<Q',vault,64)[0]
 result=amount-sum(pool['fees'])
 if result<0:raise ValueError('fees exceed balance')
 return result
