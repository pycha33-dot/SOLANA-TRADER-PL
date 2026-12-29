"""Bounded read-only acquisition and replay. No positive insider/LP assertions."""
import time, sqlite3, struct, urllib.parse, math
from pathlib import Path
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
from R19_RESERVE_RPC import TOKEN, account
from R17_CLOCK import CLOCK, OWNER
from R26_METADATA import canonical_account
from R61_MARKET_SCHEMA import address
from R21_CENSUS import census
from R19_RESERVE_EVIDENCE import persist, load_record
PROVIDERS=('Helius','Alchemy','Chainstack')
METHODS={'getProgramAccounts','getMultipleAccounts','getSignaturesForAddress','getTransaction'}
INTERVAL={'census':600,'signatures':120,'transaction':120,'lp':600}

def research_code(stage,exc):
    # Only own fixed error categories; never return arbitrary provider text
    # or exception contents (which might contain a private URL or key).
    if stage=='RPC_READ':return 'RPC_READ_FAILED'
    if stage=='PERSIST':return 'PERSIST_FAILED'
    if stage!='VERIFY':return 'INTERNAL'
    reason=str(exc) if type(exc) is ValueError else ''
    return {'inventory slot/size':'INVENTORY_SLOT_OR_SIZE','incomplete supply':'SUPPLY_INCOMPLETE','inventory disagreement':'INVENTORY_DISAGREEMENT','slot':'SLOT_MISMATCH','clock':'CLOCK_INVALID_OR_STALE','account consensus':'ACCOUNT_DISAGREEMENT','custody unavailable':'LP_CUSTODY_UNAVAILABLE','LP supply contradiction':'LP_SUPPLY_CONTRADICTION','LP custody contradiction':'LP_CUSTODY_CONTRADICTION','legacy mint':'MINT_LAYOUT_UNSUPPORTED','account prefix':'ACCOUNT_PREFIX_INVALID','age':'STALE','history length':'HISTORY_EMPTY_OR_INVALID','signature row':'SIGNATURE_ROW_INVALID','no common successful signature':'NO_COMMON_TIMED_SUCCESS','transaction mismatch':'TRANSACTION_RPC_DISAGREEMENT','transaction identity':'TRANSACTION_IDENTITY_MISMATCH','history parent signature':'HISTORY_PARENT_SIGNATURE_MISMATCH','target not in message':'HISTORY_TARGET_MISMATCH','missing mint balances':'MINT_BALANCES_UNAVAILABLE','balance':'TOKEN_BALANCE_INVALID','identity':'LP_IDENTITY_MISMATCH','scope':'LP_SCOPE_INVALID','providers':'PROVIDER_QUORUM_INVALID'}.get(reason,'VERIFY_FAILED')

def fresh(t,now):
    return type(t) in (int,float) and math.isfinite(t) and 0<=now-t<=30

def rpc(p,keys,fetch,stopped,method,params):
    if stopped() or p not in PROVIDERS or method not in METHODS:raise ValueError('STOP/method')
    key=urllib.parse.quote(keys[p]['key'],safe='')
    if p=='Chainstack':
        from R19_SEVEN import chain_url
        url=chain_url(keys[p]['key'])
    else:url=('https://mainnet.helius-rpc.com/?api-key=' if p=='Helius' else 'https://solana-mainnet.g.alchemy.com/v2/')+key
    r=fetch(url,body=dict(jsonrpc='2.0',id=29,method=method,params=params))
    from R55_ACQUISITION import rpc_result
    return rpc_result(r)

def census_result(r,now,birth=None,home=None,observe_bounded=False):
    if r['kind']!='census' or not fresh(r['received'],now):raise ValueError('age')
    m=address(r['mint']);address(r['pair'])
    reads=r['reads']
    if set(reads)!=set(PROVIDERS):raise ValueError('providers')
    gpa_names=tuple(r.get('gpa_providers',PROVIDERS[:2]))
    if len(gpa_names)!=2 or len(set(gpa_names))!=2 or not set(gpa_names)<set(PROVIDERS):raise ValueError('providers')
    point_name=next(p for p in PROVIDERS if p not in gpa_names)
    left,right=(reads[p] for p in gpa_names)
    point=reads[point_name]
    slot=point['context']['slot']
    mint,clock,pool=map(canonical_account,point['value'])
    raw=account(clock,OWNER)
    if len(raw)!=40:raise ValueError('clock')
    clock_slot,start,epoch,leader,stamp=struct.unpack('<QqQQq',raw)
    if clock_slot!=slot or not 0<start<=stamp or not fresh(stamp,now):raise ValueError('clock')
    if r.get('format')=='slice113':
        from R30_CENSUS import compact
        c,owners=compact(m,mint,slot,dict(zip(gpa_names,(left,right))),observe_bounded=observe_bounded)
        result=dict(c,received=min(r['received'],stamp))
        if c.get('exact_slot',True) and birth and birth['mint']==m and birth['slot']<=slot and birth['created']<=stamp and birth['decimals']==account(mint,TOKEN)[44]:
            role_owners={name:address(owner) for name,owner in birth['roles'].items() if owner is not None}
            result['creation_roles']={name:dict(owner=owner,raw=owners[owner]) for name,owner in role_owners.items()}
            # Distinct known addresses only, no claim of beneficial ownership.
            result['creation_roles_union_raw']=sum(owners[x] for x in set(role_owners.values()))
            if home is not None:
                from R57_EVIDENCE import attribution
                result['attribution57']=attribution(home,m,owners,birth,slot,stamp,c['supply'],now)
        if pool and c.get('exact_slot',True):
            try:
                from R14_CREATOR import accounts
                from R19_RESERVE_RPC import CPMM
                from R19_RESERVE import b58
                raw_pool=account(pool,CPMM)
                if len(raw_pool)==637 and m in (b58(raw_pool[168:200]),b58(raw_pool[200:232])):
                    result['roles']={role:dict(owner=owner,lower_raw=owners[owner],upper_raw=owners[owner],complete=True) for _,owner,program,role in accounts(pool,m) if program==TOKEN}
            except (ValueError,TypeError,KeyError,AttributeError,IndexError):pass
        return result
    inv={}
    for p,result in zip(gpa_names,(left,right)):
        inv[p]={'context':result['context'],'value':[dict(pubkey=x['pubkey'],account=canonical_account(x['account'])) for x in result['value']]}
    if gpa_names!=PROVIDERS[:2]:raise ValueError('legacy providers')
    c=census(m,mint,slot,inv)
    if c['supply']<=0:raise ValueError('supply')
    result=dict(c,received=min(r['received'],stamp))
    # Pool role is independently labelled diagnostic only (one point source).
    if pool:
        try:
            from R28_EVIDENCE import ownership
            rows={x['pubkey']:x['account'] for x in inv[PROVIDERS[0]]['value']}
            rows[m]=mint
            result['roles']=ownership(m,pool,rows)['onchain_roles']
        except (ValueError,TypeError,KeyError,AttributeError,IndexError):pass
    return result

def signature_rows(rows):
    if not isinstance(rows,list) or not 0<len(rows)<=20:raise ValueError('history length')
    out={}
    for x in rows:
        sig=x['signature'];slot=x['slot'];stamp=x['blockTime']
        from R19_RESERVE import ALPHABET
        if not isinstance(sig,str) or not 64<=len(sig)<=88 or any(c not in ALPHABET for c in sig) or sig in out or type(slot) is not int or slot<=0 or (stamp is not None and (type(stamp) is not int or stamp<=0)) or x.get('confirmationStatus')!='finalized':raise ValueError('signature row')
        out[sig]=(slot,stamp,x['err'])
    return out

def history_result(r,now,home=None):
    if not fresh(r['received'],now) or r['kind'] not in ('signatures','transaction'):raise ValueError('history age')
    address(r['pair']);address(r['mint'])
    if len(r['reads'])!=2 or not set(r['reads'])<=set(PROVIDERS):raise ValueError('providers')
    a,b=(r['reads'][p] for p in sorted(r['reads']))
    if r['kind']=='signatures':
        l,k=signature_rows(a),signature_rows(b)
        common=[(s,*v[:2]) for s,v in l.items() if s in k and v==k[s] and v[2] is None and v[1] is not None]
        if not common:raise ValueError('no common successful signature')
        common.sort(key=lambda t:(-t[1],t[0]))
        return dict(count=len(common),signature=common[0][0],slot=common[0][1],block_time=common[0][2],complete=False,common=[list(t) for t in common])
    if home is not None:
        parent=load_record(home,r['parent'])
        if parent['kind']!='signatures' or (parent['pair'],parent['mint'])!=(r['pair'],r['mint']) or not 0<=r['received']-parent['received']<=(3600 if parent.get('history57') is True else 600):raise ValueError('history parent')
        prior=history_result(parent,parent['received'])
        if [r['signature'],r['slot'],r['block_time']] not in prior['common'] or parent.get('target',r['mint'])!=r.get('target',r['mint']):raise ValueError('history parent signature')
    if a!=b:raise ValueError('transaction mismatch')
    sig=r['signature']; tx=a['transaction'];meta=a['meta']
    if sig!=tx['signatures'][0] or a['slot']!=r['slot'] or a['blockTime']!=r['block_time'] or meta['err'] is not None:raise ValueError('transaction identity')
    msg=tx['message'];keys=[x['pubkey'] if isinstance(x,dict) else x for x in msg['accountKeys']]
    if r.get('target',r['mint']) not in keys:raise ValueError('target not in message')
    def balances(rows):
        result={}
        for x in rows:
            if x['mint']!=r['mint']:continue
            i=x['accountIndex'];owner=address(x['owner']);raw=x['uiTokenAmount']['amount']
            if type(i) is not int or not 0<=i<len(keys) or i in result or not isinstance(raw,str) or not raw.isdigit() or int(raw)>=2**64:raise ValueError('balance')
            result[i]=(owner,int(raw))
        return result
    pre=balances(meta['preTokenBalances']);post=balances(meta['postTokenBalances'])
    from R31_MINT_AGE import creation
    birth=creation(msg,meta,r['mint'],r['slot'],r['block_time']) if r.get('target',r['mint'])==r['mint'] else None
    # Successful mint creation can have no token balances. Other validated
    # history without balances is still a sample, not owner attribution.
    if not pre and not post and birth is None and (not isinstance(meta.get('preTokenBalances'),list) or not isinstance(meta.get('postTokenBalances'),list)):raise ValueError('missing mint balances')
    owners={x[0] for x in (*pre.values(),*post.values())}
    from collections import Counter
    delta=Counter()
    for owner,qty in pre.values():delta[owner]-=qty
    for owner,qty in post.values():delta[owner]+=qty
    from R30_HISTORY import transfers
    edges,alerts=transfers(msg,meta,keys,pre,post,r['mint'])
    from R37_MIGRATION import verify as migration_verify
    migration=migration_verify(r) if home is not None else None
    return dict(migration=migration,slot=a['slot'],signature=sig,owners=len(owners),accounts=len(set(pre)|set(post)),changed_owners=sum(v!=0 for v in delta.values()),owner_deltas_raw=dict(sorted(delta.items())[:128]),observed_transfers=edges,observed_alerts=alerts,birth=birth,complete=False)

def lp_ids():
    from LAB.LP_CUSTODY import RAYDIUM_CPMM_LOCK_PROGRAM,decode,encode,on_curve
    import hashlib
    loader='BPFLoaderUpgradeab1e11111111111111111111111'
    for bump in range(255,-1,-1):
        d=hashlib.sha256(decode(RAYDIUM_CPMM_LOCK_PROGRAM)+bytes([bump])+decode(loader)+b'ProgramDerivedAddress').digest()
        if not on_curve(d):return RAYDIUM_CPMM_LOCK_PROGRAM,encode(d)
    raise ValueError('PDA')

def lp_result(r,now,observe_bounded=False):
    if r.get('format')=='custody30':
        from R30_LP import verify
        return verify(r,now,observe_bounded=observe_bounded)
    if r['kind']!='lp' or not fresh(r['received'],now) or set(r['reads'])!=set(PROVIDERS[:2]):raise ValueError('LP age/providers')
    from R19_RESERVE import b58
    a,b=(r['reads'][p] for p in PROVIDERS[:2])
    if a!=b:raise ValueError('LP disagreement')
    slot=a['context']['slot']
    if type(slot) is not int or slot<=0:raise ValueError('LP slot')
    program,data=a['value']
    loader='BPFLoaderUpgradeab1e11111111111111111111111'
    if program.get('executable') is not True:raise ValueError('program executable')
    raw=account(dict(program,executable=False),loader);header=account(data,loader)
    if len(raw)!=36 or int.from_bytes(raw[:4],'little')!=2 or b58(raw[4:])!=lp_ids()[1] or len(header)!=45 or int.from_bytes(header[:4],'little')!=3 or header[12] not in (0,1):raise ValueError('program header')
    deploy=int.from_bytes(header[4:12],'little')
    if not 0<deploy<=slot:raise ValueError('deployment slot')
    return dict(slot=slot,upgradeable=bool(header[12]),deployment_slot=deploy,terms_verified=False)

def claim(home,kind,now):
    # Persistent across restarts. Never increase the original per-provider ledger.
    with closing(sqlite3.connect(Path(home)/'r29_schedule.sqlite3',timeout=2)) as db,db:
        db.execute('CREATE TABLE IF NOT EXISTS schedule (kind TEXT PRIMARY KEY,stamp REAL)')
        db.execute('BEGIN IMMEDIATE')
        data=dict(db.execute('SELECT kind,stamp FROM schedule'))
        if now-data.get('all',-1e15)<60 or now-data.get(kind,-1e15)<INTERVAL[kind]:return False
        for k in ('all',kind):db.execute('INSERT OR REPLACE INTO schedule VALUES (?,?)',(k,now))
    return True

class Research:
    def __init__(self,home):self.home=home;self.pending=None;self.cursor=0;self.last54={};self.counts54={};self.providers55={};self.provider_counts55={};self.slot_samples58=__import__('R59_MAX').load_slots(home,time.time());self.slots58={};self.lane_attempts60={};self.census61={}
    def note54(self,kind,code):
        self.last54={'kind':kind,'code':code}
        key=kind+':'+code;self.counts54[key]=self.counts54.get(key,0)+1
    def status54(self):
        return {'last':dict(self.last54),'counts':dict(self.counts54)}
    def status55(self):
        return dict(self.status54(),providers=dict(self.providers55),provider_counts=dict(self.provider_counts55),slots58=dict(self.slots58))
    def status56(self):
        try:
            from R56_RPC_METHODS import summary
            return dict(self.status55(),method_pauses=summary(self.home,time.time()),census61=dict(self.census61))
        except (sqlite3.Error,OSError):return dict(self.status55(),method_pauses=[],scheduler_error='LOCAL_STORAGE')
    def run(self,batch,keys,fetch,stopped,now=None,visible=None,layout_cache=None,mint_priority=False,slot_history=None):
        """None = no allocated job; dict = replaces one existing batch even on failure."""
        if not batch or stopped() or sum(p in keys for p in PROVIDERS)<2:return None
        now=time.time() if now is None else now
        from R30_HISTORY import queue
        visible_ids={(r['pairAddress'],r['baseToken']['address']) for r in (visible or batch)}
        pending=queue(self.home,now,visible=visible_ids) or queue(self.home,now)
        kind=None;chosen=None
        # When strict age is requested, continue a previously opened mint
        # page before starting another. Exhausted windows do not spend RPC.
        from R60_MAX import research_order
        self.lane_attempts60={k:t for k,t in self.lane_attempts60.items() if 0<=now-t<=3600}
        history_row=None
        if not pending and (mint_priority or self.cursor%3!=1):
            from R31_MINT_AGE import choose
            history_row=choose(self.home,research_order(visible or batch,self.lane_attempts60,'signatures'),now)
        # Prefer specific LP custody over repeatedly reading the generic
        # locker executable header, which cannot prove any candidate's lock.
        lp_rows=[]
        if layout_cache:
            from R30_LP import ids as custody_ids
            for candidate in research_order(batch,self.lane_attempts60,'lp'):
                pair,mint=candidate['pairAddress'],candidate['baseToken']['address']
                try:lp_rows.append((candidate,custody_ids(pair,mint,layout_cache[(pair,mint)])))
                except (ValueError,TypeError,KeyError,AttributeError,IndexError):continue
        history_kind='transaction' if pending else 'signatures'
        lanes=('census','lp',history_kind)
        # Cycle the first choice, retaining each original claim interval.
        lanes=lanes[self.cursor%3:]+lanes[:self.cursor%3]
        for k in lanes:
            if k=='census' and not all(p in keys for p in PROVIDERS):continue
            if k=='lp' and not lp_rows:continue
            if k=='signatures' and mint_priority and history_row is None:continue
            units=10 if k=='census' else 1 if k=='lp' else 2
            if fetch is __import__('R19_CONNECTION').request:
                from R48_RPC_BUDGET import capacity
                cap=lambda p,u:capacity(self.home/'budget.sqlite3',p,u,now)
            else:cap=lambda p,u:1
            from R56_RPC_METHODS import choose
            from types import SimpleNamespace
            lp_history=SimpleNamespace(samples=self.slot_samples58[k]) if k in ('lp','census') else None
            available=choose(self.home,k,keys,cap,now,lp_history,self.cursor)
            if available is None:continue
            if claim(self.home,k,now):kind=k;chosen=available;break
        if kind is None:self.note54('scheduler','NO_JOB_OR_BUDGET');return None
        row=history_row if kind=='signatures' and history_row is not None else research_order(batch,self.lane_attempts60,kind)[0];self.cursor+=1
        pair=row['pairAddress'];mint=row['baseToken']['address'];record={}
        if kind=='lp':
            row,lp_accounts=lp_rows[0]
            pair,mint=row['pairAddress'],row['baseToken']['address']
            record['ids']=lp_accounts
        if kind=='transaction':
            record=pending
            if not record:return {}
            pair,mint=record['pair'],record['mint']
            # Historical evidence is bound to the queued mint/pair, not the current discovery page.
        self.lane_attempts60[(kind,pair,mint)]=now
        target=record.get('target',mint) if kind=='transaction' else (mint if (mint_priority or history_row is not None or not int(now//120)%2) else pair)
        stage='RPC_READ'
        try:
            address(pair);address(mint)
            cfg={'commitment':'finalized'}
            if kind=='census':
                gpa=('getProgramAccounts',[TOKEN,dict(cfg,encoding='base64',withContext=True,dataSlice={'offset':0,'length':113},filters=[{'dataSize':165},{'memcmp':{'offset':0,'bytes':mint}}])])
                point=next(p for p in PROVIDERS if p not in chosen)
                jobs={**{p:gpa for p in chosen},point:('getMultipleAccounts',[[mint,CLOCK,pair],dict(cfg,encoding='base64')])}
            elif kind=='lp':
                jobs={p:('getMultipleAccounts',[record['ids'],dict(cfg,encoding='base64')]) for p in chosen}
            elif kind=='signatures':
                options=dict(cfg,limit=20)
                if target==mint:
                    from R31_MINT_AGE import cursor
                    more,before=cursor(self.home,mint,now)
                    if more and before:options['before']=before
                    if not more:target=pair
                jobs={p:('getSignaturesForAddress',[target,options]) for p in chosen}
            else:jobs={p:('getTransaction',[record['signature'],dict(cfg,encoding='jsonParsed',maxSupportedTransactionVersion=0)]) for p in chosen}
            with ThreadPoolExecutor(max_workers=3) as pool:
                # Finalized LP reads must match exactly. Synchronize start
                # and optionally use the previously measured bounded lag.
                if kind in ('lp','census'):
                    import threading
                    from R58_SLOT_SYNC import delays as slot_delays
                    barrier=threading.Barrier(len(jobs),timeout=2)
                    samples=self.slot_samples58[kind]
                    delays=slot_delays(samples,list(jobs)) if self.cursor%4!=0 else {}
                    def run_read(p,job):
                        barrier.wait()
                        if delays.get(p):time.sleep(delays[p])
                        return rpc(p,keys,fetch,stopped,*job)
                else:
                    def run_read(p,job):return rpc(p,keys,fetch,stopped,*job)
                tasks={p:pool.submit(run_read,p,job) for p,job in jobs.items()}
                reads={};statuses={}
                from R55_ACQUISITION import read_code
                for p,f in tasks.items():
                    try:reads[p]=f.result();statuses[p]='RPC_OK'
                    except Exception as exc:statuses[p]=read_code(exc)
                self.providers55=statuses
                from R56_RPC_METHODS import record as record_method
                for p,code in statuses.items():
                    record_method(self.home,p,jobs[p][0],code,time.time())
                    from R61_ACQUISITION_MAX import remember as remember_outcome
                    try:remember_outcome(self.home,p,jobs[p][0],code,time.time())
                    except (sqlite3.Error,OSError):pass
                    k=p+':'+code;self.provider_counts55[k]=self.provider_counts55.get(k,0)+1
                if kind=='census':
                    from R61_ACQUISITION_MAX import census_observation
                    self.census61=census_observation(jobs,reads,statuses)
                if len(reads)!=len(jobs):raise ValueError('RPC read incomplete')
            if kind in ('lp','census'):
                try:
                    observed={p:r['context']['slot'] for p,r in reads.items()}
                    if any(type(s) is not int or s<=0 for s in observed.values()):raise ValueError('slot')
                    self.slots58[kind]=observed
                    self.slot_samples58[kind].append(observed)
                    self.slot_samples58[kind]=self.slot_samples58[kind][-12:]
                    __import__('R59_MAX').save_slots(self.home,kind,observed,time.time())
                except (KeyError,TypeError,AttributeError,ValueError):pass
            if stopped():return {}
            progress=None
            if kind=='signatures' and target==mint:
                from R31_MINT_AGE import cursor,page_progress
                progress=page_progress(*(reads[p] for p in chosen),options.get('before'))
                # A verified page of failed signatures has no creation
                # evidence, but can be crossed without consuming tx reads.
                if progress is not None and not any(x['err'] is None for x in reads[chosen[0]]):
                    cursor(self.home,mint,now,update=progress)
                    return {pair:{'research29_status':dict(source='R29 RPC',received=now,kind=kind,value='Zgodna strona historii bez udanych transakcji; brak dowodu utworzenia')}}
            r=dict(kind=kind,pair=pair,mint=mint,received=now,reads=reads,**({k:record[k] for k in ('signature','slot','block_time','parent')} if kind=='transaction' else {}))
            if kind=='lp' and record.get('ids'):r.update(format='custody30',ids=record['ids'])
            if kind=='census':r.update(format='slice113',gpa_providers=list(chosen))
            if kind in ('signatures','transaction'):r['target']=target
            if kind=='signatures':r['before']=options.get('before');r['history57']=True
            stage='VERIFY'
            result=census_result(r,time.time(),observe_bounded=True) if kind=='census' else lp_result(r,time.time(),observe_bounded=True) if kind=='lp' else history_result(r,time.time(),self.home)
            stage='PERSIST'
            digest=persist(self.home,r)
            if kind in ('census','lp'):
                from R57_EVIDENCE import remember
                remember(self.home,r,digest)
            if kind=='transaction':
                from R30_HISTORY import index
                index(self.home,r,digest)
                from R31_MINT_AGE import index as birth_index
                birth_index(self.home,r,digest,result.get('birth'))
                from R37_MIGRATION import index as migration_index
                migration_index(self.home,r,digest,result.get('migration'))
                queue(self.home,now,ack=record)
            if kind=='signatures':
                # Keep oldest mint transactions first for creation discovery.
                common=list(reversed(result['common'])) if target==mint else result['common']
                if common:queue(self.home,now,replace=[dict(pair=pair,mint=mint,target=target,signature=s,slot=slot,block_time=stamp,parent=digest,queued=now,history57=True) for s,slot,stamp in common])
                if target==mint and progress is not None and all(x['err'] is not None or x['blockTime'] is not None for x in reads[chosen[0]]):
                    # Inconsistent provider pages are not end-of-history.
                    cursor(self.home,mint,now,update=progress)
            self.note54(kind,'BOUNDED_OBSERVATION_NOT_PASS' if result.get('exact_slot') is False else 'PARTIAL_VERIFIED')
            name='census29' if kind=='census' else 'lp29' if kind=='lp' else 'history29'
            ref=dict(source='R29 RPC',received=now,evidence_id=digest,kind=kind)
            if kind=='census':
                # Mint census is token-wide, not a pool-specific lock
                # or identity proof. Share the raw evidence among visible
                # pairs of this mint, without another GPA.
                return {p:{name:ref.copy()} for p,m in visible_ids if m==mint}
            return {pair:{name:ref}}
        except Exception as exc:
            self.note54(kind,research_code(stage,exc))
            if kind=='transaction' and record:
                try:queue(self.home,now,rotate=record)
                except Exception:pass
            return {pair:{'research29_status':dict(source='R29 RPC',received=now,kind=kind,value='Niepełny odczyt / limit / niezgodność slotów lub kont')}}

def project(q,home,now):
    q.pop('_r31_birth',None)
    q.pop('_r37_migration',None)
    q.pop('_r57_historical',None)
    try:
        from R31_MINT_AGE import replay
        birth=replay(home,q['baseToken']['address'],now)
        if birth:q['_r31_birth']=birth
    except Exception:pass

    for name in ('census29','history29','lp29'):
        q.pop('_r29_'+name,None)
        try:
            a=q.get('provenance',{}).get(name)
            if name in ('census29','lp29'):
                from R57_EVIDENCE import reference
                try:saved=reference(home,'census' if name=='census29' else 'lp',q['baseToken']['address'],q['pairAddress'],now)
                except (sqlite3.Error,OSError):saved=None
                if saved and (not a or saved['received']>a['received']):a=saved
            if not a:continue
            r=load_record(home,a['evidence_id'])
            if (r['mint'],r['received'],r['kind'])!=(q['baseToken']['address'],a['received'],a['kind']):raise ValueError('binding')
            if name in ('census29','lp29') and not fresh(r['received'],now):
                q.setdefault('_r57_historical',{})[name]=dict(received=r['received'],age_seconds=round(now-r['received']),status='EXPIRED_NOT_PASS')
                continue
            if name=='census29' and r['kind']=='census':
                c=census_result(r,now,q.get('_r31_birth'),home,observe_bounded=True)
                if r['pair']!=q['pairAddress']:c.pop('roles',None)
                q['_r29_'+name]=c
            elif r['pair']!=q['pairAddress']:raise ValueError('pool binding')
            elif name=='lp29' and r['kind']=='lp':q['_r29_'+name]=lp_result(r,now,observe_bounded=True)
            elif name=='history29' and r['kind'] in ('signatures','transaction'):
                h=history_result(r,now,home);q['_r29_'+name]=h
                if h.get('migration'):q['_r37_migration']=dict(h['migration'],received=r['received'])
        except Exception:pass

    try:
        from R37_MIGRATION import replay as replay_migration
        event=replay_migration(home,q,now)
        if event:q['_r37_migration']=event
    except Exception:pass
    q.pop('_r30_history_summary',None)
    try:
        from R30_HISTORY import summary
        v=summary(home,q['pairAddress'],q['baseToken']['address'],now)
        if v['sampled_transactions']:q['_r30_history_summary']=v
    except Exception:pass

