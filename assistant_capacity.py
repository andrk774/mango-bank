"""Bounded text processing, separate from Starlette's request/transaction pool."""

import asyncio
import os
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from threading import Lock

from starlette.concurrency import run_in_threadpool

import controls
import store as s

_workers = ThreadPoolExecutor(max_workers=8, thread_name_prefix="bank-text")
_active = Counter()
_guard = Lock()


def tenant(c, req):
    actor = s.user(c, req)
    owner, _ = controls.shop(c, actor, req=req)
    return ("shop", owner["name"]) if owner else ("user", actor)


def identify(req):
    with s.db() as c:
        return tenant(c, req)


async def read(req, generate):
    """Reject excess work before submission. Never queue unbounded text work."""
    key = await run_in_threadpool(identify, req)
    if os.getenv("BANK_ASSISTANT_ENABLED", "1") != "1":
        s.error("Помощник временно отключён", 503)
    with _guard:
        if _active[key] >= 2 or sum(_active.values()) >= 8:
            s.error("Помощник занят. Повторите запрос позже", 429)
        _active[key] += 1

    def work():
        with s.db() as c:
            c.execute("PRAGMA query_only=ON")
            if tenant(c, req) != key:
                s.error("Контекст организации изменился", 409)
            return generate(c, s.user(c, req))

    def release(_):
        with _guard:
            _active[key] -= 1
            if not _active[key]:
                del _active[key]

    try:
        future = _workers.submit(work)
    except RuntimeError:
        release(None)
        s.error("Помощник временно недоступен", 503)
    # A disconnected caller does not free capacity while the thread is still running.
    future.add_done_callback(release)
    return await asyncio.wrap_future(future)
