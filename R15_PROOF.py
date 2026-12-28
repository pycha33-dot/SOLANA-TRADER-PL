"""Decode observations only. An untrusted report can never supply an approval."""
from R19_RESERVE_RPC import account,CPMM,TOKEN,authority
from R19_RESERVE import b58
from R13_PROOFS import structural,u

def token_vault(pool,mint):
    if pool['owner']!=CPMM:return []
    data=account(pool,CPMM)
    if len(data)!=637:return []
    for side in range(2):
        i=168+32*side
        if b58(data[i:i+32])==mint:
            return [b58(data[i-96:i-64])]
    return []

def inspect(pool,mint,rows):
    try:
        result=structural(pool,mint,rows)
        for key in token_vault(pool,mint):
            if key not in rows:continue
            if rows[mint]['owner']!=TOKEN:continue
            v=account(rows[key],TOKEN)
            if (len(v)!=165 or b58(v[:32])!=mint or b58(v[32:64])!=authority()
                or v[108]!=1 or any(u(v,k,4) for k in (72,109,129))):
                raise ValueError('token vault')
            supply=result['mint']['supply']
            if u(v,64)>supply:raise ValueError('supply')
            result['outside_vault_raw']=supply-u(v,64)
        return result
    except (ValueError,TypeError,KeyError,AttributeError,IndexError) as e:
        reason=str(e)
        if reason.startswith('Token-2022:'):
            return dict(veto=True,detail=tlv(account(rows[mint],rows[mint]['owner'])))
        safe={'Token-2022 • zmienny wskaźnik lub edytowalne metadane','mint owner','mint layout','mint / freeze authority','mint padding','Token-2022: niezatwierdzone rozszerzenia','LP mint','LP vault','LP supply','ATA','supply','token vault','encoding','owner'}
        return {'veto':True,'detail':reason if reason in safe else 'niepełne lub błędne konto'}

def observations(a):
    s=a.get('structure',{})
    out=[]
    if 'lp_supply' in s:
        out.append('Depozyt LP %.5f%% • warunki blokady niepotwierdzone'%(100*s['locked_raw']/s['lp_supply']))
    if 'pump_lp56' in s:
        v=s['pump_lp56']
        out.append('PumpSwap LP: różnica podaży %.5f%% • warunki blokady niepotwierdzone'%(100*v['difference_raw']/v['pool_supply_raw']))
    if 'outside_vault_raw' in s:
        out.append('Poza skarbcem puli %.5f%% podaży (wszystkie adresy, bez przypisania insiderów)'%(100*s['outside_vault_raw']/s['mint']['supply']))
    if s.get('mint'):out.append('Mint '+('Token-2022' if s['mint']['token2022'] else 'SPL')+' • wyłączone uprawnienia mint i freeze')
    return out

def simulation(result,bundle):
    s=result['simulation']
    if (result.get('kind')!='CPMM_DIAGNOSTIC' or result.get('live') is not False
        or s.get('live') is not False or s.get('actual_trades')!=0
        or s['slot']!=bundle['slot'] or s['pool']!=bundle['pair'] or s['mint']!=bundle['mint']
        or s['amount_in_raw']!=bundle['amount'] or type(s['bought_raw']) is not int
        or not s['sold_raw']==s['bought_raw']>0 or s['net_wsol_back_raw']<=0
        or s['invalid_sell_rollback'] is not True or not s['state_post_buy']
        or s['state_post_buy']!=s['state_pre_sell'] or abs(s['clock_unix']-bundle['received'])>30):
        raise ValueError('simulation binding')
    return {k:s[k] for k in ('slot','pool','mint','amount_in_raw','bought_raw','sold_raw','net_wsol_back_raw','clock_unix','state_post_buy','state_pre_sell')}

def tlv(raw):
    """Report unapproved mint extensions without treating them as safe."""
    ids=[]
    i=166
    while i<len(raw) and any(raw[i:]):
        if i+4>len(raw):return 'Token-2022 • ucięty nagłówek TLV'
        tag=u(raw,i,2);size=u(raw,i+2,2)
        i+=4+size
        if not tag or tag in ids or i>len(raw) or len(ids)>=64:return 'Token-2022 • niepoprawne TLV'
        ids.append(tag)
    return 'Token-2022 • niezatwierdzone rozszerzenia TLV '+', '.join(map(str,ids))
