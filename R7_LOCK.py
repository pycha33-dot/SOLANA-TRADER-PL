"""Process-owned lock; legacy marker is respected, never silently removed."""
import os
from contextlib import contextmanager
@contextmanager
def instance(home):
    p=home/'instance.r7.lock'
    with p.open('a+b') as f:
        f.seek(0)
        if os.name=='nt':
            import msvcrt
            msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        marker=home/'running.lock'
        if marker.exists() and marker.read_bytes()==b'R7\n':
            marker.unlink()
        fd=os.open(marker,os.O_CREAT|os.O_EXCL|os.O_WRONLY)
        try:
            os.write(fd,b'R7\n');os.close(fd)
            yield
        finally:
            marker.unlink()
