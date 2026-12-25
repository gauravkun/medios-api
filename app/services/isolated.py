"""Runs one job in a process of its own, with a time limit (ADR-032).

PyMuPDF holds Python's global lock while it works, so on a thread a single slow or hostile file stops every request
of the API. A process can be ended, and a crash inside it does not reach the API.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context


START_SECONDS = 60  # the start takes under a second on a normal host, but many on one with a tenth of a CPU


class Busy(TimeoutError):
    """The job was never begun, for want of a free slot or of a process, so the file is not the reason."""


def _ready(job: Callable[..., object]) -> None:
    """Runs in the new process. Receiving `job` made the process import its module."""


async def isolated[T](
    slots: asyncio.Semaphore, seconds: float, job: Callable[..., T], *args: object, wait: float | None = None
) -> T:
    """`job` must be a function at the top of a module that is quick to import. Raises TimeoutError when it takes
    too long, BrokenProcessPool when its process died, and Busy when no slot came free within `wait` seconds.
    `seconds` counts from when the process is ready: the start has a limit of its own."""
    try:
        await asyncio.wait_for(slots.acquire(), wait)
    except TimeoutError:
        raise Busy from None
    try:
        # A new process each time: its memory goes back to the host, and ending it cannot hit another request.
        pool = ProcessPoolExecutor(1, mp_context=get_context("spawn"))
        run = asyncio.get_running_loop().run_in_executor
        try:
            try:
                await asyncio.wait_for(run(pool, _ready, job), START_SECONDS)
            except TimeoutError:
                raise Busy from None
            return await asyncio.wait_for(run(pool, job, *args), seconds)
        finally:
            pool.kill_workers()
    finally:
        slots.release()
