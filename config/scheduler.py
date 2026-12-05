"""The game's background loop (turn timeouts, matchmaking, tournaments, ...) run inside the web process.

Used when there is no separate worker service (RUN_SCHEDULER_IN_WEB=1). It runs as a task on the
server's own event loop and does the database work in worker threads, so live-match messages it sends
reach players connected to this same process, which matters for the in-memory channel layer.

Only run ONE copy: one web instance with this on, or a separate `manage.py wb_worker`, never both.
"""
from __future__ import annotations

import asyncio
import logging
import time

from asgiref.sync import sync_to_async

logger = logging.getLogger("word_battle")

# The same jobs and cadence as `manage.py wb_worker`.
EVERY = {"matchmaking": 2.0, "tournaments": 5.0, "housekeeping": 300.0, "daily": 1800.0, "win_trading": 21600.0}

_started = False


def _tick(last: dict[str, float]):
    from django.db import close_old_connections
    from word_battle import tasks

    jobs = {"matchmaking": tasks.run_matchmaking, "tournaments": tasks.sweep_tournaments,
            "housekeeping": tasks.housekeeping, "daily": tasks.ensure_daily_challenge,
            "win_trading": tasks.scan_win_trading}
    close_old_connections()
    try:
        _run(tasks.sweep_turns)
        now = time.monotonic()
        for name, period in EVERY.items():
            if now - last.get(name, 0.0) >= period:
                last[name] = now
                _run(jobs[name])
    finally:
        close_old_connections()


def _run(task):
    try:
        getattr(task, "run", task)()
    except Exception:  # one failing job must never stop the loop
        logger.exception("scheduled job %s failed", getattr(task, "__name__", task))


async def _loop(interval: float = 1.0):
    last: dict[str, float] = {}
    logger.info("in-process scheduler started")
    tick = sync_to_async(_tick, thread_sensitive=False)
    while True:
        try:
            await tick(last)
        except Exception:
            logger.exception("scheduler tick failed")
        await asyncio.sleep(interval)


def start_once():
    """Start the loop on the running event loop the first time the server handles anything."""
    global _started
    if _started:
        return
    _started = True
    asyncio.get_running_loop().create_task(_loop())
