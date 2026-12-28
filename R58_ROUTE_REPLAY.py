"""Two independent offline VM workers sharing exactly one immutable snapshot."""
import time
from concurrent.futures import ThreadPoolExecutor

def replay(h,ids,responses,received,stopped,runner=None,clock=time.time):
    if runner is None:
        from R28_ROUTE_HINT import run_local as runner
    if stopped() or not 0<=clock()-received<=24:
        return None,None,'ROUTE_REPLAY_WINDOW_UNAVAILABLE'
    from R28_ROUTE_HINT import reset_worker_status,worker_status
    def work():
        reset_worker_status()
        try:return runner(h,ids,responses,received,stopped),worker_status()
        except Exception:return None,'WORKER_EXCEPTION'
    with ThreadPoolExecutor(max_workers=2) as pool:
        tasks=[pool.submit(work) for _ in range(2)]
        results=[]
        for task in tasks:
            try:results.append(task.result())
            except Exception:results.append((None,'WORKER_EXCEPTION'))
    (a,code_a),(b,code_b)=results
    suffix=''.join(':'+c for c in (code_a,code_b) if c)
    if stopped() or not 0<=clock()-received<=30:return None,None,'ROUTE_REPLAY_EXPIRED_OR_STOP'
    if a is None and b is None:return None,None,'ROUTE_BOTH_VM_FAILED'+suffix
    if a is None or b is None:return a or b,None,'ROUTE_ONE_VM_FAILED'+suffix
    if a!=b:return a,None,'ROUTE_REPLAY_OUTPUT_MISMATCH'
    return a,b,'ROUTE_LOCAL_REPLAY_VERIFIED_NOT_PASS'
