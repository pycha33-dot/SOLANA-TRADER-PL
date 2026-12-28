"""Integer local route economics, entirely derived from the VM snapshot."""
from R11_PAPER_QUOTES import USDC
from R19_RESERVE import WSOL
from R19_RESERVE_RPC import account,TOKEN,CPMM
from R13_PROOFS import u

def calculate(rows,bridge,config,amount,back,fees):
    if any(type(x) is not int or x<0 for x in (amount,back,fees)) or amount<=0 or not 0<fees<=400000:raise ValueError('roundtrip amounts')
    _,_,vaults,mints,_=config
    if set(mints)!={USDC,WSOL}:raise ValueError('bridge')
    raw=account(rows[bridge],CPMM)
    reserves={m:u(account(rows[v],TOKEN),64)-sum(u(raw,o+8*i) for o in (341,357,397)) for i,(m,v) in enumerate(zip(mints,vaults))}
    a,b=reserves[USDC],reserves[WSOL]
    if min(a,b)<=0:raise ValueError('reserve')
    fee_at_snapshot=(fees*a+b-1)//b
    return dict(roundtrip_loss_usdc_raw=amount-back,network_fee_estimated_usdc_raw=fee_at_snapshot,total_loss_estimated_usdc_raw=amount-back+fee_at_snapshot,bridge_usdc_raw=a,bridge_wsol_raw=b,complete_fee_proof=False)
