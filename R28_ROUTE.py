"""Offline two-pool CPMM program replay: USDC -> WSOL -> token -> WSOL -> USDC.
Requires an existing reviewed LiteSVM runtime and matching fresh RPC bundle.
Never signs a network transaction, never admits PAPER trades on its own.
"""
import hashlib,json,struct,time
from R14_SVM import keys,CLOCK,DATA
from R11_PAPER_QUOTES import USDC
from R19_RESERVE import b58,WSOL
from R19_RESERVE_RPC import account,CPMM,TOKEN,authority
from R13_PROOFS import u
from R17_CLOCK import chain_time
from R61_MARKET_SCHEMA import address
LOADER='BPFLoaderUpgradeab1e11111111111111111111111'
PIN='c383e1c5b1f578f3d1bf42f12360fca67225b9adda0f3b6c293ad0d6b966818d'
MAX=2**64-1

def require(ok,message):
    if not ok:raise ValueError(message)

def resolve(bundle,now):
    mint,pool,bridge=bundle['mint'],bundle['pair'],bundle['bridge']
    for key in (mint,pool,bridge):address(key)
    require(mint not in (USDC,WSOL) and pool!=bridge,'route identity')
    reads=bundle['reads'];slot=bundle['slot']
    require(set(reads) in ({'Helius','Alchemy'},{'Helius','Chainstack'},{'Alchemy','Chainstack'}) and type(slot) is int and slot>0,'sources')
    require(0<=now-bundle['received']<=30,'stale')
    ids=bundle['ids']; require(1<=len(ids)<=100 and len(set(ids))==len(ids),'account budget')
    rows=[]
    for r in reads.values():
        require(r['context']['slot']==slot and len(r['value'])==len(ids),'slot/rows')
        rows.append(dict(zip(ids,r['value'])))
    require(rows[0]==rows[1],'account conflict');d=rows[0]
    stamp=chain_time({k:slot for k in reads},{k:d[CLOCK] for k in reads})
    require(stamp is not None and 0<=now-stamp<=30,'Clock')
    configs={}
    for pair,other in ((bridge,USDC),(pool,mint)):
        needed=keys(pair,other,d[pair]);require(all(k in d for k in needed),'missing accounts')
        raw=account(d[pair],CPMM)
        require(raw[:8]==hashlib.sha256(b'account:PoolState').digest()[:8] and not raw[329]&4 and u(raw,373)<=stamp,'pool status')
        k=lambda i:b58(raw[8+32*i:40+32*i])
        cfg,obs,v0,v1,m0,m1,lp=k(0),k(9),k(2),k(3),k(5),k(6),k(4)
        require(len(set((pair,cfg,obs,v0,v1,m0,m1,lp)))==8,'account alias')
        for a in (cfg,obs):account(d[a],CPMM)
        require(raw[389] in (0,1,2) and raw[390] in (0,1) and not any(raw[391:397]),'fee layout')
        for i,(v,m) in enumerate(((v0,m0),(v1,m1))):
            vr=account(d[v],TOKEN);mr=account(d[m],TOKEN)
            require(len(mr)==82 and mr[45]==1 and mr[44]==raw[331+i] and mr[44]<=18,'mint layout')
            require((m!=USDC or mr[44]==6) and (m!=WSOL or mr[44]==9),'decimals')
            require(len(vr)==165 and b58(vr[:32])==m and b58(vr[32:64])==authority() and vr[108]==1 and not any(u(vr,k,4) for k in (72,129)),'vault identity')
            require(u(vr,109,4)==(1 if m==WSOL else 0),'native status')
            if m==WSOL:require(d[v]['lamports']>=u(vr,64)+u(vr,113),'native backing')
            require(u(vr,64)>sum(u(raw,o+8*i) for o in (341,357,397)),'effective reserve')
        configs[pair]=(cfg,obs,(v0,v1),(m0,m1),lp)
    require(not set(configs[bridge][2])&set(configs[pool][2]),'shared vault')
    prog=d[CPMM];require(prog.get('owner')==LOADER and prog.get('executable') is True,'program')
    pr=account(dict(prog,executable=False),LOADER)
    require(len(pr)==36 and u(pr,0,4)==2 and b58(pr[4:36])==DATA,'program data link')
    binary=account(d[DATA],LOADER)
    require(len(binary)>45 and u(binary,0,4)==3 and hashlib.sha256(binary[45:]).hexdigest()==PIN,'unreviewed bytecode')
    amount=bundle['amount']; require(type(amount) is int and 0<amount<=50_000_000,'paper USDC amount')
    return d,configs,binary[45:],stamp

def run(bundle,now=None):
    now=time.time() if now is None else now
    d,configs,elf,stamp=resolve(bundle,now)
    import solders
    from solders.account import Account
    from solders.clock import Clock
    from solders.instruction import Instruction,AccountMeta
    from solders.keypair import Keypair
    from solders.litesvm import LiteSVM
    from solders.message import Message
    from solders.pubkey import Pubkey
    from solders.transaction import VersionedTransaction
    from solders.transaction_metadata import TransactionMetadata,FailedTransactionMetadata
    require(solders.__version__=='0.29.0','unreviewed runtime')
    pk=Pubkey.from_string;vm=LiteSVM().with_sigverify(True).with_blockhash_check(True)
    vm.add_program(pk(CPMM),elf);vm.warp_to_slot(bundle['slot']);vm.set_clock(Clock(*struct.unpack('<QqQQq',account(d[CLOCK],'Sysvar1111111111111111111111111111111111111'))))
    # Deterministic throwaway keys strictly local to VM. Never network-funded.
    seed=hashlib.sha256(json.dumps(bundle,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).digest()
    def local_key(label):return Keypair.from_seed(hashlib.sha256(b'R29 OFFLINE ONLY'+seed+label.encode()).digest())
    sys=pk('11111111111111111111111111111111');auth=pk(authority());payer=local_key('payer')
    vm.set_account(payer.pubkey(),Account(1_000_000_000,b'',sys,False,0))
    if vm.get_account(auth) is None:vm.set_account(auth,Account(1,b'',sys,False,0))
    loaded=set()
    for pool,(cfg,obs,vaults,mints,lp) in configs.items():
        for key in (pool,cfg,obs,*vaults,*mints,lp):
            if key in loaded:continue
            item=d[key];vm.set_account(pk(key),Account(item['lamports'],account(item,item['owner']),pk(item['owner']),False,item['rentEpoch']));loaded.add(key)
    mint=bundle['mint'];amount=bundle['amount'];toks={m:local_key(m).pubkey() for m in (USDC,WSOL,mint)}
    rent=vm.minimum_balance_for_rent_exemption(165)
    for m,key in toks.items():
        data=bytearray(165);data[:32]=bytes(pk(m));data[32:64]=bytes(payer.pubkey());data[108]=1
        if m==USDC:struct.pack_into('<Q',data,64,amount)
        if m==WSOL:struct.pack_into('<IQ',data,109,1,rent)
        vm.set_account(key,Account(rent,bytes(data),pk(TOKEN),False,0))
    tracked=[*toks.values(),*(pk(k) for k in sorted(loaded)),auth]
    def state():
        return [(bytes(a.data),a.lamports,str(a.owner)) for a in (vm.get_account(k) for k in tracked)]
    def digest(s):return hashlib.sha256(json.dumps([(a.hex(),b,c) for a,b,c in s],separators=(',',':')).encode()).hexdigest()
    def bal(key):return u(bytes(vm.get_account(key).data),64)
    def swap(pool,src,dst,qty,minimum=1,fail=False):
        cfg,obs,vaults,mints,lp=configs[pool];i=mints.index(src);j=mints.index(dst);require(i!=j,'leg')
        v0,v1=pk(vaults[i]),pk(vaults[j]);before=state();before_bal=[bal(k) for k in (toks[src],toks[dst],v0,v1)];native=vm.get_balance(payer.pubkey())
        ks=[payer.pubkey(),auth,pk(cfg),pk(pool),toks[src],toks[dst],v0,v1,pk(TOKEN),pk(TOKEN),pk(src),pk(dst),pk(obs)]
        ix=Instruction(pk(CPMM),hashlib.sha256(b'global:swap_base_input').digest()[:8]+struct.pack('<QQ',qty,minimum),[AccountMeta(k,n==0,n in (3,4,5,6,7,12)) for n,k in enumerate(ks)])
        tx=VersionedTransaction(Message.new_with_blockhash([ix],payer.pubkey(),vm.latest_blockhash()),[payer]);require(tx.verify_with_results()==[True],'local signature')
        result=vm.send_transaction(tx);after=state();fee=native-vm.get_balance(payer.pubkey());require(0<fee<=100000,'network fee model')
        if fail:
            require(isinstance(result,FailedTransactionMetadata) and before==after and 'ExceededSlippage' in str(result),'rollback');return 0,fee,digest(before),digest(after)
        require(isinstance(result,TransactionMetadata),'swap failed')
        after_bal=[bal(k) for k in (toks[src],toks[dst],v0,v1)];out=after_bal[1]-before_bal[1]
        require(out>=minimum and before_bal[0]-after_bal[0]==qty and after_bal[2]-before_bal[2]==qty and before_bal[3]-after_bal[3]==out,'balance delta')
        # Only the specified pool, its observation and the four transfer accounts may change.
        mutable={pk(pool),pk(obs),toks[src],toks[dst],v0,v1}
        require(all(a==b for k,a,b in zip(tracked,before,after) if k not in mutable),'ancillary mutation')
        for k,a,b in zip(tracked,before,after):
            if k in (toks[src],toks[dst],v0,v1):
                require(a[0][:64]+a[0][72:]==b[0][:64]+b[0][72:] and a[2]==b[2],'token controls changed')
                require(b[1]-a[1]==(u(b[0],64)-u(a[0],64) if b58(a[0][:32])==WSOL else 0),'lamports delta')
        return out,fee,digest(before),digest(after)
    bridge,pool=bundle['bridge'],bundle['pair']
    w,f1,s0,s1=swap(bridge,USDC,WSOL,amount)
    qty,f2,s2,s3=swap(pool,WSOL,mint,w);require(s1==s2 and bal(toks[USDC])==bal(toks[WSOL])==0,'buy state')
    _,ff,s4,s5=swap(pool,mint,WSOL,qty,MAX,True);require(s3==s4==s5,'rollback link')
    w2,f3,s6,s7=swap(pool,mint,WSOL,qty);require(s5==s6,'sell state')
    back,f4,s8,s9=swap(bridge,WSOL,USDC,w2);require(s7==s8 and bal(toks[mint])==bal(toks[WSOL])==0 and bal(toks[USDC])==back,'full exit')
    require(0<=time.time()-bundle['received']<=30 and 0<=time.time()-stamp<=30,'expired')
    from R30_ROUTE_COST import calculate
    costs=calculate(d,bridge,configs[bridge],amount,back,f1+f2+f3+f4)
    return dict(costs30=costs,kind='LOCAL_CPMM_USDC_ROUTE',slot=bundle['slot'],pair=pool,bridge=bridge,mint=mint,in_usdc=amount,bought_raw=qty,sold_raw=qty,back_usdc=back,local_fee_lamports=f1+f2+f3+f4,failed_diagnostic_fee_lamports=ff,state_pre_buy=s0,state_post_buy=s3,state_pre_sell=s6,state_post_sell=s9,rollback=True,qualified=False,live=False,actual_trades=0)

if __name__=='__main__':
    import sys
    def no_io(event,args):
        if event.startswith(('socket.','subprocess.')) or event in {'os.system','os.exec','os.posix_spawn','os.startfile','os.spawn'}:raise PermissionError('OFFLINE ONLY')
    sys.addaudithook(no_io)
    try:print(json.dumps(run(json.loads(sys.stdin.buffer.read(4_000_000))),sort_keys=True))
    except Exception as e:
        known={'stale':'STALE','expired':'EXPIRED','Clock':'CLOCK','slot/rows':'SLOT_ROWS','account conflict':'ACCOUNT_CONFLICT','unreviewed bytecode':'PROGRAM_HASH','unreviewed runtime':'RUNTIME_VERSION','swap failed':'SWAP_FAILED','rollback':'ROLLBACK','rollback link':'ROLLBACK_LINK','balance delta':'BALANCE_DELTA','ancillary mutation':'ANCILLARY_MUTATION','full exit':'FULL_EXIT','buy state':'BUY_STATE','sell state':'SELL_STATE','network fee model':'NETWORK_FEE','local signature':'LOCAL_SIGNATURE','missing accounts':'MISSING_ACCOUNTS'}
        reason='NO_RUNTIME' if isinstance(e,ImportError) else known.get(str(e),'INVALID_OR_INCOMPLETE') if type(e) is ValueError else 'VM_ERROR'
        print(json.dumps(dict(kind='VETO',reason=reason,qualified=False,live=False,actual_trades=0)));sys.exit(2)
