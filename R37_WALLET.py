"""Bounded archival wallet research, not a proof of portfolio qualification.
All historical reads share the existing Helius request and work ledger.
No source result in this module is allowed to populate mandatory wallet rules.
"""
import json, sqlite3, time, datetime, re, hashlib
from contextlib import closing
from urllib.parse import quote
from R61_MARKET_SCHEMA import address
from R36_SMART import signature
from R19_DEX_REGISTRY import PROGRAMS
from R11_PAPER_QUOTES import USDC
from R19_RESERVE import WSOL

PAGE=100
MAX_PAGES=40
MONTH_CAP=300
def _month(now):return datetime.datetime.fromtimestamp(now,datetime.timezone.utc).strftime('%Y-%m')
def config(home,now):
    try:
        c=json.loads((home/'R37_HELIUS_HISTORY_FREE.json').read_text(encoding='utf-8'))
        n=c.get('free_pages')
        if c.get('month_utc')==_month(now) and c.get('no_paid_overage') is True and type(n) is int and 1<=n<=MONTH_CAP:return n
    except (OSError,ValueError,TypeError,AttributeError):pass
    return 0
def claim(home,now):
    cap=config(home,now)
    if not cap:return False
    with closing(sqlite3.connect(home/'budget.sqlite3',timeout=2)) as db,db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('CREATE TABLE IF NOT EXISTS r37_history_attempts(ts REAL)')
        db.execute('DELETE FROM r37_history_attempts WHERE ts<?',(now-32*86400,))
        n,last=db.execute('SELECT count(*),max(ts) FROM r37_history_attempts').fetchone()
        if n>=cap or (last is not None and not 180<=now-last):return False
        db.execute('INSERT INTO r37_history_attempts VALUES (?)',(now,))
        return True
def request_body(addr,start,end,cursor=None,pool=False):
    address(addr)
    opts=dict(transactionDetails='full',sortOrder='desc' if pool else 'asc',limit=PAGE,commitment='finalized',encoding='jsonParsed',maxSupportedTransactionVersion=1,filters={'blockTime':{'gte':start,'lte':end},'status':'any','tokenAccounts':'none' if pool else 'all'})
    if cursor:opts['paginationToken']=cursor
    return dict(jsonrpc='2.0',id=37,method='getTransactionsForAddress',params=[addr,opts])
def validated_page(payload,start,end,cursor=None,pool=False):
    if not isinstance(payload,dict) or payload.get('id')!=37 or payload.get('jsonrpc')!='2.0' or 'error' in payload:raise ValueError('RPC response')
    r=payload['result'];rows=r['data'];nxt=r.get('paginationToken')
    if not isinstance(rows,list) or len(rows)>PAGE:raise ValueError('page size')
    if nxt is not None and (not isinstance(nxt,str) or not re.fullmatch(r'[0-9]+:[0-9]+',nxt) or nxt==cursor or not rows):raise ValueError('cursor')
    out=[];seen=set();prev=None
    for x in rows:
        slot=x['slot'];idx=x.get('transactionIndex');t=x['blockTime'];sig=x['transaction']['signatures'][0]
        if type(slot) is not int or slot<=0 or type(idx) is not int or idx<0 or type(t) is not int or not start<=t<=end or not signature(sig) or sig in seen:raise ValueError('transaction identity')
        if x.get('confirmationStatus','finalized')!='finalized' or not isinstance(x['meta'],dict) or 'err' not in x['meta'] or not isinstance(x['transaction']['message']['accountKeys'],list):raise ValueError('transaction shape')
        k=(slot,idx)
        if prev is not None and (k>=prev if pool else k<=prev):raise ValueError('order')
        prev=k;seen.add(sig);out.append((sig,k,x))
    # A full final page with no cursor is ambiguous; never assert completeness.
    if len(rows)==PAGE and nxt is None:raise ValueError('full page without continuation')
    return out,nxt
def _balances(meta,key,owners):
    rows=meta[key]
    if not isinstance(rows,list):raise ValueError('token balances')
    out={};seen=set()
    for x in rows:
        i=x['accountIndex'];m=address(x['mint']);owner=address(x['owner']);a=x['uiTokenAmount']['amount'];d=x['uiTokenAmount']['decimals']
        if type(i) is not int or i<0 or i in seen or not isinstance(a,str) or not a.isdigit() or int(a)>=2**64 or type(d) is not int or not 0<=d<=18:raise ValueError('token balance')
        seen.add(i)
        if owner in owners:
            k=(owner,m,d);out[k]=out.get(k,0)+int(a)
    return out
def dex_instructions(msg,meta):
    """JSON-parsed top-level and CPI instructions; reject invalid CPI grouping."""
    outer=msg['instructions']
    if not isinstance(outer,list) or any(not isinstance(i,dict) for i in outer):raise ValueError('instructions')
    inner=meta.get('innerInstructions')
    if inner is None:return outer
    if not isinstance(inner,list):raise ValueError('inner instructions')
    result=list(outer);seen=set()
    for group in inner:
        idx=group['index'];items=group['instructions']
        if type(idx) is not int or not 0<=idx<len(outer) or idx in seen or not isinstance(items,list) or any(not isinstance(i,dict) for i in items):raise ValueError('CPI group')
        seen.add(idx);result.extend(items)
    return result

def observed_swaps(tx,pair=None,mint=None,wallet=None):
    """Only two-sided SPL balance changes in a known DEX transaction.
    This is candidate discovery, not proof of attribution or all costs."""
    try:
        meta=tx['meta'];msg=tx['transaction']['message']
        if meta['err'] is not None:return []
        keys=msg['accountKeys'];signers={address(x['pubkey']) for x in keys if x.get('signer') is True}
        if wallet:signers &= {wallet}
        if not signers:return []
        instructions=dex_instructions(msg,meta)
        if not any(i.get('programId') in PROGRAMS and (pair is None or pair in i.get('accounts',[])) for i in instructions):return []
        pre=_balances(meta,'preTokenBalances',signers);post=_balances(meta,'postTokenBalances',signers)
        out=[]
        for w in signers:
            delta={k[1:]:post.get(k,0)-pre.get(k,0) for k in pre.keys()|post.keys() if k[0]==w and post.get(k,0)!=pre.get(k,0)}
            if len(delta)!=2 or len({k[0] for k in delta})!=2:continue
            base=[k for k in delta if k[0] not in (USDC,WSOL)]
            cash=[k for k in delta if k[0] in (USDC,WSOL)]
            if len(base)!=1 or len(cash)!=1:continue
            b,c=base[0],cash[0];dq,dc=delta[b],delta[c]
            if mint and b[0]!=mint or dq*dc>=0:continue
            fee=meta.get('fee')
            if type(fee) is not int or fee<0:continue
            out.append(dict(wallet=w,mint=b[0],quote=c[0],token_raw=dq,quote_raw=dc,token_decimals=b[1],quote_decimals=c[1],pre_raw=pre.get((w,*b),0),post_raw=post.get((w,*b),0),fee_lamports=fee,signature=tx['transaction']['signatures'][0],time=tx['blockTime']))
        return out
    except (ValueError,KeyError,TypeError,AttributeError,IndexError):return []
def closed_sample(transactions,wallet):
    # Diagnostic only. Distinct quote units; unknown movements break continuity.
    cycles={};closed={USDC:[],WSOL:[]};principal={USDC:[],WSOL:[]};spent={};counts={USDC:0,WSOL:0};unknown=failed=resets=0
    fees=fee_missing=fee_other=neutral=unchanged_mints=0
    for tx in transactions:
        # Fee payer is the first signer; a wallet can be a trader without
        # paying the fee. Do not assign someone else's fee to this wallet.
        try:
            payer=tx['transaction']['message']['accountKeys'][0]
            fee=tx['meta']['fee']
            if payer.get('signer') is not True or type(fee) is not int or fee<0:raise ValueError('fee')
            if address(payer['pubkey'])==wallet:fees+=fee
            else:fee_other+=1
        except (ValueError,TypeError,KeyError,AttributeError,IndexError):fee_missing+=1
        trades=observed_swaps(tx,wallet=wallet)
        if len(trades)!=1 or trades[0]['quote_decimals']!={USDC:6,WSOL:9}.get(trades[0]['quote']):
            if isinstance(tx,dict) and isinstance(tx.get('meta'),dict) and tx['meta'].get('err') is not None:
                # Failed Solana execution rolls back SPL state. Fee still missing
                # from gross sample, so this is not net PnL or qualification.
                failed+=1
                continue
            unknown+=1
            # Never confuse a non-swap with a change in token inventory.
            # Only preserve diagnostic SPL continuity when both validated lists
            # explicitly contain the same positive balances for this wallet.
            # Native SOL, USD valuation and other costs remain unqualified.
            try:
                pre=_balances(tx['meta'],'preTokenBalances',{wallet});post=_balances(tx['meta'],'postTokenBalances',{wallet})
                if pre and pre==post and all(pre.get((wallet,m,p[3]))==p[0] for m,p in cycles.items()):
                    neutral+=1;continue
                for m,p in list(cycles.items()):
                    mk=(wallet,m,p[3]);qk=(wallet,p[2],{USDC:6,WSOL:9}[p[2]])
                    if pre.get(mk)==post.get(mk)==p[0] and qk in pre and qk in post and pre[qk]==post[qk]:
                        unchanged_mints+=1
                    else:
                        resets+=1;cycles.pop(m)
                continue
            except (ValueError,TypeError,KeyError,AttributeError,IndexError):pass
            resets+=len(cycles);cycles.clear();continue
        t=trades[0];m=t['mint'];q=t['quote'];dq=t['token_raw'];dc=t['quote_raw'];counts[q]+=1
        p=cycles.get(m)
        if dq>0 and t['pre_raw']==0:p=(0,0,q,t['token_decimals']);spent[m]=0
        if p is None or p[0]!=t['pre_raw'] or p[0]+dq!=t['post_raw'] or p[2:]!=(q,t['token_decimals']):
            if m in cycles:resets+=1
            cycles.pop(m,None);continue
        qty,flow=p[0]+dq,p[1]+dc
        if dq>0:spent[m]=spent.get(m,0)-dc
        if qty==0 and dq<0:closed[q].append(flow);principal[q].append((spent.pop(m,0),flow));cycles.pop(m,None)
        else:cycles[m]=(qty,flow,q,t['token_decimals'])
    def gross_sample(values):
        peak=total=drawdown=0
        for value in values:
            total+=value;peak=max(peak,total);drawdown=max(drawdown,peak-total)
        return dict(closed_cycles=len(values),win_pct=(100*sum(v>0 for v in values)/len(values) if values else None),cumulative_gross_drawdown_raw=(drawdown if values else None),qualified=False)
    return dict(analysis_version=59,gross_deployed59={('USDC' if q==USDC else 'WSOL'):__import__('R59_MAX').closed_stats(principal[q]) for q in (USDC,WSOL)},gross_closed_sample57={'USDC':gross_sample(closed[USDC]),'WSOL':gross_sample(closed[WSOL])},partial_unchanged_mint_cycles=unchanged_mints,neutral_spl_transactions=neutral,observed_fee_lamports=fees,fee_attribution_missing=fee_missing,fee_other_payer=fee_other,open_observed_cycles=len(cycles),observed_closed_usdc_cycles=len(closed[USDC]),gross_usdc_raw=sum(closed[USDC]),gross_positive_cycles=sum(x>0 for x in closed[USDC]),observed_closed_wsol_cycles=len(closed[WSOL]),gross_wsol_raw=sum(closed[WSOL]),gross_positive_wsol_cycles=sum(x>0 for x in closed[WSOL]),classified_usdc=counts[USDC],classified_wsol=counts[WSOL],unclassified_transactions=unknown,failed_transactions=failed,continuity_resets=resets,qualified=False)

def archived_sample(db,wallet,start,pages,status):
    rows=db.execute('SELECT body,digest FROM archive WHERE wallet=? AND start=? ORDER BY slot,idx',(wallet,start))
    transactions=[]
    for body,digest in rows:
        if hashlib.sha256(body.encode()).hexdigest()!=digest:raise ValueError('archive digest')
        transactions.append(json.loads(body))
    stats=closed_sample(transactions,wallet)
    return dict(stats,archive_start=start,pages=pages,archive_complete=status=='PAGES_COMPLETE',archive_truncated=status=='TRUNCATED')

def select_job(db,now):
    rows=db.execute("SELECT j.wallet,j.start,j.end,j.cursor,j.pages,j.stamp,r.body FROM jobs j LEFT JOIN results r ON r.wallet=j.wallet WHERE status='PENDING' AND NOT EXISTS (SELECT 1 FROM r42_retry t WHERE t.wallet=j.wallet AND t.start=j.start AND t.until_ts>?)",(now,)).fetchall()
    if not rows:return None
    def rank(row):
        try:stats=json.loads(row[-1] or '{}')
        except (ValueError,TypeError):stats={}
        if not isinstance(stats,dict) or stats.get('archive_start')!=row[1]:stats={}
        def count(k):
            n=stats.get(k,0)
            return n if type(n) is int and n>=0 else 0
        closed=count('observed_closed_usdc_cycles')+count('observed_closed_wsol_cycles')
        recognized=count('classified_usdc')+count('classified_wsol')
        pages=row[4]
        # Prioritize actual observed closed cycles before raw swap counts.
        # This is archive scheduling, never evidence of profit or eligibility.
        # Finish deep archives with observed swaps before starting another
        # broad sample. The fourth-page fairness and retry rules still apply.
        lane=-1 if pages>=22 and recognized else 0 if closed else 1 if recognized else 2 if pages<2 else 3
        # Prioritize realistic 30-day completion over endlessly deep but
        # dense archives. Estimate only from existing ascending pages.
        # Missing archive timestamps retain the original scheduling.
        try:
            last=db.execute('SELECT body FROM archive WHERE wallet=? AND start=? ORDER BY slot DESC,idx DESC LIMIT 1',(row[0],row[1])).fetchone()
            t=json.loads(last[0])['blockTime'] if last else None
            if type(t) is int and pages>=3 and row[1]<t<=row[2]:
                projected=pages*(row[2]-row[1])/(t-row[1])
                if projected>MAX_PAGES*2 and pages<MAX_PAGES-2:lane=max(lane,3)
                elif projected<=MAX_PAGES and recognized:lane=-2
        except (sqlite3.Error,ValueError,TypeError,KeyError,IndexError):pass
        return lane,-pages if lane<2 else pages,-closed,row[5],row[0]
    # Every fourth saved page returns to least recently served, including
    # low-yield wallets; never lose a cursor or mark an archive complete.
    total=db.execute('SELECT coalesce(sum(pages),0) FROM jobs').fetchone()[0]
    row=min(rows,key=(lambda r:(r[5],r[0])) if total%4==3 else rank)
    return row[:5]

class Research:
    def __init__(self,home):
        self.home=home;self.cursor=0;self.note='Oczekiwanie na odczyt';self.lock=__import__('threading').Lock()
    def due(self,now):
        cap=config(self.home,now)
        if not cap:return False
        try:
            with closing(sqlite3.connect(self.home/'budget.sqlite3',timeout=1)) as db:
                n,last=db.execute('SELECT count(*),max(ts) FROM r37_history_attempts WHERE ts>?',(now-32*86400,)).fetchone()
                if n>=cap or (last is not None and not 180<=now-last):return False
        except sqlite3.OperationalError:pass
        except sqlite3.Error:return False
        from R48_RPC_BUDGET import capacity
        return capacity(self.home/'budget.sqlite3','Helius',10,now)>0
    def status(self):
        aggregate={}
        try:
            with closing(sqlite3.connect(self.home/'r37_wallet.sqlite3',timeout=1)) as db:
                rows=db.execute('SELECT status,count(*) FROM jobs GROUP BY status').fetchall()
                progress=db.execute("SELECT coalesce(sum(pages),0),coalesce(max(CASE WHEN status='PENDING' THEN pages ELSE 0 END),0) FROM jobs").fetchone()
                try:
                    report=None
                    for body,start in db.execute("SELECT r.body,j.start FROM results r JOIN jobs j ON j.wallet=r.wallet WHERE j.status!='INVALID_ARCHIVE' ORDER BY r.stamp DESC"):
                        try:cached=json.loads(body)
                        except (ValueError,TypeError):continue
                        if isinstance(cached,dict) and cached.get('archive_start')==start:report=(body,);break
                except (sqlite3.Error,ValueError,TypeError,AttributeError):report=None
                try:
                    keys=('classified_usdc','classified_wsol','observed_closed_usdc_cycles','observed_closed_wsol_cycles','unclassified_transactions','failed_transactions','observed_fee_lamports','fee_attribution_missing','fee_other_payer','open_observed_cycles','neutral_spl_transactions','partial_unchanged_mint_cycles')
                    aggregate={k:0 for k in keys};aggregate['wallets_with_sample']=0
                    rows2=db.execute("SELECT r.body,j.start FROM results r JOIN jobs j ON j.wallet=r.wallet WHERE j.status!='INVALID_ARCHIVE'")
                    for body,start in rows2:
                        try:a=json.loads(body)
                        except (ValueError,TypeError):continue
                        if not isinstance(a,dict) or a.get('archive_start')!=start:continue
                        aggregate['wallets_with_sample']+=1
                        for k in keys:
                            v=a.get(k)
                            if type(v) is int and v>=0:aggregate[k]+=v
                except (sqlite3.Error,ValueError,TypeError):aggregate={}
        except sqlite3.Error:rows=[];report=None;progress=(0,0)
        now=time.time();cap=config(self.home,now)
        try:
            with closing(sqlite3.connect(self.home/'budget.sqlite3',timeout=1)) as db:
                used=db.execute('SELECT count(*) FROM r37_history_attempts WHERE ts>?',(now-32*86400,)).fetchone()[0]
        except sqlite3.Error:used=0
        archive_counts=dict(rows)
        qualification50={'complete_archives':archive_counts.get('PAGES_COMPLETE',0),'pending_archives':archive_counts.get('PENDING',0),'truncated_archives':archive_counts.get('TRUNCATED',0),'unclassified_transactions':aggregate.get('unclassified_transactions'), 'missing':['opening_equity_usd','complete_transaction_classification','historical_asset_prices_usd','net_roi_30d','net_win_rate','equity_drawdown','verified_live_signal']}
        return {'qualification50':qualification50,'archived_pages':progress[0],'leading_pending_pages':progress[1],'used_pages':used,'remaining_pages':max(0,cap-used),'history_credit_estimate':10*used,'last_sample':json.loads(report[0]) if report else None,'samples_total':aggregate,'config_pages':cap,'budget_confirmed':cap>0,'budget_month_utc':_month(now) if cap else None,'wallets':dict(rows),'note':self.note if config(self.home,time.time()) else 'Brak potwierdzonego budżetu stron Helius Free — historia wyłączona','qualifying_wallets':0}
    def seed_gecko(self,report,now):
        """Untrusted candidates only; never qualifies a wallet or signal."""
        if not config(self.home,now) or not self.lock.acquire(False):return 0
        try:
            if not __import__('R40_SMART').valid_report(report,now):return 0
            v=report['value'];address(v['pair']);address(v['mint'])
            makers={}
            for e in v.get('events',[]):
                if e.get('side')=='buy' and signature(e.get('signature')) and 0<=now-e['timestamp']<=900:makers.setdefault(address(e['maker']),[]).append(e['timestamp'])
            end=int(now);added=0
            with closing(sqlite3.connect(self.home/'r37_wallet.sqlite3',timeout=2)) as db,db:
                db.execute('CREATE TABLE IF NOT EXISTS jobs(wallet TEXT PRIMARY KEY,start INT,end INT,cursor TEXT,pages INT,status TEXT,stamp REAL)')
                db.execute('DELETE FROM jobs WHERE end<?',(now-3*86400,))
                for w in sorted(makers,key=lambda w:(-len(makers[w]),-max(makers[w]),w)):
                    if db.execute('SELECT count(*) FROM jobs').fetchone()[0]>=12:break
                    added+=db.execute('INSERT OR IGNORE INTO jobs VALUES (?,?,?,NULL,0,?,?)',(w,end-30*86400,end,'PENDING',now)).rowcount
            return added
        except (ValueError,TypeError,KeyError,AttributeError,sqlite3.Error):return 0
        finally:self.lock.release()
    def collect(self,candidates,keys,fetch,stopped):
        if 'Helius' not in keys or stopped():return {}
        now=time.time()
        if not config(self.home,now):
            self.note='Historia Helius: brak lokalnego potwierdzenia budżetu Free';return {}
        if not self.lock.acquire(False):return {}
        try:return self._collect(candidates,keys,fetch,stopped,now)
        except (ValueError,KeyError,TypeError,AttributeError,sqlite3.Error,OSError,IndexError):
            self.note='Historia Helius: brak poprawnego odczytu / limit / VETO';return {}
        finally:self.lock.release()
    def _collect(self,candidates,keys,fetch,stopped,now):
        with closing(sqlite3.connect(self.home/'r37_wallet.sqlite3',timeout=2)) as db:
            db.executescript('CREATE TABLE IF NOT EXISTS jobs(wallet TEXT PRIMARY KEY,start INT,end INT,cursor TEXT,pages INT,status TEXT,stamp REAL); CREATE TABLE IF NOT EXISTS archive(wallet TEXT,start INT,sig TEXT,slot INT,idx INT,body TEXT,digest TEXT,PRIMARY KEY(wallet,start,sig)); CREATE TABLE IF NOT EXISTS cursors(wallet TEXT,start INT,cursor TEXT,PRIMARY KEY(wallet,start,cursor)); CREATE TABLE IF NOT EXISTS results(wallet TEXT PRIMARY KEY,stamp REAL,body TEXT);')
            # Keep recent diagnostic archives only, cap distinct wallet jobs.
            with db:
                db.execute('DELETE FROM archive WHERE start<?',(now-33*86400,))
                db.execute('DELETE FROM cursors WHERE start<?',(now-33*86400,))
                db.execute('DELETE FROM jobs WHERE end<?',(now-3*86400,))
                db.execute('DELETE FROM results WHERE stamp<?',(now-3*86400,))
            db.execute('CREATE TABLE IF NOT EXISTS r42_retry(wallet TEXT,start INT,until_ts REAL,PRIMARY KEY(wallet,start))')
            with db:db.execute('DELETE FROM r42_retry WHERE until_ts<=?',(now,))
            # Reanalyse saved history offline, no new API requests. One legacy
            # archive per opportunity; leave corrupt archives unqualified.
            for w,st,p,stat,body in db.execute("SELECT j.wallet,j.start,j.pages,j.status,r.body FROM jobs j LEFT JOIN results r ON r.wallet=j.wallet WHERE j.pages>0 ORDER BY j.pages DESC").fetchall():
                try:cached=json.loads(body) if body else {}
                except (ValueError,TypeError):cached={}
                if isinstance(cached,dict) and cached.get('analysis_version')==59 and cached.get('archive_start')==st and cached.get('pages')==p:continue
                if stat=='INVALID_ARCHIVE':continue
                try:stats=archived_sample(db,w,st,p,stat)
                except (ValueError,KeyError,TypeError,AttributeError,ArithmeticError,IndexError):
                    # Preserve the raw archive for inspection. Never reuse
                    # invalid evidence and never stall unrelated jobs.
                    with db:
                        db.execute("UPDATE jobs SET status='INVALID_ARCHIVE' WHERE wallet=? AND start=?",(w,st))
                        db.execute('DELETE FROM results WHERE wallet=?',(w,))
                    continue
                with db:db.execute('INSERT OR REPLACE INTO results VALUES (?,?,?)',(w,now,json.dumps(stats,allow_nan=False)))
                break
            job=select_job(db,now)
            if job is None and db.execute("SELECT 1 FROM jobs WHERE status='PENDING' LIMIT 1").fetchone():return {}
            # Alternate wallet history and independent discovery when work exists.
            self.cursor+=1
            pool=job is None
            if pool:
                if not candidates:return {}
                c=candidates[(self.cursor//3)%len(candidates)];pair=address(c['pairAddress']);mint=address(c['baseToken']['address'])
                subject=pair;end=int(now);start=end-900;cursor=None
            else:
                subject,start,end,cursor,pages=job
            if fetch is __import__('R19_CONNECTION').request:
                from R48_RPC_BUDGET import capacity
                if capacity(self.home/'budget.sqlite3','Helius',10,now)==0:
                    self.note='Historia Helius: oczekiwanie na ważony budżet RPC';return {}
            if stopped() or not claim(self.home,now):return {}
            if stopped():return {}
            try:
                raw=fetch('https://mainnet.helius-rpc.com/?api-key='+quote(keys['Helius']['key'],safe=''),body=request_body(subject,start,end,cursor,pool))
                if stopped():return {}
                rows,nxt=validated_page(raw,start,end,cursor,pool)
            except (ValueError,KeyError,TypeError,AttributeError,OSError,IndexError):
                if not pool:
                    with db:db.execute('INSERT OR REPLACE INTO r42_retry VALUES (?,?,?)',(subject,start,now+900))
                raise
            if pool:
                events=[e for _,_,x in rows for e in observed_swaps(x,pair,mint) if e['token_raw']>0]
                with db:
                    for wallet in sorted({e['wallet'] for e in events}):
                        if db.execute('SELECT count(*) FROM jobs').fetchone()[0]>=12:break
                        db.execute('INSERT OR IGNORE INTO jobs VALUES (?,?,?,NULL,0,?,?)',(wallet,end-30*86400,end,'PENDING',now))
                self.note='Helius: zaobserwowane zakupy '+str(len(events))+'; portfele oczekują na pełne dane'
                return {pair:{'wallet37_report':{'source':'Helius R37 (próbka)','received':time.time(),'value':{'mint':mint,'pair':pair,'events':events,'qualified':False}}}}
            with db:
                last=db.execute('SELECT slot,idx FROM archive WHERE wallet=? AND start=? ORDER BY slot DESC,idx DESC LIMIT 1',(subject,start)).fetchone()
                if rows and last and rows[0][1]<=tuple(last):raise ValueError('overlap')
                if nxt and db.execute('SELECT 1 FROM cursors WHERE wallet=? AND start=? AND cursor=?',(subject,start,nxt)).fetchone():raise ValueError('cursor loop')
                for sig,(slot,idx),x in rows:
                    body=json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False)
                    db.execute('INSERT INTO archive VALUES (?,?,?,?,?,?,?)',(subject,start,sig,slot,idx,body,hashlib.sha256(body.encode()).hexdigest()))
                if nxt:db.execute('INSERT INTO cursors VALUES (?,?,?)',(subject,start,nxt))
                status='PENDING' if nxt and pages+1<MAX_PAGES else 'TRUNCATED' if nxt else 'PAGES_COMPLETE'
                db.execute('UPDATE jobs SET cursor=?,pages=?,status=?,stamp=? WHERE wallet=?',(nxt,pages+1,status,now,subject))
            stats=archived_sample(db,subject,start,pages+1,status)
            with db:db.execute('INSERT OR REPLACE INTO results VALUES (?,?,?)',(subject,now,json.dumps(stats,allow_nan=False)))
            self.note='Helius: strony portfela '+str(pages+1)+'/'+str(MAX_PAGES)+'; '+status+'; cykle USDC '+str(stats['observed_closed_usdc_cycles'])+' / WSOL '+str(stats['observed_closed_wsol_cycles'])+' (próbki brutto, brak pełnego ROI/DD)'
        return {}
