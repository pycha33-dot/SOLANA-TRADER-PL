"""Conservative CPMM arithmetic for legacy SPL and reviewed creator-fee layout.
Research output, not SVM execution or a security/LP/insider attestation.
"""
import hashlib,time
from R19_RESERVE import b58,WSOL
from R19_RESERVE_RPC import account,CPMM,TOKEN,authority
from R13_PROOFS import u
from R14_SVM import keys as vm_keys,CLOCK,DATA
from R17_CLOCK import chain_time
from R11_PAPER_QUOTES import USDC
DEN=1_000_000;MAX=2**64-1

def keys(pair,mint,row):
    return [k for k in vm_keys(pair,mint,row) if k not in (CPMM,DATA)]

def swap(state,src,amount):
    """Integer exact-in estimates. Mutates effective reserves for reverse leg."""
    if type(amount) is not int or not 0<amount<=MAX or src not in state['reserves']:raise ValueError('amount')
    fee_rate,protocol_rate,fund_rate=state['fees']
    if not (0<=fee_rate<DEN and 0<=protocol_rate<=DEN and 0<=fund_rate<=DEN and protocol_rate+fund_rate<=DEN):raise ValueError('fees')
    dst=next(k for k in state['reserves'] if k!=src)
    x,y=state['reserves'][src],state['reserves'][dst]
    if not 0<x<=MAX or not 0<y<=MAX:raise ValueError('reserve')
    creator_rate=state.get('creator_rate',0);mode=state.get('creator_mode',0)
    if not 0<=creator_rate<DEN or fee_rate+creator_rate>=DEN or mode not in (0,1,2):raise ValueError('creator fee')
    on_input=mode==0 or src==state.get('token0') and mode==1 or src!=state.get('token0') and mode==2
    rate=fee_rate+(creator_rate if on_input else 0)
    combined=(amount*rate+DEN-1)//DEN
    creator=(combined*creator_rate//rate if rate and on_input else 0)
    fee=combined-creator
    net=amount-combined
    if net<=0:raise ValueError('fee')
    out=net*y//(x+net)
    if not 0<out<y:raise ValueError('output')
    creator_out=(out*creator_rate+DEN-1)//DEN if not on_input else 0
    if out<=creator_out:raise ValueError('creator fee output')
    excluded=fee*protocol_rate//DEN+fee*fund_rate//DEN+creator
    if x+amount-excluded>MAX:raise ValueError('overflow')
    state['reserves'][src]=x+amount-excluded
    state['reserves'][dst]=y-out
    if state['reserves'][src]*state['reserves'][dst]<x*y:raise ValueError('invariant')
    return dst,out-creator_out,dict(trade_fee_input_raw=fee,creator_fee_input_raw=creator,creator_fee_output_raw=creator_out)

def parse(pair,mint,d,stamp):
    raw=account(d[pair],CPMM)
    if len(raw)!=637 or raw[:8]!=hashlib.sha256(b'account:PoolState').digest()[:8] or raw[329]&4 or u(raw,373)>stamp:raise ValueError('pool')
    # Token-2022 and unreviewed config extensions remain unsupported.
    if raw[389] not in (0,1,2) or raw[390] not in (0,1) or any(raw[391:397]):raise ValueError('creator fee layout')
    k=lambda i:b58(raw[8+32*i:40+32*i])
    if {k(5),k(6)}!={mint,WSOL} or k(7)!=TOKEN or k(8)!=TOKEN or k(2)==k(3):raise ValueError('mint')
    needed=keys(pair,mint,d[pair])
    if not all(x in d for x in needed):raise ValueError('accounts')
    cfg=account(d[k(0)],CPMM)
    if len(cfg)!=236 or cfg[:8]!=hashlib.sha256(b'account:AmmConfig').digest()[:8]:raise ValueError('config')
    fees=(u(cfg,12),u(cfg,20),u(cfg,28))
    reserves={}
    for i in range(2):
        m=k(5+i);v=k(2+i);mr=account(d[m],TOKEN);vr=account(d[v],TOKEN)
        if len(mr)!=82 or mr[45]!=1 or mr[44]!=raw[331+i] or mr[44]>18:raise ValueError('mint layout')
        if (m==WSOL and mr[44]!=9) or (m==USDC and mr[44]!=6):raise ValueError('decimals')
        if len(vr)!=165 or b58(vr[:32])!=m or b58(vr[32:64])!=authority() or vr[108]!=1 or any(u(vr,o,4) for o in (72,129)):raise ValueError('vault')
        if u(vr,109,4)!=(1 if m==WSOL else 0):raise ValueError('native')
        qty=u(vr,64)
        if m==WSOL and d[v]['lamports']<qty+u(vr,113):raise ValueError('backing')
        reserved=sum(u(raw,o+8*i) for o in (341,357,397))
        if qty<=reserved:raise ValueError('reserve')
        reserves[m]=qty-reserved
    return dict(reserves=reserves,fees=fees,creator_rate=u(cfg,108) if raw[390] else 0,creator_mode=raw[389],token0=k(5)),{k(2),k(3)}

def roundtrip(h,ids,responses,received,stopped,now=None):
    now=time.time() if now is None else now
    if stopped() or not 0<=now-received<=30 or len(responses)!=2 or not set(responses)<={'Helius','Alchemy','Chainstack'}:raise ValueError('freshness')
    slot,one=next(iter(responses.values()));other_slot,other=list(responses.values())[1]
    if type(slot) is not int or slot<=0 or slot!=other_slot or len(ids)!=len(set(ids)) or len(ids)>100:raise ValueError('slot')
    d={k:one[k] for k in ids}
    if d!={k:other[k] for k in ids}:raise ValueError('consensus')
    stamp=chain_time({p:s for p,(s,r) in responses.items()},{p:r[CLOCK] for p,(s,r) in responses.items()})
    if stamp is None or not 0<=now-stamp<=30:raise ValueError('Clock')
    mint=h['mint'];pool=h['pair'];bridge=h['bridge'];amount=h['amount']
    if pool==bridge or mint in (USDC,WSOL) or type(amount) is not int or not 0<amount<=50_000_000:raise ValueError('scope')
    b,bv=parse(bridge,USDC,d,stamp);p,pv=parse(pool,mint,d,stamp)
    if bv&pv:raise ValueError('shared vault')
    legs=[]
    for state,src,amt in ((b,USDC,amount),):
        dst,got,fee=swap(state,src,amt);legs.append(dict(src=src,dst=dst,in_raw=amt,out_raw=got,fees=fee))
    dst,bought,fee=swap(p,WSOL,got);legs.append(dict(src=WSOL,dst=dst,in_raw=got,out_raw=bought,fees=fee))
    dst,got,fee=swap(p,mint,bought);legs.append(dict(src=mint,dst=dst,in_raw=bought,out_raw=got,fees=fee))
    dst,back,fee=swap(b,WSOL,got);legs.append(dict(src=WSOL,dst=dst,in_raw=got,out_raw=back,fees=fee))
    if stopped():raise ValueError('STOP')
    return dict(kind='CPMM_ARITHMETIC_NOT_VM',qualified=False,live=False,actual_trades=0,slot=slot,received=received,
                in_usdc=amount,out_usdc=back,bought_raw=bought,sold_raw=bought,legs=legs,network_fee_usdc=None)
