"""Read-only mirror of the authoritative rolling RPC admission ledger."""
import sqlite3,time
from contextlib import closing
from R11_API_LEDGER import LIMITS
RPC=('Helius','Alchemy','Chainstack')
def capacity(path,provider,units=1,now=None):
    if provider not in RPC or type(units) is not int or not 1<=units<=10:return 0
    now=time.time() if now is None else now
    try:
        if not path.exists():return min(LIMITS[provider],(20 if provider!='Chainstack' and units<10 else 30)//units)
        with closing(sqlite3.connect(path,timeout=1)) as db:
            tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if 'r15_pause' in tables and db.execute('SELECT 1 FROM r15_pause WHERE provider=? AND until>?',(provider,now)).fetchone():return 0
            if 'api_attempts' not in tables:return LIMITS[provider]
            count=db.execute('SELECT count(*) FROM api_attempts WHERE provider=? AND ts>?',(provider,now-60)).fetchone()[0]
            args=(provider,now-600)
            if 'r29_weights' in tables:
                used=db.execute('SELECT coalesce(sum(1+coalesce(w.extra,0)),0) FROM api_attempts a LEFT JOIN r29_weights w ON w.id=a.id WHERE a.provider=? AND a.ts>?',args).fetchone()[0]
                heavy=bool(db.execute('SELECT 1 FROM api_attempts a JOIN r29_weights w ON w.id=a.id WHERE a.provider=? AND a.ts>? AND w.extra=9 LIMIT 1',args).fetchone())
            else:
                used=db.execute('SELECT count(*) FROM api_attempts WHERE provider=? AND ts>?',args).fetchone()[0];heavy=False
            ceiling=10*LIMITS[provider]-(10 if provider!='Chainstack' and units<10 and not heavy else 0)
            return max(0,min(LIMITS[provider]-count,(ceiling-used)//units))
    except (OSError,sqlite3.Error):return 0
