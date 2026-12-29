"""Scheduling only. The existing persistent provider claim remains authoritative."""
import sqlite3,time
from pathlib import Path
from R11_API_LEDGER import LIMITS
def remaining(path,provider='Jupiter'):
    try:
        path=Path(path)
        if not path.exists():return 10 if provider=='Jupiter' else LIMITS[provider]
        with sqlite3.connect(path,timeout=1) as db:
            tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            now=time.time()
            if 'r15_pause' in tables and db.execute("SELECT 1 FROM r15_pause WHERE provider=? AND until>?",(provider,now)).fetchone():return 0
            used=db.execute("SELECT count(*) FROM api_attempts WHERE provider=? AND ts>?",(provider,now-60)).fetchone()[0] if 'api_attempts' in tables else 0
            from R36_RATE import effective
            return max(0,(effective(db,now) if provider=='Jupiter' else LIMITS[provider])-used)
    except (OSError,sqlite3.Error):return 0
class Schedule:
    def __init__(self):
        self.sell_attempts=[];self.buy_attempts={};self.exit_cursor=0;self.sell_last={};self.sell_results={}
    def sell_budget(self,available,can_buy,now=None,ceiling=10):
        now=time.monotonic() if now is None else now
        self.sell_attempts=[t for t in self.sell_attempts if t>now-60]
        # Up to six exit requests in a rolling minute while entry is enabled.
        # If BUY is impossible, all remaining capacity may go to exits.
        return min(available,max(0,max(6,int(ceiling*.6))-len(self.sell_attempts))) if can_buy else available
    def sell_attempt(self,mint=None,partial=False):
        self.sell_attempts.append(time.monotonic());self.exit_cursor+=1
        if mint and not partial:self.sell_last[mint]=time.monotonic()
        if len(self.sell_last)>2000:self.sell_last.pop(min(self.sell_last,key=self.sell_last.get))
    def buy_attempt(self,pair):
        self.buy_attempts[pair]=time.monotonic()
        if len(self.buy_attempts)>2000:self.buy_attempts.pop(min(self.buy_attempts,key=self.buy_attempts.get))

    def eligible_sell(self,m,p,now=None):
        now=time.time() if now is None else now
        r=p.get('r8',{});v=self.sell_results.get(m,{})
        if v.get('raw')!=r.get('raw_qty') or v.get('opened')!=r.get('opened'):return True
        if p.get('r34_close_requested',0)>v.get('stamp',0):return True
        return now>=v.get('next',0)
    def feedback(self,m,p,label,ok,now=None):
        now=time.time() if now is None else now
        r=p.get('r8',{});old=self.sell_results.get(m,{})
        same=old.get('raw')==r.get('raw_qty') and old.get('opened')==r.get('opened')
        fails=0 if ok else (old.get('fails',0) if same else 0)+1
        self.sell_results[m]=dict(raw=r.get('raw_qty'),opened=r.get('opened'),stamp=now,label=label,ok=ok,fails=fails,next=now+(18 if ok else min(120,25*2**min(fails-1,3))))
        if len(self.sell_results)>2000:self.sell_results.pop(min(self.sell_results,key=lambda k:self.sell_results[k]['stamp']))
