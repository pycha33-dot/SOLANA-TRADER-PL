"""One bounded FIFO per provider in this process. SQLite limits span processes."""
from collections import deque
from threading import Condition,Lock
from contextlib import contextmanager

class Lane:
    def __init__(self):
        self.cv=Condition()
        self.pending=deque()
    @contextmanager
    def claim(self,timeout=2):
        token=object()
        with self.cv:
            if len(self.pending)>=16:raise ValueError('Kolejka API pełna')
            self.pending.append(token)
            if not self.cv.wait_for(lambda:self.pending[0] is token,timeout):
                self.pending.remove(token)
                raise ValueError('Kolejka API zajęta')
        try:yield
        finally:
            with self.cv:
                self.pending.popleft()
                self.cv.notify_all()
_lanes={}
_lock=Lock()
def lane(provider):
    with _lock:
        if provider not in _lanes:_lanes[provider]=Lane()
        return _lanes[provider]
