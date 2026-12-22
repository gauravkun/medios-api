"""Turning uploads into page images: file types, limits and damaged files. Synthetic files only, no network or DB."""

from __future__ import annotations

import base64
import io
import os
import struct
import zlib

import pymupdf
import pytest
from fastapi import HTTPException
from PIL import Image

os.environ.setdefault("MONGO_URL", "mongodb://127.0.0.1:27017")
os.environ.setdefault("DB_NAME", "medios_unit_test")

from app.services import pages as P  # noqa: E402
from app.services import render as R  # noqa: E402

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


def test_a_picture_that_cannot_be_decoded_is_reported_missing_not_drawn_blank():
    """MuPDF leaves the place of such a picture empty, so the model would see a page without medicines."""
    encoded = io.BytesIO()
    Image.open(io.BytesIO(picture(400, 600))).save(encoded, "JPEG2000")
    jpeg_2000 = encoded.getvalue()
    everywhere = "<</Type/XObject/Subtype/Image/Width 400/Height 600/BitsPerComponent 8/ColorSpace/DeviceRGB"
    for problem, picture_object, stream in (
        (None, f"{everywhere}/Filter/JPXDecode>>", jpeg_2000),
        ("cut off", f"{everywhere}/Filter/JPXDecode>>", jpeg_2000[: len(jpeg_2000) // 2]),
        ("bit depth", f"{everywhere}>>".replace("Component 8", "Component 3"), b"\0" * 720_000),
        ("colour space", f"{everywhere}>>".replace("DeviceRGB", "CS7"), b"\0" * 720_000),
        ("no width", f"{everywhere}>>".replace("Width 400", "Width 0"), b"\0" * 720_000),
        ("hidden layer", f"{everywhere}/OC 1 0 R>>", b"\0" * 720_000),
    ):
        doc = pymupdf.open(stream=scan_pdf(damaged_page=0))
        xref = doc[1].get_images()[0][0]
        hidden = doc.add_ocg("hidden", on=False)
        doc.update_object(xref, picture_object.replace("/OC 1 ", f"/OC {hidden} "))
        filtered = "JPXDecode" in picture_object
        doc.update_stream(xref, stream, compress=False)
        if filtered:
            doc.xref_set_key(xref, "Filter", "/JPXDecode")
        assert numbers(read(doc.tobytes())) == ([1, 3] if problem else [1, 2, 3]), problem


def test_text_that_could_not_be_drawn_is_reported_missing():
    doc = report_pdf(2)
    text = doc[0].get_contents()[0]
    doc.update_stream(text, doc.xref_stream(text) + b"\nBT 100 700 Td (Potassium 7.9) Tj ET\n")  # no font is set
    assert numbers(read(doc.tobytes())) == [2]


def test_empty_pages_are_not_reported_missing():
    doc = pymupdf.open(stream=scan_pdf(damaged_page=0))
    doc.new_page()
    white = pymupdf.Pixmap(pymupdf.csGRAY, pymupdf.IRect(0, 0, 400, 600), False)
    white.clear_with(255)
    back = doc.new_page()  # the empty back of a sheet, scanned in black and white
    back.insert_image(back.rect, stream=white.tobytes("png"))
    assert numbers(read(doc.tobytes())) == [1, 2, 3, 4, 5]


def with_changes(tmp_path, texts: list[str]) -> list[bytes]:
    """A two-page file and what it becomes as an app adds one page after another at its end."""
    file = tmp_path / "changed.pdf"
    file.write_bytes(report_pdf(2).tobytes())
    versions = [file.read_bytes()]
    for text in texts:
        with pymupdf.open(file) as doc:
            doc.new_page().insert_text((72, 72), text)
            doc.saveIncr()
        versions.append(file.read_bytes())
    return versions


def test_a_page_added_later_does_not_disappear_when_the_file_is_cut_off(tmp_path):
    two, three, four = with_changes(tmp_path, ["Potassium 7.9", "Sodium 118"])
    for whole, pages in ((two, 2), (three, 3), (four, 4), (three + b"\r\n\0\0--boundary--", 3)):
        assert read(whole).total == pages  # several versions in one file are normal
    for whole, older in ((three, two), (four, three)):
        added = len(whole) - len(older)
        for part in (0.2, 0.5, 0.9):
            assert refused(whole[: len(older) + int(added * part)]) == R.CUT_OFF
        assert read(whole[:-6]).total == read(whole).total  # only the end mark is missing


def test_refusals_say_what_to_do_instead():
    """A file that somebody sent cannot be photographed or downloaded again, but it can be opened and shown."""
    photo = picture(400, 200, "jpeg")
    assert "screenshot" in refused(photo[:-2])  # complete but for its end mark, which cannot be told from a cut
    report = report_pdf(1)
    text = report[0].get_contents()[0]
    raw = report.xref_stream_raw(text)
    report.update_stream(text, raw[:-4], compress=False)
    report.xref_set_key(text, "Filter", "/FlateDecode")
    for damaged in (report.tobytes(), b"%PDF-1.4 garbage"):
        assert "photos or screenshots" in refused(damaged)


def test_pictures_of_earlier_pages_are_not_kept_in_memory(monkeypatch):
    """MuPDF keeps up to 256 MB of decoded pictures, for each of the two processes that may run at once."""
    kept, draw = [], R._pdf_page

    def spy(doc, number):
        said = pymupdf.mupdf.FzBuffer(1024)
        out = pymupdf.mupdf.FzOutput(said)
        pymupdf.mupdf.fz_debug_store(out)
        out.fz_close_output()
        kept.append(int(said.fz_buffer_extract().rsplit(b"actual size=", 1)[1]))
        return draw(doc, number)

    monkeypatch.setattr(R, "_pdf_page", spy)
    assert numbers(read(scan_pdf(damaged_page=2))) == [1, 3]
    assert len(kept) == 3 and max(kept) < 100_000  # one decoded page here is 720 kB


def test_oversized_scan_inside_a_pdf_is_never_decoded(monkeypatch):
    monkeypatch.setattr(R, "MAX_PIXELS", 402 * 600)
    assert [p.number for p in read(scan_pdf(damaged_page=0)).pages] == [1, 2]
    monkeypatch.setattr(R, "MAX_PIXELS", 1)
    assert refused(scan_pdf(damaged_page=0)) == R.NO_PAGE
