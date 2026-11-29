"""Owner-only offline maintenance. No network admission, scheduler, or replacement tasks.

An on-disk hold is checked BEFORE normal serve constructs any runtime objects.
The held server owns both lifecycle locks and only publishes status/waits for stop.
Stop-only and resume are explicit OFFLINE commands, never provider message handlers.
"""
from pathlib import Path
import os
import time
from contextlib import contextmanager
from .platform.locks import SingleInstance
from .store import read_json, atomic_json, Store, utcnow
from .maintenance import task_update_safe

HOLD = 'maintenance-hold.json'

@contextmanager
def locks(root):
    owned = []
    try:
        for name in ('supervise.lock', 'daemon.lock'):
            lock = SingleInstance(Path(root) / name)
            if not lock.acquire():
                raise RuntimeError('lifecycle lock busy: ' + name)
            owned.append(lock)
        yield
    finally:
        for lock in reversed(owned):
            lock.release()

def held_serve(root):
    root = Path(root)
    with locks(root):
        if not (root / HOLD).is_file():
            raise RuntimeError('persistent hold required')
        while not (root / 'stop').exists():
            atomic_json(root / 'maintenance-status.json', {
                'pid': os.getpid(), 'at': utcnow(), 'maintenance': True,
                'accept_tasks': False, 'scheduler_started': False,
                'owner_inputs_started': False, 'locks': ['supervise.lock', 'daemon.lock']})
            time.sleep(.1)
    return 0

def validate_identity(task, tid, thread):
    if (not task or task.get('id') != tid or task.get('session') != thread
            or (task.get('native') or {}).get('thread_id', thread) != thread
            or task.get('spec', {}).get('orchestration') != 'native'):
        raise RuntimeError('task/native thread identity mismatch')

def stop_only(engine, tid, thread, request_id):
    """Caller owns offline lifecycle locks. Only this task can reach native.step."""
    from . import native
    task = engine.store.load(tid)
    validate_identity(task, tid, thread)
    # Suppress ALL scheduling, including the callback from reconciliation.
    engine.schedule = lambda: None
    result = engine.reconcile_native_stop(tid, task['peer'], request_id)
    if result != 'queued':
        raise RuntimeError('stop-only refused: ' + str(result))
    try:
        current = engine.store.load(tid)
        if not current.get('native_cleanup_only'):
            raise RuntimeError('cleanup-only invariant failed')
        native.step(engine, tid)
    finally:
        if engine.owner_inputs:
            engine.owner_inputs.close()
    current = engine.store.load(tid)
    validate_identity(current, tid, thread)
    if not task_update_safe(current):
        raise RuntimeError('fresh native stop/idle unconfirmed; hold retained')
    return current

def resume_same(engine, tid, thread, message_id):
    task = engine.store.load(tid)
    validate_identity(task, tid, thread)
    if not task_update_safe(task) or task.get('native_quarantine'):
        raise RuntimeError('confirmed native stop required before resume')
    if task.get('state') not in ('blocked', 'needs_user'):
        raise RuntimeError('task is not resumable')
    engine.schedule = lambda: None
    engine.intake_message(tid, message_id, '{"taskd":"resume"}')
    current = engine.store.load(tid)
    validate_identity(current, tid, thread)
    return current
