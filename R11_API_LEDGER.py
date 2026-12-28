import sqlite3,time
from urllib.parse import urlsplit
HOSTS={'mainnet.helius-rpc.com':'Helius','solana-mainnet.g.alchemy.com':'Alchemy','api.jup.ag':'Jupiter','public-api.birdeye.so':'Birdeye','api.gopluslabs.io':'GoPlus','api.rugcheck.xyz':'RugCheck','api.geckoterminal.com':'GeckoTerminal','api.dexscreener.com':'DexScreener'}
LIMITS={'Helius':3,'Alchemy':3,'Jupiter':60,'Birdeye':10,'GoPlus':10,'RugCheck':10,'GeckoTerminal':8,'DexScreener':30}
def claim(path,provider,units=1,reserve_census=False,jupiter_key=None,transport=False,paprika_keyless=False):
    if provider not in LIMITS:raise ValueError('Nieznane API')
    if type(units) is not int or not 1<=units<=10:raise ValueError('Limit API')
    now=time.time()
    with sqlite3.connect(path,timeout=3) as db:
        db.execute('PRAGMA synchronous=FULL')
        db.execute('BEGIN IMMEDIATE')
        db.execute('CREATE TABLE IF NOT EXISTS api_attempts(id INTEGER PRIMARY KEY,provider TEXT NOT NULL,ts REAL NOT NULL)')
        db.execute('CREATE INDEX IF NOT EXISTS api_attempts_idx ON api_attempts(provider,ts)')
        from R15_API import check
        check(db,provider,now)
        cap=LIMITS[provider]
        if provider=='Jupiter':
            from R36_RATE import effective
            cap=effective(db,now,jupiter_key if transport else None)
            if transport and db.execute("SELECT 1 FROM api_attempts WHERE provider='Jupiter' AND ts>? LIMIT 1",(now-1,)).fetchone():raise ValueError('Limit API')
        if provider=='DexPaprika' and paprika_keyless and db.execute("SELECT 1 FROM api_attempts WHERE provider='DexPaprika' AND ts>? LIMIT 1",(now-300,)).fetchone():raise ValueError('Limit API')
        if db.execute('SELECT count(*) FROM api_attempts WHERE provider=? AND ts>?',(provider,now-60)).fetchone()[0]>=cap:raise ValueError('Limit API')
        # Additional conservative local work budget, not the provider's billing meter.
        # Over ten minutes, expensive new RPC consumes capacity reserved for old calls.
        if provider in ('Helius','Alchemy','Chainstack'):
            db.execute('CREATE TABLE IF NOT EXISTS r29_weights (id INTEGER PRIMARY KEY, extra INTEGER NOT NULL)')
            used=db.execute('SELECT coalesce(sum(1+coalesce(w.extra,0)),0) FROM api_attempts a LEFT JOIN r29_weights w ON w.id=a.id WHERE a.provider=? AND a.ts>?',(provider,now-600)).fetchone()[0]
            ceiling=10*LIMITS[provider]
            # Reserve capacity for a scheduled GPA rather than exhausting the
            # rolling budget on ordinary reads. No quota increase.
            if reserve_census and provider in ('Helius','Alchemy') and units<10:
                gpa=db.execute('SELECT 1 FROM api_attempts a JOIN r29_weights w ON w.id=a.id WHERE a.provider=? AND a.ts>? AND w.extra=9 LIMIT 1',(provider,now-600)).fetchone()
                if not gpa:ceiling-=10
            if used+units>ceiling:raise ValueError('Limit API')
        ident=db.execute('INSERT INTO api_attempts(provider,ts) VALUES(?,?)',(provider,now)).lastrowid
        if provider in ('Helius','Alchemy','Chainstack'):
            if units>1:db.execute('INSERT OR REPLACE INTO r29_weights VALUES (?,?)',(ident,units-1))
            else:db.execute('DELETE FROM r29_weights WHERE id=?',(ident,))
            db.execute('DELETE FROM r29_weights WHERE id IN (SELECT id FROM api_attempts WHERE ts<?)',(now-86400,))
        db.execute("DELETE FROM api_attempts WHERE (provider!='DexCheck' AND ts<?) OR (provider='DexCheck' AND ts<?)",(now-86400,now-31*86400))

HOSTS['api.dexpaprika.com']='DexPaprika'
LIMITS.update(DexPaprika=3,Chainstack=3,Raydium=1,Meteora=1)
HOSTS.update({'api-v3.raydium.io':'Raydium','dlmm.datapi.meteora.ag':'Meteora'})
def provider_for(url):
    p=urlsplit(url)
    if p.scheme!='https':raise ValueError('HTTPS required')
    if p.hostname and p.hostname.endswith('.chainstack.com'):
        from R19_SEVEN import chain_url
        chain_url(url);return 'Chainstack'
    return HOSTS.get(p.hostname)
