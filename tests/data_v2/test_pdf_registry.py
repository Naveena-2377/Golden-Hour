"""Tests for data_v2.pdf_registry. Owner: data v2.

Unit tests use synthetic word lists (PyMuPDF word tuples: x0, y0, x1, y1, text, block, line, word)
and need no PDF. The integration test reads part 1 of the raw registry when it is present.

Run:  PYTHONPATH=. ./.venv/Scripts/python.exe -m pytest tests/data_v2 -q -p no:cacheprovider
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from data_v2 import pdf_registry as reg

ROOT = Path(__file__).resolve().parents[2]
PART1_PDF = ROOT / "data" / "statewide" / "raw" / "tamil page1 data_with date.pdf"

# Part 1 header row, as measured on the raw file (x0 of each label).
PART1_HEADER = [
    (19.7, 62.5, "S.No"),
    (37.3, 62.5, "Name"),
    (108.4, 62.5, "Inspection"),
    (154.7, 62.5, "Register"),
    (235.4, 62.5, "Address"),
    (331.2, 62.5, "Register"),
    (384.0, 62.5, "Sector"),
    (426.4, 62.5, "System"),
    (480.7, 62.5, "System"),
    (570.4, 62.5, "Type"),
    (634.2, 62.5, "Specify"),
    (697.1, 62.5, "No"),
    (736.8, 62.5, "Applied"),
]


def w(x0: float, y0: float, text: str) -> tuple:
    """A PyMuPDF-style word tuple with a width proportional to its length."""
    return (x0, y0, x0 + 3.0 * len(text), y0 + 6.0, text, 0, 0, 0)


def header_words() -> list[tuple]:
    return [w(x, y, text) for x, y, text in PART1_HEADER]


def part1_layout() -> reg.Layout:
    return reg.read_layout(header_words())


def record_row(serial: str, y: float, words: list[tuple]) -> reg._Row:
    return reg._Row(page=1, serial_text=serial, anchor_y=y, words=words)


def sample_row_words(y: float = 70.1) -> list[tuple]:
    """One complete part-1 style record on a single entry line (values follow the raw layout)."""
    return [
        w(37.3, y, "KANNAN"),
        w(59.5, y, "HOSPITAL"),
        w(108.4, y, "Verified"),
        w(154.8, y, "kannan@example.com"),
        w(235.6, y, "17,"),
        w(244.1, y, "BASHYAM"),
        w(269.2, y, "STREET,"),
        w(353.2, y, "9894696946"),
        w(384.0, y, "Private"),
        w(401.9, y, "Sector"),
        w(426.4, y, "Allopathic"),
        w(480.8, y, "Dental"),
        w(570.4, y, "Hospital"),
        w(634.2, y, "Multi"),
        w(729.1, y, "54"),
        w(736.9, y, "11-01-2019"),
    ]


# ---------- classification helpers ----------


def test_in_column_uses_left_edge_with_tolerance():
    assert reg.in_column(w(37.3, 0, "A"), 37.3, 108.4)
    assert reg.in_column(w(35.5, 0, "A"), 37.3, 108.4)  # within TOL before the edge
    assert not reg.in_column(w(34.0, 0, "A"), 37.3, 108.4)
    assert not reg.in_column(w(108.4, 0, "A"), 37.3, 108.4)  # next column starts here


def test_is_contact_token_flags_ten_digit_numbers_and_emails_only():
    assert reg.is_contact_token("9894696946")
    assert reg.is_contact_token("kannan@example.com")
    assert not reg.is_contact_token("989469694")  # nine digits is not a mobile
    assert not reg.is_contact_token("600106")  # PIN code is kept


def test_clean_text_removes_emails_and_long_numbers_but_keeps_pin_and_at_sign():
    assert reg.clean_text("Tel- 04424848888, Chennai 600106") == "Tel- , Chennai 600106"
    assert reg.clean_text("cheyyar9486369129") == "cheyyar"
    assert reg.clean_text("harveyclinic- 1990@yahoo.co.in") == "harveyclinic-"
    assert (
        reg.clean_text("Dental Studio @ Bollineni Hillside") == "Dental Studio @ Bollineni Hillside"
    )


def test_split_status_separates_glued_status_and_normalises_case():
    words = [w(60.0, 10.0, "CentrePending"), w(40.0, 10.0, "CLINIC")]
    kept, status = reg.split_status(words)
    assert status == "Pending"
    assert sorted(t[4] for t in kept) == ["CLINIC", "Centre"]
    _, status_lower = reg.split_status([w(60.0, 10.0, "pending")])
    assert status_lower is None  # a whole-word lowercase status is handled by the caller


def test_read_layout_reads_part1_column_edges_from_header():
    layout = part1_layout()
    assert layout.name_x == pytest.approx(37.3)
    assert layout.inspection_x == pytest.approx(108.4)
    assert layout.email_x == pytest.approx(154.7)
    assert layout.address_x == pytest.approx(235.4)
    assert layout.sector_x == pytest.approx(384.0)
    assert layout.system_x == pytest.approx(426.4)
    assert layout.system_spec_x == pytest.approx(480.7)  # second "System" label
    assert layout.type_x == pytest.approx(570.4)
    assert layout.specify_x == pytest.approx(634.2)
    assert layout.applied_x == pytest.approx(736.8)


def test_read_layout_raises_without_header_row():
    with pytest.raises(reg.LayoutError):
        reg.read_layout([w(37.3, 70.0, "KANNAN")])


def test_read_layout_raises_when_a_column_label_is_missing():
    words = [word for word in header_words() if word[4] != "Applied"]
    with pytest.raises(reg.LayoutError):
        reg.read_layout(words)


# ---------- record building on synthetic rows ----------


def test_build_record_assigns_fields_by_column_and_drops_contacts():
    layout = part1_layout()
    rec, reason = reg._build_record(1, layout, record_row("1", 70.1, sample_row_words()))
    assert reason is None
    assert rec.serial == 1
    assert rec.name == "KANNAN HOSPITAL"
    assert rec.inspection_status == "Verified"
    assert rec.address == "17, BASHYAM STREET,"  # mobile and email are not in the address
    assert rec.pincode is None
    assert rec.sector == "Private Sector"
    assert rec.system_of_medicine == "Allopathic"
    assert rec.system_of_medicine_specify == "Dental"
    assert len(rec.entries) == 1
    entry = rec.entries[0]
    assert (entry.type_text, entry.specify_text) == ("Hospital", "Multi")
    assert entry.beds == 54
    assert entry.applied_date == "11-01-2019"


def test_build_record_keeps_name_wrapped_and_status_glued_into_name():
    layout = part1_layout()
    words = sample_row_words()
    words[0] = w(37.3, 70.1, "KANNAN")
    words[1] = w(59.5, 70.1, "CentrePending")  # status glued to the name word
    words.append(w(59.5, 76.0, "CLINIC"))  # wrapped name line, same column
    words = [x for x in words if x[4] != "Verified"]
    rec, _ = reg._build_record(1, layout, record_row("1", 70.1, words))
    assert rec.inspection_status == "Pending"
    assert rec.name == "KANNAN Centre CLINIC"


def test_build_record_reads_status_in_any_case():
    layout = part1_layout()
    words = [x if x[4] != "Verified" else w(108.4, 70.1, "pending") for x in sample_row_words()]
    rec, _ = reg._build_record(1, layout, record_row("1", 70.1, words))
    assert rec.inspection_status == "Pending"


def test_build_record_pairs_each_beds_value_with_its_own_entry_line():
    layout = part1_layout()
    words = sample_row_words()
    second_line = [
        w(570.4, 77.8, "Clinic"),
        w(634.2, 77.8, "Dental"),
        w(728.0, 77.8, "0"),
        w(736.9, 77.8, "06-06-2020"),
    ]
    rec, _ = reg._build_record(1, layout, record_row("1", 70.1, words + second_line))
    assert [(e.beds, e.applied_date) for e in rec.entries] == [
        (54, "11-01-2019"),
        (0, "06-06-2020"),
    ]
    assert [e.type_text for e in rec.entries] == ["Hospital", "Clinic"]


def test_build_record_without_applied_date_is_rejected_with_reason():
    layout = part1_layout()
    words = [x for x in sample_row_words() if x[4] != "11-01-2019"]
    rec, reason = reg._build_record(1, layout, record_row("1", 70.1, words))
    assert rec is None
    assert reason == "no_entry_date"


def test_build_record_ignores_email_in_name_column_for_name_text():
    layout = part1_layout()
    words = [w(37.3, 70.1, "minu5859@gmail.com")] + sample_row_words()[2:]
    rec, _ = reg._build_record(1, layout, record_row("1", 70.1, words))
    assert rec.name == ""  # the only name-column text was an email address


# ---------- integration: real part 1 PDF ----------


@pytest.mark.skipif(not PART1_PDF.exists(), reason="raw registry PDF not present")
def test_part1_serials_are_contiguous_and_no_contact_leaks():
    extraction = reg.extract_part(PART1_PDF, part=1)
    serials = sorted(rec.serial for rec in extraction.records)
    assert serials == list(range(1, len(serials) + 1))
    reasons = {q["reason"] for q in extraction.quarantined}
    assert "serial_gap" not in reasons
    assert "duplicate_serial" not in reasons

    digits_run = re.compile(r"\d{8,}")
    email = re.compile(r"[^\s@]+@[^\s@]+\.[A-Za-z]{2,}")
    for rec in extraction.records:
        texts = [
            rec.name,
            rec.address,
            rec.sector,
            rec.system_of_medicine,
            rec.system_of_medicine_specify,
        ]
        for entry in rec.entries:
            texts += [entry.type_text, entry.specify_text]
        for text in texts:
            assert not digits_run.search(text), (rec.record_id, text)
            assert not email.search(text), (rec.record_id, text)
