"""Read-only Pump.fun legacy bonding-curve PAPER pricing; no wallet or execution."""
import base64,json,struct,time,urllib.request,math
from pathlib import Path
ROOT=Path(__file__).resolve().parent
DISCRIMINATOR=bytes([23,183,248,55,96,216,172,96])
PROGRAM='6EF8rrecthR5Dkzon8Nwu78hRvfCKubJ14M5uBEwF6P'
ALPHABET='123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz'
def b58decode(s):
 n=0
 for c in s:n=n*58+ALPHABET.index(c)
 return b'\0'*(len(s)-len(s.lstrip('1')))+n.to_bytes((n.bit_length()+7)//8,'big')
def b58encode(b):
 n=int.from_bytes(b,'big');out=''
 while n:n,r=divmod(n,58);out=ALPHABET[r]+out
 return '1'*(len(b)-len(b.lstrip(b'\0')))+(out or '')
def pda(mint):
 """Derive PDA without third-party Solana packages, using PyNaCl curve check."""
 import hashlib
 try:from nacl.bindings import crypto_core_ed25519_is_valid_point
 except ImportError:raise RuntimeError('Wymagany PyNaCl: py -3 -m pip install pynacl')
 key=b58decode(mint)
 if len(key)!=32:raise ValueError('mint ma niepoprawna dlugosc')
 program=b58decode(PROGRAM)
 for bump in range(255,-1,-1):
  digest=hashlib.sha256(b'bonding-curve'+key+bytes([bump])+program+b'ProgramDerivedAddress').digest()
  if not crypto_core_ed25519_is_valid_point(digest):return b58encode(digest)
 raise ValueError('PDA nie znaleziono')
def decode_account(blob):
 if len(blob)<49 or blob[:8]!=DISCRIMINATOR:raise ValueError('nieprawidlowe konto Pump.fun bonding curve')
 vt,vs,rt,rs,supply=struct.unpack_from('<QQQQQ',blob,8)
 if min(vt,vs,rt,supply)<=0:raise ValueError('puste rezerwy')
 return dict(vtoken=vt,vsol=vs,rtoken=rt,rsol=rs,supply=supply,complete=bool(blob[48]))
def rpc_read(rpc_url,address,timeout=5):
 payload=json.dumps({'jsonrpc':'2.0','id':1,'method':'getAccountInfo','params':[address,{'encoding':'base64','commitment':'confirmed'}]}).encode()
 req=urllib.request.Request(rpc_url,data=payload,headers={'Content-Type':'application/json','User-Agent':'Bot5.1Paper/1.0'})
 with urllib.request.urlopen(req,timeout=timeout) as r:data=json.load(r)
 v=(data.get('result') or {}).get('value')
 if not v:return None
 if v.get('owner')!=PROGRAM:return None
 return decode_account(base64.b64decode(v['data'][0]))
def quote_buy(curve,sol_in,fee_pct=1.25):
 if curve['complete'] or sol_in<=0:return None
 after_fee=sol_in*(1-fee_pct/100)
 tokens=after_fee*curve['vtoken']/(curve['vsol']+after_fee)
 if tokens<=0 or tokens>curve['rtoken']:return None
 return tokens

def quote_sell(curve,tokens,fee_pct=1.25):
 if curve['complete'] or tokens<=0:return None
 gross=tokens*curve['vsol']/(curve['vtoken']+tokens)
 if gross>curve['rsol']:return None
 return gross*(1-fee_pct/100)
def spot_usd(curve,sol_usd):
 return curve['vsol']/1e9/(curve['vtoken']/1e6)*sol_usd

def load_curves(mints,config,cache_path=None):
 """Read fresh curve states for a bounded number of watched mints."""
 if not config.get('curve_rpc_enabled',False):return {}
 url=str(config.get('solana_rpc_url') or '').strip()
 if not url.startswith('https://'):return {}
 cache_path=cache_path or ROOT/'bot5_stream_curves.json'
 try:addresses=json.loads(cache_path.read_text(encoding='utf-8'))
 except (OSError,ValueError):addresses={}
 out={}
 for mint in list(mints)[:int(config.get('curve_rpc_max_per_scan',12))]:
  address=(addresses.get(mint) or {}).get('bondingCurveKey') if isinstance(addresses.get(mint),dict) else None
  if not address:
   try:address=pda(mint)
   except (ValueError,RuntimeError):continue
  try:
   curve=rpc_read(url,address)
   if curve and not curve['complete']:out[mint]=curve
  except Exception:continue
 return out
