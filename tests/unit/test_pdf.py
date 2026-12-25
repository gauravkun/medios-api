"""PDF text is escaped, wraps, and never loses a character without saying so. Text is read back with PyMuPDF."""

import pymupdf
import pytest

from app.services.pdf import MISSING, MISSING_NOTE, build_pdf, printable

pytestmark = pytest.mark.unit

USER = {"name": "Dr Synthetic", "profile": {"clinic": "Test Clinic", "registration_number": "KMC 1"}}
PATIENT = {"first_name": "Synthia", "last_name": "Testcase", "mrn": "MRN000001"}


def rx(medications=(), **extra) -> dict:
    return {
        "type": "prescription",
        "source": "hub",
        "title": "Prescription",
        "created_at": "2026-12-23T10:00:00+00:00",
        "version": 1,
        "medications": list(medications),
        **extra,
    }


def med(name, **extra) -> dict:
    return {"generic_name": name, **extra}


def pages(doc, patient=PATIENT, user=USER) -> list[str]:
    with pymupdf.open(stream=build_pdf(doc, patient, user), filetype="pdf") as pdf:
        return [" ".join(p.get_text().split()) for p in pdf]


def text_of(doc, patient=PATIENT, user=USER) -> str:
    return " ".join(pages(doc, patient, user))


def test_hub_prescription_shows_every_field():
    m = med(
        "Paracetamol",
        strength="650 mg",
        frequency="Twice a day",
        duration="5 days",
        time_of_day=["morning", "night"],
        instructions="After food",
    )
    text = text_of(rx([m, med("Calcium")], general_instructions=[{"text": "Walk daily"}, {"text": "Drink water"}]))
    header = "No. Medicine Frequency Duration Time of day How to take"
    assert header in text
    assert "1 Paracetamol 650 mg Twice a day 5 days Morning, Night After food" in text
    assert "2 Calcium - - - -" in text
    assert "General instructions" in text and "Walk daily" in text and "Drink water" in text
    assert "Amended" not in text and "None" not in text and MISSING_NOTE not in text


def test_no_medicines_and_amendments():
    amended = [{"addendum_id": "a", "seq": 2, "at": "2026-12-24T01:00:00+00:00", "by": "u", "version": 3}]
    text = text_of(rx(amendments=amended, version=3))
    assert "No medicines prescribed." in text and "Amended (addendum 2), 2026-12-24 - version 3" in text


def test_dates_are_the_day_in_india():
    amended = [{"addendum_id": "a", "seq": 1, "at": "2026-12-24T18:30:00+00:00", "by": "u", "version": 2}]
    text = text_of(rx(created_at="2026-12-23T20:30:00.123456+00:00", amendments=amended))
    assert "Date: 2026-12-24" in text and "2026-12-25 - version 2" in text
    assert "Date: 2026-12-23" in text_of(rx(created_at="2026-12-23"))  # already a day
    assert "Date: MRN" not in text_of(rx(created_at=None))


def test_ai_text_from_an_encounter_says_so():
    draft = {"type": "discharge_summary", "title": "Discharge Summary", "content": "Stable.", "ai_generated": True}
    assert "Drafted with AI. Check before use." in text_of({**draft, "source": "hub"})
    assert "Drafted with AI" not in text_of(draft) and "Drafted with AI" not in text_of(rx())


HOSTILE = "a < b & c </b></para> <img src='x.png'/> &lt;"


@pytest.mark.parametrize("kind", ["hub", "patient_list", "content"])
def test_typed_text_is_printed_as_typed(kind):
    m = med(HOSTILE, strength=HOSTILE, frequency=HOSTILE, instructions=HOSTILE, duration=HOSTILE)
    doc = {
        "hub": rx([m], general_instructions=[{"text": HOSTILE}]),
        "patient_list": {**rx([m]), "source": None},
        "content": {"type": "hopi", "content": f"{HOSTILE}\n\n{HOSTILE}", "created_at": None},
    }[kind]
    doc["title"] = HOSTILE
    person = {"first_name": HOSTILE, "last_name": None, "mrn": HOSTILE}
    user = {"name": HOSTILE, "profile": {"clinic": HOSTILE, "registration_number": HOSTILE}}
    data = build_pdf(doc, person, user)
    with pymupdf.open(stream=data, filetype="pdf") as pdf:
        text = "".join("".join(p.get_text().split()) for p in pdf)
        assert not any(p.get_images() for p in pdf)
    fields = {"hub": 5 + 5, "patient_list": 5 + 4, "content": 5 + 2}[kind]  # name, clinic, reg no, MRN, title + body
    assert text.count("".join(HOSTILE.split())) >= fields - 1  # hub joins name and strength in one cell


def test_an_image_tag_cannot_read_a_file_on_the_server(tmp_path):
    secret = tmp_path / "secret.png"
    pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 9, 9), False).save(secret)
    tag = f'<img src="{secret.as_posix()}" width="9" height="9"/>'
    doc = {"type": "hopi", "title": tag, "content": tag, "created_at": "2026"}
    with pymupdf.open(stream=build_pdf(doc, {"first_name": tag}, {"name": tag}), filetype="pdf") as pdf:
        assert pdf[0].get_images() == []


def test_symbols_print_as_themselves():
    line = "37 °C ≥ 94 ≤ 5 50 µg 5–7 α β ± 2 × 3 ½ → ≠"
    assert printable(line) == line
    text = text_of(rx([med("Levothyroxine", strength="50 µg", instructions=line)]))
    assert "50 µg" in text and "≥ 94" in text and "5–7" in text and "37 °C" in text and MISSING not in text


@pytest.mark.parametrize(
    ("typed", "printed"),
    [
        ("SpO₂", "SpO2"),
        ("10⁹/L", "10^9/L"),  # "109/L" would be another number
        ("10⁻³", "10^\u22123"),
        ("2⅓ tab", "2 1/3 tab"),  # "21/3 tab" would be another dose
        ("₹500", "Rs 500"),
        ("non\u2011stop", "non-stop"),
        ("a\u200bb\x07c", "abc"),
        ("Nguyễn", "Nguyen"),
        ("5\u2009mg", "5 mg"),
        ("a\nb°", "a\nb°"),
        ("दिन में दो बार, ½ tab", f"{MISSING}, ½ tab"),
        ("ok \U0001f600", f"ok {MISSING}"),
        ("x\ud83dy", f"x{MISSING}y"),
    ],
)
def test_characters_without_a_glyph(typed, printed):
    assert printable(typed) == printed


@pytest.mark.parametrize("doc", [rx([med("Ibuprofen", instructions="दिन में दो बार")]), {"content": "दिन में"}])
def test_unprintable_text_is_announced(doc):
    text = text_of(doc)
    assert MISSING_NOTE in text and "■" not in text


def test_a_name_that_cannot_be_printed_is_announced():
    assert MISSING_NOTE in text_of(rx(), {"first_name": "सीता"})


def test_long_text_wraps_and_a_medicine_stays_on_one_page():
    meds = [med(f"Drug{i:02d}", instructions=f"start{i:02d} " + "word " * 90 + f"stop{i:02d}") for i in range(9)]
    got = pages(rx(meds))
    assert len(got) > 1
    for i in range(9):
        assert [f"start{i:02d}" in p for p in got] == [f"stop{i:02d}" in p for p in got]
    assert all("How to take" in p for p in got)  # the header repeats


def test_a_row_taller_than_a_page_does_not_fail():
    got = pages(rx([med("X" * 200, instructions="\n".join("line" for _ in range(400)))]))
    assert len(got) > 1 and sum(p.count("line") for p in got) == 400


def test_documents_of_the_earlier_form_still_render():
    m = {"brand_name": "Dolo", "strength": "650 mg", "route": "oral", "frequency": "TDS", "duration": "5 days"}
    old = {"type": "prescription", "title": "Prescription", "medications": [m], "content": "Rx", "created_at": "2025"}
    assert "1 Dolo 650 mg oral / TDS / 5 days" in text_of(old)
    assert "Rx only text" in text_of({**old, "medications": [], "content": "Rx only text"})
    assert "Patient: MRN: -" in text_of({"content": None}, None, {"name": None, "profile": None})


def test_pdf_has_a_title_and_a_language():
    with pymupdf.open(stream=build_pdf(rx(), PATIENT, USER), filetype="pdf") as pdf:
        assert pdf.metadata["title"] == "Prescription" and pdf.xref_get_key(pdf.pdf_catalog(), "Lang")[1] == "en"
