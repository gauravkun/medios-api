"""Runs one job in a process of its own, with a time limit (ADR-032).

PyMuPDF holds Python's global lock while it works, so on a thread a single slow or hostile file stops every request
of the API. A process can be ended, and a crash inside it does not reach the API.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context


async def isolated[T](slots: asyncio.Semaphore, seconds: float, job: Callable[..., T], *args: object) -> T:
    """`job` must be a function at the top of a module that is quick to import. Raises TimeoutError when it takes
    too long and BrokenProcessPool when its process died; the wait for a free slot does not count."""
    async with slots:
        # A new process each time: its memory goes back to the host, and ending it cannot hit another request.
        pool = ProcessPoolExecutor(1, mp_context=get_context("spawn"))
        try:
            return await asyncio.wait_for(asyncio.get_running_loop().run_in_executor(pool, job, *args), seconds)
        finally:
            pool.kill_workers()
