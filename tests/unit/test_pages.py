"""Turning uploads into page images: file types, limits and damaged files. Synthetic files only, no network or DB."""

from __future__ import annotations

import asyncio
import base64
import os
import struct
import zlib

import pymupdf
import pytest
from fastapi import HTTPException

os.environ.setdefault("MONGO_URL", "mongodb://127.0.0.1:27017")
os.environ.setdefault("DB_NAME", "medios_unit_test")

from app.services import pages as P  # noqa: E402
from app.services import render as R  # noqa: E402
from app.services.isolated import isolated  # noqa: E402

pytestmark = pytest.mark.unit


def picture(width: int, height: int, kind: str = "png") -> bytes:
    """White with a black top-left corner, so a turned picture can be recognised."""
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, width, height), False)
    pix.clear_with(255)
    pix.clear_with(0, pymupdf.IRect(0, 0, width // 4, height // 4))
    return pix.tobytes(kind)


def pdf(count: int, **save) -> bytes:
    doc = pymupdf.open()
    for n in range(count):
        doc.new_page().insert_text((72, 72), f"Synthetic page {n + 1}")
    return doc.tobytes(**save)


def chunk(kind: bytes, body: bytes) -> bytes:
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))


def png_claiming(width: int, height: int) -> bytes:
    header = chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
    return b"\x89PNG\r\n\x1a\n" + header + chunk(b"IDAT", zlib.compress(b"\0" * 1000)) + chunk(b"IEND", b"")


def rotated_by_camera(jpeg: bytes) -> bytes:
    """Adds an EXIF block saying "turn a quarter clockwise" (orientation 6)."""
    tiff = b"MM\x00\x2a\x00\x00\x00\x08\x00\x01\x01\x12\x00\x03\x00\x00\x00\x01\x00\x06\x00\x00\x00\x00\x00\x00"
    body = b"Exif\x00\x00" + tiff
    return jpeg[:2] + b"\xff\xe1" + struct.pack(">H", len(body) + 2) + body + jpeg[2:]


def size(image: R.PageImage) -> tuple[int, int]:
    pix = pymupdf.Pixmap(base64.b64decode(image.b64))
    return pix.width, pix.height


def read(content: bytes, allow_pdf: bool = True) -> R.Document:
    """What load_pages does, without the separate process."""
    return R.split_pages(content, P.file_type(content, allow_pdf))


def refused(content: bytes, **kw) -> str:
    with pytest.raises((HTTPException, R.Unreadable)) as err:
        read(content, **kw)
    if isinstance(err.value, HTTPException):
        assert err.value.status_code == 400
        return err.value.detail
    return str(err.value)


@pytest.mark.parametrize(("kind", "media"), [("png", "image/png"), ("jpeg", "image/jpeg")])
def test_ordinary_photo_is_passed_through_unchanged(kind, media):
    data = picture(400, 200, kind)
    doc = read(data)
    assert doc.total == 1 and doc.pages[0].number == 1 and doc.pages[0].media_type == media
    assert base64.b64decode(doc.pages[0].b64) == data


def test_webp_is_passed_through_but_not_when_oversized():
    webp = b"RIFF\x00\x00\x00\x00WEBP" + b"0" * 40
    assert read(webp).pages[0].media_type == "image/webp"
    assert "too large" in refused(webp + b"0" * R.MAX_PHOTO_BYTES)


def test_very_large_photo_is_reduced_and_keeps_its_shape():
    page = read(picture(6000, 3000)).pages[0]
    assert page.media_type == "image/jpeg" and size(page) == (R.MAX_PHOTO_SIDE, R.MAX_PHOTO_SIDE // 2)


def test_photo_with_too_many_bytes_is_recompressed(monkeypatch):
    monkeypatch.setattr(R, "MAX_PHOTO_BYTES", 100)
    page = read(picture(400, 200)).pages[0]
    assert page.media_type == "image/jpeg" and size(page) == (400, 200)


def test_photo_stored_sideways_is_turned_upright():
    page = read(rotated_by_camera(picture(400, 200, "jpeg"))).pages[0]
    assert size(page) == (200, 400)
    pix = pymupdf.Pixmap(base64.b64decode(page.b64))
    assert max(pix.pixel(190, 10)) < 60 and min(pix.pixel(10, 10)) > 200  # the marked corner is now top right


@pytest.mark.parametrize("side", [9000, 60000])
def test_image_that_unpacks_to_gigabytes_is_refused(side):
    refused(png_claiming(side, side))


@pytest.mark.parametrize("content", [b"\x89PNG\r\n\x1a\nbroken", b"\xff\xd8\xffbroken"])
def test_damaged_photo(content):
    assert refused(content) == R.BAD_IMAGE


@pytest.mark.parametrize("kind", ["png", "jpeg"])
@pytest.mark.parametrize("width", [1200, 5000])  # passed through, and reduced
def test_photo_that_was_cut_off_is_refused(kind, width):
    photo = picture(width, 800, kind)
    assert refused(photo[: len(photo) // 2]) == R.BAD_IMAGE
    assert read(photo + b"video of a motion photo" * 200).total == 1


def test_file_type_comes_from_the_bytes():
    assert refused(b"") == "The file is empty"
    for content in (b"hello", b"PK\x03\x04 a docx", b"\x00\x00\x00\x18ftypheic", b"<svg/>"):
        assert "or a PDF" in refused(content)
    # an ECG must be an image
    assert "PDF cannot be read here" in refused(pdf(1), allow_pdf=False)
    assert read(picture(40, 20), allow_pdf=False).total == 1


def test_pdf_pages_become_numbered_images():
    doc = read(pdf(3))
    assert doc.total == 3 and [p.number for p in doc.pages] == [1, 2, 3]
    assert all(p.media_type == "image/jpeg" and max(size(p)) == R.PDF_PAGE_SIDE for p in doc.pages)


def test_pdf_header_may_follow_other_bytes():
    assert read(b"\r\n" + pdf(1)).total == 1


def test_pdf_page_limit():
    assert read(pdf(P.MAX_PAGES)).total == P.MAX_PAGES
    assert "11 pages" in refused(pdf(P.MAX_PAGES + 1))


def test_password_protected_pdf():
    locked = pdf(1, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="secret", owner_pw="owner")
    assert "password-protected" in refused(locked)
    # only printing or editing is restricted: it opens without a password
    assert read(pdf(1, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="", owner_pw="owner")).total == 1


@pytest.mark.parametrize("content", [b"%PDF-1.4 garbage", b"%PDF-1.4\n%%EOF\n"])
def test_damaged_pdf(content):
    assert refused(content) == R.BAD_PDF


def scan_pdf(damaged_page: int) -> bytes:
    """Three scanned pages; the picture on one of them is cut off half way."""
    doc = pymupdf.open()
    for n in (1, 2, 3):
        page = doc.new_page()
        page.insert_image(page.rect, stream=picture(400 + n, 600, "jpeg"))
        if n == damaged_page:
            xref = page.get_images()[0][0]
            raw = doc.xref_stream_raw(xref)
            doc.update_stream(xref, raw[: len(raw) // 2], compress=False)
            doc.xref_set_key(xref, "Filter", "/DCTDecode")
    return doc.tobytes()


def test_half_a_scan_is_reported_missing_not_passed_off_as_whole():
    doc = read(scan_pdf(damaged_page=2))
    assert doc.total == 3 and [p.number for p in doc.pages] == [1, 3]


def report_pdf(count: int) -> pymupdf.Document:
    doc = pymupdf.open()
    for n in range(count):
        page = doc.new_page()
        for line in range(45):
            page.insert_text((60, 60 + 16 * line), f"Test {line} on page {n + 1}: {line * 3.1:.1f}")
    return pymupdf.open(stream=doc.tobytes(deflate=True))


def numbers(doc: R.Document) -> list[int]:
    return [p.number for p in doc.pages]


def test_pages_lost_from_a_damaged_file_are_reported():
    whole = report_pdf(5).tobytes()
    assert numbers(read(whole + b"\0" * 3000)) == numbers(read(whole[: int(len(whole) * 0.95)])) == [1, 2, 3, 4, 5]
    try:
        cut = read(whole[: int(len(whole) * 0.3)])  # pages 3 to 5 are gone; MuPDF would draw them blank
        assert cut.total == 5 and not {3, 4, 5} & set(numbers(cut)) and len(cut.problems) == 5 - len(cut.pages)
    except R.Unreadable as ex:
        assert str(ex) in (R.NO_PAGE, R.BAD_PDF)

    half = report_pdf(2)
    text = half[0].get_contents()[0]
    raw = half.xref_stream_raw(text)
    half.update_stream(text, raw[: len(raw) // 2], compress=False)
    half.xref_set_key(text, "Filter", "/FlateDecode")
    assert numbers(read(half.tobytes())) == [2]  # half the text of page 1 is missing

    gone = pymupdf.open(stream=scan_pdf(damaged_page=0))
    gone.update_object(gone[1].get_images()[0][0], "null")
    assert numbers(read(gone.tobytes())) == [1, 3]


def test_sloppy_but_complete_pages_are_read():
    doc = report_pdf(1)
    text = doc[0].get_contents()[0]
    doc.update_stream(text, doc.xref_stream(text) + b"\nfoo bar\n")
    assert numbers(read(doc.tobytes())) == [1]


def test_oversized_scan_inside_a_pdf_is_never_decoded(monkeypatch):
    monkeypatch.setattr(R, "MAX_PIXELS", 402 * 600)
    assert [p.number for p in read(scan_pdf(damaged_page=0)).pages] == [1, 2]
    monkeypatch.setattr(R, "MAX_PIXELS", 1)
    assert refused(scan_pdf(damaged_page=0)) == R.NO_PAGE


def stored(monkeypatch, content: bytes) -> None:
    monkeypatch.setattr(P, "get_object", lambda path: (content, "application/pdf"))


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
    stored(monkeypatch, pdf(2))

    async def go():
        return await asyncio.gather(*(P.load_pages("x") for _ in range(4)))

    assert [d.total for d in asyncio.run(go())] == [2] * 4


def test_messages_survive_the_separate_process(monkeypatch):
    stored(monkeypatch, pdf(P.MAX_PAGES + 1))
    with pytest.raises(HTTPException) as err:
        asyncio.run(P.load_pages("x"))
    assert err.value.status_code == 400 and "11 pages" in err.value.detail and err.value.__cause__ is None


def test_a_crash_while_drawing_is_an_error_and_not_the_end_of_the_api(monkeypatch):
    async def crash(*a):
        return await isolated(asyncio.Semaphore(1), 30, os._exit, 1)

    stored(monkeypatch, pdf(1))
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
