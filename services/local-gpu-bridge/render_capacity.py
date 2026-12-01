"""Host-local admission for managed editors and short-lived render jobs."""
import ctypes
from contextlib import contextmanager
import os
import threading
import time


def resource_slots():
    """Estimate additional editors from currently available memory (GiB)."""
    if os.name != 'nt':
        return None
    class MemoryStatus(ctypes.Structure):
        _fields_ = [('size', ctypes.c_uint32), ('load', ctypes.c_uint32)] + [
            (key, ctypes.c_uint64) for key in ('physical','free','commit','commit_free','virtual','virtual_free','extended')]
    memory = MemoryStatus()
    memory.size = ctypes.sizeof(memory)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(memory)):
        return None
    gib = 1024 ** 3
    slots = min((memory.free - 2*gib) // (2*gib), (memory.commit_free - 2*gib) // (4*gib))
    return max(0, slots)


class RenderCapacity:
    def __init__(self, maximum=None, probe=resource_slots):
        self.maximum = self.validate(maximum)
        self.probe = probe
        self.condition = threading.Condition()
        self.busy = set()
        self.residents = {}
        self.exclusive_jobs = {}
        self.active = set()
        self.warming = {}
        self.sample_at = 0
        self.sample = None

    @staticmethod
    def validate(value):
        if value is None:
            return None
        if type(value) is not int or not 1 <= value <= 32:
            raise ValueError('Render concurrency must be an integer from 1 to 32.')
        return value

    def configure(self, maximum):
        with self.condition:
            self.maximum = self.validate(maximum)
            self.condition.notify_all()

    def occupied(self, root, *, include_operation=True):
        with self.condition:
            return (include_operation and root in self.busy) or any(
                key[1] == root and process.poll() is None for key, process in self.residents.items()
            )

    def counts(self):
        # Caller holds the condition. A process may have exited between requests.
        self.residents = {key: process for key, process in self.residents.items() if process.poll() is None}
        self.exclusive_jobs = {key:job for key,job in self.exclusive_jobs.items() if job.poll() is None}
        used = self.active | self.residents.keys()
        now = time.monotonic()
        if now >= self.sample_at:
            self.sample = self.probe()
            self.sample_at = now + 2
        self.warming = {key: until for key, until in self.warming.items() if key in used and until > now}
        if self.sample is None:
            limit = 1
        else:
            limit = len(used) + max(0, self.sample - len(self.warming))
        if self.maximum is not None:
            limit = min(self.maximum, limit)
        return used, limit

    def status(self):
        with self.condition:
            used, limit = self.counts()
            return {'maximum':self.maximum, 'effective':limit, 'in_use':len(used)}

    def queue_limit(self):
        with self.condition:
            limit = self.maximum if self.maximum is not None else self.counts()[1]
            return max(8, 2 * limit)

    def track(self, key, process, *, exclusive=False):
        with self.condition:
            self.residents[key] = process
            if exclusive:
                self.exclusive_jobs[key] = process

    def project_available(self, root):
        if root in self.busy:
            return False
        for key, job in tuple(self.exclusive_jobs.items()):
            if key[1] != root:
                continue
            if job.poll() is None:
                return False
            del self.exclusive_jobs[key]
        return True

    @contextmanager
    def operation(self, root, key=None, *, queue=False, cancelled=lambda:False, busy_timeout=None):
        deadline = None if busy_timeout is None else time.monotonic() + busy_timeout
        with self.condition:
            while True:
                if cancelled():
                    raise ValueError('Operation cancelled.')
                used, limit = self.counts() if key is not None else ((), 0)
                available = key is None or key in used or len(used) < limit
                if self.project_available(root) and available:
                    break
                if not available and not queue:
                    if self.maximum is not None and len(used) >= self.maximum:
                        raise ValueError('Render capacity is busy. The configured concurrency limit has been reached.')
                    if self.sample is None:
                        raise ValueError('Render capacity is busy. Available host memory could not be measured.')
                    raise ValueError('Render capacity is busy. Insufficient available memory for another instance after startup reservations.')
                if deadline is not None and time.monotonic() >= deadline:
                    raise ValueError('A project operation is still in flight. Retry after it finishes.')
                self.condition.wait(1)
            self.busy.add(root)
            if key is not None:
                if key not in used:
                    # New processes may not have allocated their working set at the latest sample.
                    self.warming[key] = time.monotonic() + 15
                self.active.add(key)
        try:
            yield
        finally:
            with self.condition:
                self.busy.remove(root)
                self.active.discard(key)
                self.condition.notify_all()
