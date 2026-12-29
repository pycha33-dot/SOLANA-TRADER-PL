"""Offline-safe control and arithmetic shared by scanner and PAPER."""
from contextlib import closing
from decimal import Decimal
import sqlite3,math,time
from R61_MARKET_SCHEMA import address

def remember(path,groups,now):
    # Store only mint identities. Prices, approvals and observations never carry over.
    with closing(sqlite3.connect(path,timeout=3)) as db,db:
        db.execute('CREATE TABLE IF NOT EXISTS r12_watch(mint TEXT PRIMARY KEY, seen REAL, served REAL DEFAULT 0)')
        db.execute('DELETE FROM r12_watch WHERE seen<? OR seen>?',(now-900,now))
        old=[m for m, in db.execute('SELECT mint FROM r12_watch ORDER BY served,seen DESC,mint LIMIT 300')]
        for g in groups:
            for m in g:
                try:address(m)
                except (ValueError,TypeError):continue
                db.execute('INSERT INTO r12_watch(mint,seen) VALUES(?,?) ON CONFLICT(mint) DO UPDATE SET seen=excluded.seen',(m,now))
        db.execute('DELETE FROM r12_watch WHERE mint IN (SELECT mint FROM r12_watch ORDER BY seen DESC,served,mint LIMIT -1 OFFSET 1200)')
        return old

def served(path,mints,now):
    with closing(sqlite3.connect(path,timeout=3)) as db,db:
        db.executemany('UPDATE r12_watch SET served=? WHERE mint=?',[(now,m) for m in mints])

def reserve_ok(a,threshold):
    slots=a.get('rpc_slots',{})
    return (a.get('verified') is True and type(a.get('slot')) is int and a['slot']>0
            and set(slots) in ({'Helius','Alchemy'},{'Helius','Chainstack'},{'Alchemy','Chainstack'},{'Helius','Alchemy','Chainstack'})
            and all(type(v) is int and v==a['slot'] for v in slots.values())
            and a.get('value',-1)>=float(threshold))

from dataclasses import dataclass
@dataclass(frozen=True)
class Snapshot:
    # Construct only inside a trusted decoder. JSON input cannot instantiate this.
    mint:str
    pair:str
    slot:int
    supply:int
    dev_raw:int
    insider_raw:int
    lp_supply:int
    locked_raw:int
    expiry:int
    mint_safe:bool
    rug_safe:bool
    usdc_in:int
    tokens_out:int
    tokens_sold:int
    usdc_back:int
    decimals:int

def audit(q,filters,now=None):
    a=q.get('provenance',{}).get('effective_wsol',{})
    e=q['evidence']
    reasons=[]
    if not reserve_ok(a,filters['effective_wsol']['value']):
        slots=a.get('rpc_slots',{})
        if not a:reasons.append(q.get('reserve_diagnostic',{}).get('reason') or 'Brak aktualnego dowodu WSOL')
        elif len(set(slots.values()))>1:reasons.append('Rozbieżność slotów RPC')
        elif a.get('value',0)<float(filters['effective_wsol']['value']):reasons.append('Rezerwa poniżej progu')
        else:reasons.append('Niepełny konsensus RPC')
    # No external JSON flags or report percentages are trusted as on-chain proofs.
    p=q.get('_decoded_snapshot')
    checks={'blokada LP puli':False,'deweloper i insiderzy':False,'uprawnienia mint / Token-2022':False,'Anti-Rug Pull':False,'Anti-Honeypot / symulacja BUY→SELL':False}
    if type(p) is Snapshot and p.pair==q['pairAddress'] and p.mint==q['baseToken']['address'] and p.slot==a.get('slot') and now is not None:
        def raw(n):return type(n) is int and 0<=n<2**64
        checks['blokada LP puli']=raw(p.lp_supply) and raw(p.locked_raw) and 0<p.locked_raw<=p.lp_supply and p.locked_raw*100>=p.lp_supply*Decimal(str(filters['lp_locked_pct']['value'])) and raw(p.expiry) and p.expiry>=now+86400*float(filters['lp_days']['value'])
        checks['deweloper i insiderzy']=all(map(raw,(p.supply,p.dev_raw,p.insider_raw))) and p.supply>0 and all(n*100<=p.supply*Decimal(str(filters[k]['value'])) for n,k in [(p.dev_raw,'developer_pct'),(p.insider_raw,'insider_pct')])
        checks['uprawnienia mint / Token-2022']=p.mint_safe is True
        checks['Anti-Rug Pull']=p.rug_safe is True
        checks['Anti-Honeypot / symulacja BUY→SELL']=all(raw(n) and n>0 for n in (p.usdc_in,p.tokens_out,p.tokens_sold,p.usdc_back)) and p.tokens_out==p.tokens_sold and type(p.decimals) is int and 0<=p.decimals<=18
    structure=a.get('structure',{})
    if structure.get('ata14') and not checks['deweloper i insiderzy']:
        probe=structure['ata14']
        reasons.append(probe['role']+' – pojedyncze konto ATA: '+format(probe['raw']*100/probe['supply'],'.5f')+'%, brak pełnej identyfikacji')
    if structure.get('veto'):reasons.append('Odrzucone konto • '+structure.get('detail','mint, Token-2022 lub LP'))
    if structure.get('mint') and p is None:checks['uprawnienia mint / Token-2022']=True
    if structure.get('lp_custody') and p is None:
        reasons.append('100% LP w depozycie, brak dowodu warunków blokady')
    reasons.extend(k for k,v in checks.items() if not v)
    for flag in q.get('r16_diagnostic',{}).get('goplus_negative',[]):reasons.append('GoPlus • flaga ryzyka: '+flag)
    risk=e.get('risk_score')
    from R15_PROOF import observations
    obs=observations(a)
    lp48=q.get('provenance',{}).get('rugcheck_pool_lp_report48',{})
    if lp48.get('source')=='RugCheck (raport puli)' and now is not None and 0<=now-lp48.get('received',0)<=30:
        obs.append('RugCheck: %.3f%% LP dla konkretnej puli (raport zewnętrzny; nie dowód warunków blokady)'%lp48['value'])
    d=q.get('r16_diagnostic',{})
    c=d.get('owner_coverage')
    if c:obs.append('Pokrycie podaży SPL %.5f%% • co najmniej %d właścicieli • %s • bez atrybucji insiderów'%(100*c['observed_raw']/c['supply'],c['holders_lower'],'pełne pokrycie' if c['complete'] else 'niepełne pokrycie'))
    if c and 'top10_raw_upper' in c:
        obs.append('Top10 SPL: %.5f–%.5f%% podaży • niepokryte jednostki: %d'%(100*c['top10_raw_lower']/c['supply'],100*c['top10_raw_upper']/c['supply'],c['unobserved_raw']))
        for role,v in c.get('onchain_roles',{}).items():obs.append('%s: %.5f–%.5f%% podaży • adres on-chain, nie pełna identyfikacja insiderów'%(role,100*v['lower_raw']/c['supply'],100*v['upper_raw']/c['supply']))
    if d.get('census29'):
        c29=d['census29'];obs.append('R30: pełne pokrycie podaży SPL, %d właścicieli, Top10 %.5f%%, slot %d; bez pełnej atrybucji'%(c29['holders'],100*c29['top10_raw']/c29['supply'],c29['slot']))
        if not c29.get('exact_slot',True):obs.append('R62: zgodność inwentarza w różnych slotach '+str(c29.get('observed_slots'))+'; obserwacja, NIE PASS')
        for role,v in c29.get('roles',{}).items():obs.append('R30: '+role+' — %.5f%% podaży na wszystkich kontach tego adresu; nie identyfikacja osoby'%(100*v['lower_raw']/c29['supply']))
        for role,v in c29.get('creation_roles',{}).items():obs.append('R31: '+{'creation_funder':'finansujący utworzenie','initial_mint_authority':'pierwotny mint authority','initial_freeze_authority':'pierwotny freeze authority'}.get(role,role)+' — %.5f%% podaży na adresie z transakcji utworzenia; bez przypisania osoby'%(100*v['raw']/c29['supply']))
        if 'creation_roles_union_raw' in c29:obs.append('R31: łączny udział unikalnych adresów utworzenia mintu %.5f%%; nie pełny udział insiderów'%(100*c29['creation_roles_union_raw']/c29['supply']))
    if d.get('historical57_not_pass'):
        for kind,old in d['historical57_not_pass'].items():obs.append('R57: archiwalny '+kind+' • wiek '+str(old['age_seconds'])+' s • wygasł, nie PASS')
    if d.get('census29'):
        g=c29.get('attribution57')
        if g:obs.append('R57: adresy utworzenia %.5f%% podaży; %d powiązań transferowych w %d transakcjach; to nie dowód osób ani pełnej atrybucji'%(g['creation_role_pct'],g['sampled_neighbours'],g['sample_transactions']))
        if g and 'sampled_second_hop_addresses' in g:obs.append('R59: drugi poziom grafu transferów: %d adresów, %.5f%% podaży; próbka, nie dowód insiderów'%(g['sampled_second_hop_addresses'],100*g['sampled_second_hop_raw']/c29['supply']))
    if d.get('route57_math_not_pass'):
        rt=d['route57_math_not_pass'];obs.append('R57: model CPMM USDC→TOKEN→USDC: %.6f → %.6f USDC; sprzedano całą modelowaną ilość %d; bez VM, nie PASS'%(rt['in_usdc']/1e6,rt['out_usdc']/1e6,rt['sold_raw']))
    if d.get('mint_age31'):
        a31=d['mint_age31'];obs.append('R31: wiek mintu SPL potwierdzony RPC, %.2f h, slot utworzenia %d'%(((time.time() if now is None else now)-a31['created'])/3600,a31['slot']))
    if d.get('history29'):
        h=d['history29'];obs.append('R30: zgodna historia RPC, slot %d; %s; niepełna atrybucja'%(h['slot'],str(h.get('count',h.get('owners',0)))+' obserwacji'))
    if d.get('research29_status'):obs.append('R30: '+d['research29_status']['value'])
    if d.get('lp29'):
        lp29=d['lp29']
        if 'custody_pct_issued' in lp29:
            obs.append('R30: zgodny depozyt LP %s z %s wydanych jednostek; slot %s; warunki wypłaty niepotwierdzone'%(lp29['custody_raw'],lp29['issued_raw'],lp29['slot']))
        elif 'upgradeable' in lp29:obs.append('R30: program blokady Raydium: '+('aktualizowalny' if lp29['upgradeable'] else 'bez aktywnego uprawnienia aktualizacji')+'; nie jest to dowód blokady tej puli')
        if not lp29.get('exact_slot',True):obs.append('R62: zgodność kont LP w różnych slotach '+str(lp29.get('observed_slots'))+'; NIE PASS')
    if d.get('history30_sample'):
        h=d['history30_sample'];obs.append('R30: próbka historyczna: %d transakcji, %d adresów, %d kierunków transferów; bez pełnej identyfikacji insiderów'%(h['sampled_transactions'],h['observed_owners'],h['observed_directed_edges']))
        if h['observed_alerts']:obs.append('R30: obserwowane operacje SPL: '+', '.join(h['observed_alerts']))
    lp=d.get('lp28')
    if lp:
        custody=str(lp['custody_raw']) if lp['custody_raw'] is not None else 'brak odczytu'
        outside=str(lp['issued_outside_custody_raw']) if lp['issued_outside_custody_raw'] is not None else 'brak danych'
        obs.append('LP: podaż wewnętrzna %d • wydane %d • różnica %d • depozyt %s • poza depozytem %s • warunki niepotwierdzone'%(lp['internal_raw'],lp['issued_raw'],lp['unissued_gap_raw'],custody,outside))
    if d.get('route59'):obs.append('R59 kontrola trasy: '+d['route59']['code'])
    if d.get('route28_diagnostic'):
        rt=d['route28_diagnostic'];obs.append('LiteSVM USDC: kupiono/sprzedano %d jednostek; zwrot %.6f USDC; lokalny test, bez kwalifikacji PRO'%(rt['sold_raw'],rt['back_usdc']/1e6))
        if rt.get('costs30'):
            v=rt['costs30'];obs.append('R30: strata roundtrip %.6f USDC; szac. koszt lokalny sieci %.6f USDC; niepełny dowód opłat'%(v['roundtrip_loss_usdc_raw']/1e6,v['network_fee_estimated_usdc_raw']/1e6))
    elif d.get('route28'):obs.append('Trasa USDC → WSOL → TOKEN → WSOL → USDC rozpoznana w kwotowaniach • brak wspólnego snapshotu programu i obu pul')
    if d.get('native_roundtrip'):obs.append(d['native_roundtrip'])
    if a.get('svm14'):obs.append('LiteSVM: '+str(a['svm14']))
    if 'data_age' in e:obs.append('Wiek danych z Clock: %.1f s'%e['data_age'])
    return dict(blockers=reasons,observations=obs,simulation=a.get('svm14'),risk_time=q.get('provenance',{}).get('risk_score',{}).get('received'),observed=a.get('received'),rugcheck=risk if type(risk) in (float,int) and 0<=risk<=100 else None,
                route59=d.get('route59',{}).get('code'),wsol=a.get('value'),slots=a.get('rpc_slots',{}),attempt_slots=q.get('reserve_diagnostic',{}).get('attempt_slots',{}))

def price_usd(usdc_raw,token_raw,decimals):
    if any(type(n) is not int or not 0<n<2**64 for n in (usdc_raw,token_raw)) or type(decimals) is not int or not 0<=decimals<=18:
        raise ValueError('amount or decimals')
    return Decimal(usdc_raw)*10**decimals/(Decimal(token_raw)*1000000)

def roundtrip(base,quote,amount,fee_ppm):
    """Integer constant-product stress test. Never a token program simulation."""
    if any(type(v) is not int or not 0<v<2**64 for v in (base,quote,amount)) or type(fee_ppm) is not int or not 0<=fee_ppm<1000000:raise ValueError('pool')
    def swap(x,y,n):
        net=n*(1000000-fee_ppm)//1000000
        out=y*net//(x+net)
        if not 0<out<y or x+n>=2**64:raise ValueError('dust/overflow')
        return out
    qty=swap(quote,base,amount)
    back=swap(base-qty,quote+amount,qty)
    return dict(qty=qty,returned=back,loss_raw=amount-back,model_only=True)
