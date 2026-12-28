"""Standard-library Solana ATA derivation for the Raydium CPMM lock vault.
Derives an account to read, never writes to the chain and does not attest
program immutability or that a position's lock terms have been established.
"""
import hashlib

ALPHABET='123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz'
ASSOCIATED='ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL'
LEGACY_SPL='TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA'
RAYDIUM_CPMM_LOCK_PROGRAM='LockrWmn6K5twhz3y9w1dQERbmgSaRkfnTeTKbpofwE'
RAYDIUM_CPMM_LOCK_AUTHORITY='3f7GcQFG397GAaEnv51zR6tsTVihYRydnydDD1cXekxH'
P=2**255-19
D=(-121665*pow(121666,P-2,P))%P

def decode(s):
    if type(s)is not str or not 32<=len(s)<=44:raise ValueError('ATA_PUBKEY')
    v=0
    for ch in s:v=v*58+ALPHABET.index(ch)
    out=b'\0'*(len(s)-len(s.lstrip('1')))+v.to_bytes((v.bit_length()+7)//8,'big')
    if len(out)!=32:raise ValueError('ATA_PUBKEY')
    return out

def encode(b):
    lead=len(b)-len(b.lstrip(b'\x00'))
    n=int.from_bytes(b,'big'); acc=''
    while n:
        n,q=divmod(n,58);acc=ALPHABET[q]+acc
    return '1'*lead+acc

def on_curve(blob):
    # Test compressed Edwards-Y decompressibility, matching the derivation
    # condition used by the SDK. No signing or secret key material.
    y=(int.from_bytes(blob,'little')&((1<<255)-1))%P
    y2=y*y%P
    den=(D*y2+1)%P
    if not den:return False
    x2=(y2-1)*pow(den,P-2,P)%P
    return x2==0 or pow(x2,(P-1)//2,P)==1

def address(owner,mint,token_program=LEGACY_SPL):
    seeds=(decode(owner),decode(token_program),decode(mint))
    prog=decode(ASSOCIATED)
    for bump in range(255,-1,-1):
        digest=hashlib.sha256(b''.join((*seeds,bytes([bump]),prog,b'ProgramDerivedAddress'))).digest()
        if not on_curve(digest):return encode(digest)
    raise ValueError('ATA_DERIVATION')

def raydium_lock_vault(lp_mint):
    return address(RAYDIUM_CPMM_LOCK_AUTHORITY,lp_mint)
