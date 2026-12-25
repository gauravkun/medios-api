"""Opening uploads in a process of their own: what the time limit covers, and whose turn it is. No network or DB."""

from __future__ import annotations

import asyncio
import gc
import os
import time

import pymupdf
import pytest
from fastapi import HTTPException

os.environ.setdefault("MONGO_URL", "mongodb://127.0.0.1:27017")
os.environ.setdefault("DB_NAME", "medios_unit_test")

from app.services import isolated as I  # noqa: E402
from app.services import pages as P  # noqa: E402

pytestmark = pytest.mark.unit


def small_pdf(pages: int = 1) -> bytes:
    doc = pymupdf.open()
    for _ in range(pages):
        doc.new_page().insert_text((72, 72), "Synthetic page")
    return doc.tobytes()


def heavy_pdf(draws: int) -> bytes:
    """A small file with one page that takes long to draw: the same large picture over and over."""
    doc = pymupdf.open()
    page = doc.new_page()
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 4000, 4000), False)
    pix.clear_with(200)
    page.insert_image(page.rect, stream=pix.tobytes("png"))
    xref = page.get_contents()[0]
    doc.update_stream(xref, doc.xref_stream(xref) * draws)
    return doc.tobytes(deflate=True)


@pytest.fixture
def files(monkeypatch):
    """Two doctors with one ordinary and one very slow file each. New slots, because each test has its own loop."""
    content = {"small": small_pdf(), "slow": heavy_pdf(draws=20_000)}
    monkeypatch.setattr(P, "get_object", lambda path: (content[path.rsplit("/", 1)[1].split("-")[0]], "x"))
    monkeypatch.setattr(P, "_slots", asyncio.Semaphore(2))


def outcome(result: object) -> object:
    return (result.status_code, result.detail) if isinstance(result, HTTPException) else result.total  # type: ignore[attr-defined]


async def after(seconds: float, path: str, finished: list[str] | None = None) -> tuple[object, float]:
    await asyncio.sleep(seconds)
    started = time.perf_counter()
    try:
        result: object = await P.load_pages(path)
    except HTTPException as ex:
        result = ex
    if finished is not None:
        finished.append(path)
    return outcome(result), time.perf_counter() - started


def test_the_time_limit_starts_when_the_process_is_ready(tmp_path, monkeypatch):
    """On a small host the start alone takes many seconds; that is not the fault of the file."""
    (tmp_path / "slow_to_import.py").write_text(
        "import multiprocessing, time\n"
        "if multiprocessing.parent_process():\n    time.sleep(2)\n"
        "def job(word):\n    return word.upper()\n"
    )
    monkeypatch.syspath_prepend(tmp_path)
    import slow_to_import  # type: ignore[import-not-found]

    assert asyncio.run(I.isolated(asyncio.Semaphore(1), 1.5, slow_to_import.job, "read")) == "READ"


def test_a_host_too_slow_to_start_is_not_blamed_on_the_file(files, monkeypatch):
    monkeypatch.setattr(I, "START_SECONDS", 0.01)
    assert asyncio.run(after(0, "u/doctor-a/small"))[0] == (503, P.BUSY)


def test_one_doctor_never_holds_both_slots(files, monkeypatch):
    monkeypatch.setattr(P, "READ_SECONDS", 5)
    finished: list[str] = []

    async def go():
        paths = ["u/doctor-a/slow-1", "u/doctor-a/slow-2", "u/doctor-b/small"]
        return await asyncio.gather(*(after(n / 2, path, finished) for n, path in enumerate(paths)))

    assert [seen for seen, _ in asyncio.run(go())] == [(400, P.TOO_SLOW), (400, P.TOO_SLOW), 1]
    assert finished == ["u/doctor-b/small", "u/doctor-a/slow-1", "u/doctor-a/slow-2"]  # B waits for none of them


def test_two_files_of_one_doctor_are_both_read(files):
    async def go():
        return await asyncio.gather(*(after(0, f"u/doctor-a/small-{n}") for n in range(3)))

    assert [seen for seen, _ in asyncio.run(go())] == [1, 1, 1]
    assert not P._opening  # nothing is kept about a doctor whose files are done


def test_waiting_has_a_limit_and_a_plain_message(files, monkeypatch):
    monkeypatch.setattr(P, "READ_SECONDS", 5)
    monkeypatch.setattr(P, "WAIT_SECONDS", 0.5)

    async def go():
        return await asyncio.gather(
            after(0, "u/doctor-a/slow"),
            after(0, "u/doctor-b/slow"),
            after(1, "u/doctor-a/small"),
            after(1, "u/doctor-c/small"),
        )

    _, _, (own, own_wait), (other, other_wait) = asyncio.run(go())
    assert own == (429, P.OWN_FILE_BUSY) and other == (503, P.BUSY)
    assert own_wait < 2 and other_wait < 2
    gc.collect()
    assert P._slots._value == 2 and not P._opening  # everything was given back


def stored(monkeypatch, content: bytes) -> None:
    monkeypatch.setattr(P, "get_object", lambda path: (content, "application/pdf"))


async def longest_pause(work) -> tuple[object, float]:
    """The result of `work` and the longest time the event loop could not answer anything else."""
    loop, worst, running = asyncio.get_running_loop(), 0.0, True

    async def watch():
        nonlocal worst
        while running:
            before = loop.time()
            await asyncio.sleep(0.01)
            worst = max(worst, loop.time() - before)

    watcher = asyncio.create_task(watch())
    try:
        result = await asyncio.gather(work, return_exceptions=True)
    finally:
        running = False
        await watcher
    return result[0], worst


def test_a_file_that_draws_for_ever_is_stopped_and_never_blocks_the_api(monkeypatch):
    stored(monkeypatch, heavy_pdf(draws=20_000))
    monkeypatch.setattr(P, "READ_SECONDS", 4)
    result, pause = asyncio.run(longest_pause(P.load_pages("x")))
    assert isinstance(result, HTTPException) and (result.status_code, result.detail) == (400, P.TOO_SLOW)
    assert pause < 1.5


def test_simultaneous_reads(monkeypatch):
    stored(monkeypatch, small_pdf(2))

    async def go():
        return await asyncio.gather(*(P.load_pages(f"u/doctor-{n}/x") for n in range(4)))

    assert [d.total for d in asyncio.run(go())] == [2] * 4


def test_messages_survive_the_separate_process(monkeypatch):
    stored(monkeypatch, small_pdf(P.MAX_PAGES + 1))
    with pytest.raises(HTTPException) as err:
        asyncio.run(P.load_pages("x"))
    assert err.value.status_code == 400 and "11 pages" in err.value.detail and err.value.__cause__ is None


def test_a_crash_while_drawing_is_an_error_and_not_the_end_of_the_api(monkeypatch):
    async def crash(*a, **kw):
        return await I.isolated(asyncio.Semaphore(1), 30, os._exit, 1)

    stored(monkeypatch, small_pdf())
    monkeypatch.setattr(P, "isolated", crash)
    with pytest.raises(HTTPException) as err:
        asyncio.run(P.load_pages("x"))
    assert (err.value.status_code, err.value.detail) == (400, P.FAILED)


def test_missing_stored_file_is_502(monkeypatch):
    def gone(path):
        raise P.StorageError("object not found")

    monkeypatch.setattr(P, "get_object", gone)
    with pytest.raises(HTTPException) as err:
        asyncio.run(P.load_pages("x"))
    assert err.value.status_code == 502
