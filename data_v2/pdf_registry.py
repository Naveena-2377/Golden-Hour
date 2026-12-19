"""Extract the Tamil Nadu clinical-establishment registry PDFs into records.

Layout findings (checked on the 2026-12-19 raw files):
- The table has no ruled lines. Text is placed by x coordinate.
- Each PDF part has its own column layout. The column header row (S.No, Name,
  Inspection, ...) appears on page 1 of the part only, and the data under each
  header is left-aligned to that header's x. Column left edges are therefore read
  from the header row of each part (``read_layout``). Within a part the layout is
  constant across pages; a page whose status/date anchors do not match the layout
  raises ``LayoutError`` instead of being guessed.
- Beds is right-aligned, so it is identified by content: an integer token that
  sits immediately left of the applied date on the same entry line.
- Each record starts with a serial number (S.No). Serials are centred, so their x
  depends on digit count; a serial anchor is a digit token in the serial zone
  (left of the name column) whose value continues the part's sequence (1..N).
  Words are assigned to a record by the midpoint between neighbouring anchors. A
  multi-line cell can therefore be off by one line near a row boundary. Lines
  above the first anchor of a page are the continuation of the previous page's
  last record and are attached to it.
- Mobile numbers (10 digits) and email addresses are read only to be dropped.
  They are never kept in the output (data contract, section 2, public contact
  rule).
- Serial numbers run continuously within one PDF part. Any gap or duplicate is
  reported as a quarantined extraction, not silently repaired.

Field rules. A word belongs to a column when its x0 lies in
``[column_x - TOL, next_column_x - TOL)``, where the column edges come from the
part's header row:

    name            [name_x, inspection_x)
    inspection      status word (Verified / Pending / Rejected, any case) in [inspection_x, email_x);
                    a status the PDF glued to the end of a name word is split off
    email           [email_x, address_x)                  dropped
    address         [address_x, sector_x) minus 10-digit numbers and '@' tokens
    sector          [sector_x, system_x)
    system          [system_x, system_spec_x)
    system spec     [system_spec_x, type_x)
    type            [type_x, specify_x)
    specify         [specify_x, applied_x) minus beds tokens
    beds            integer token immediately before the applied date
    applied date    dd-mm-yyyy token in [applied_x, ...)

Contact values merged into free text (an email, or 8+ digits) are removed from every
text field by ``clean_text``. A blank name cell is kept as an empty string and is
reported by the caller; it is not guessed from neighbouring rows.

Output records carry part, page and serial provenance.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf  # PyMuPDF

TOL = 2.0  # x tolerance (PDF points) between header label x and data x
ANCHOR_SLACK_Y = 4.0  # lines this far above the first serial belong to the previous page
BODY_MIN_Y = 40.0  # page title and header band sit above this line
BODY_MAX_Y = 585.0  # footer and page-number band
BEDS_MAX_GAP = 14.0  # beds token ends at most this far left of the applied date
APPLIED_WINDOW = 25.0  # applied-date tokens start within this distance right of applied_x

STATUS_WORDS = ("Verified", "Pending", "Rejected")
STATUS_BY_LOWER = {word.lower(): word for word in STATUS_WORDS}
EMAIL_RE = re.compile(r"[^\s@]+@[^\s@]+\.[A-Za-z]{2,}")
LONG_NUMBER_RE = re.compile(r"\d{8,}")
DATE_RE = re.compile(r"^\d{2}-\d{2}-\d{4}$")
BEDS_RE = re.compile(r"^\d{1,4}$")
SERIAL_RE = re.compile(r"^\d{1,6}$")
MOBILE_RE = re.compile(r"^\d{10}$")
PIN_RE = re.compile(r"(?<!\d)(\d{6})(?!\d)")


class LayoutError(ValueError):
    """Raised when a part's header or data anchors do not match the expected layout."""


@dataclass(frozen=True)
class Layout:
    """Column left edges (PDF points) for one registry part, read from its header row."""

    header_y: float
    name_x: float
    inspection_x: float
    email_x: float
    address_x: float
    sector_x: float
    system_x: float
    system_spec_x: float
    type_x: float
    specify_x: float
    applied_x: float


@dataclass
class Entry:
    type_text: str
    specify_text: str
    beds: int | None
    applied_date: str | None  # dd-mm-yyyy as printed


@dataclass
class RegistryRecord:
    part: int
    page: int  # 1-based page in the PDF file
    serial: int
    name: str
    inspection_status: str | None
    address: str
    pincode: str | None
    sector: str
    system_of_medicine: str
    system_of_medicine_specify: str
    entries: list[Entry] = field(default_factory=list)

    @property
    def record_id(self) -> str:
        return f"part{self.part}-s{self.serial:05d}"


@dataclass
class PartExtraction:
    part: int
    filename: str
    pages: int
    records: list[RegistryRecord]
    quarantined: list[dict]  # {"reason", "page", "serial"} for rejected rows


@dataclass
class _Row:
    page: int
    serial_text: str
    anchor_y: float
    words: list[tuple]


def in_column(word: tuple, lo: float, hi: float) -> bool:
    """True when a word's left edge lies in the column ``[lo, hi)`` with tolerance."""
    return lo - TOL <= word[0] < hi - TOL


def join_words(words: list[tuple]) -> str:
    """Join word tokens into a single line of text in reading order."""
    ordered = sorted(words, key=lambda w: (round(w[1]), w[0]))
    return " ".join(w[4] for w in ordered).strip()


def is_contact_token(text: str) -> bool:
    """A public-contact value that must never reach the output: a 10-digit number or an email."""
    return bool(MOBILE_RE.match(text)) or "@" in text


def clean_text(text: str) -> str:
    """Remove contact values the PDF has merged into free text (emails, 8+ digit numbers).

    Institution names can contain a standalone '@' ("Clinic @ Town"); those are kept.
    PIN codes (6 digits) are kept.
    """
    text = EMAIL_RE.sub(" ", text)
    text = LONG_NUMBER_RE.sub(" ", text)
    return " ".join(text.split())


def split_status(words: list[tuple]) -> tuple[list[tuple], str | None]:
    """Separate a status word that the PDF glued to the end of a name word.

    Example: the name 'Face Surgery Centre' followed by the status 'Pending' printed
    as 'CentrePending'. Returns (name words with the status removed, canonical status).
    """
    kept: list[tuple] = []
    found: str | None = None
    for w in words:
        text = w[4]
        for canonical in STATUS_WORDS:
            if len(text) > len(canonical) and text.lower().endswith(canonical.lower()):
                kept.append((w[0], w[1], w[2], w[3], text[: -len(canonical)]) + w[5:])
                found = found or canonical
                break
        else:
            kept.append(w)
    return kept, found


def read_layout(words: list[tuple]) -> Layout:
    """Read the column left edges from a part's header row.

    The header row is the row that holds the ``S.No`` label. Labels used:
    Name, Inspection, Register (first = Email), Address, Sector, System (first =
    System of Medicine, second = its Specify column), Type, Specify, Applied.
    """
    serial_labels = [w for w in words if w[4] == "S.No" and w[0] < 40]
    if len(serial_labels) != 1:
        raise LayoutError(f"expected one S.No header label, found {len(serial_labels)}")
    header_y = serial_labels[0][1]
    row = sorted(
        (w for w in words if abs(w[1] - header_y) < 1.5 and w[0] >= serial_labels[0][0]),
        key=lambda w: w[0],
    )

    def xs(label: str) -> list[float]:
        return [w[0] for w in row if w[4] == label]

    def one(label: str, index: int = 0) -> float:
        found = xs(label)
        if len(found) <= index:
            raise LayoutError(f"header label {label!r} (#{index + 1}) not found")
        return found[index]

    return Layout(
        header_y=header_y,
        name_x=one("Name"),
        inspection_x=one("Inspection"),
        email_x=one("Register", 0),
        address_x=one("Address"),
        sector_x=one("Sector"),
        system_x=one("System", 0),
        system_spec_x=one("System", 1),
        type_x=one("Type"),
        specify_x=one("Specify"),
        applied_x=one("Applied"),
    )


def _page_rows(
    page: pymupdf.Page, page_no: int, layout: Layout, expected: int
) -> tuple[list[_Row], list[tuple], int, list[dict]]:
    """Split one page into record rows at serial anchors.

    Returns (rows, head_words, next_expected_serial, jump_events). ``head_words``
    are the lines above the first anchor; the caller attaches them to the previous
    page's last record.
    """
    all_words = page.get_text("words")
    # The column header row sits above the body only on the first page of a part.
    has_header = any(w[4] == "S.No" and w[0] < 40 for w in all_words)
    top = layout.header_y + 3 if has_header else BODY_MIN_Y
    words = [w for w in all_words if top <= w[1] <= BODY_MAX_Y]

    # Serial anchors: digit tokens in the serial zone, left of the name column.
    serial_tokens = sorted(
        (
            w
            for w in words
            if w[0] < layout.name_x - TOL and w[2] < layout.name_x + 2 and SERIAL_RE.match(w[4])
        ),
        key=lambda w: (round(w[1]), w[0]),
    )
    anchors: list[tuple] = []
    jumps: list[dict] = []
    nxt = expected
    for w in serial_tokens:
        value = int(w[4])
        if value == nxt:
            anchors.append(w)
            nxt += 1
        elif nxt < value <= nxt + 3 and anchors:
            # A small forward skip: a serial whose line was not matched.
            jumps.append(
                {"reason": "serial_skip", "page": page_no, "serial": nxt, "resumed_at": value}
            )
            anchors.append(w)
            nxt = value + 1
    if not anchors:
        return [], words, nxt, jumps

    # Layout check: the applied-date column of this page must sit where the header says.
    date_xs = [w[0] for w in words if DATE_RE.match(w[4])]
    if date_xs and abs(sorted(date_xs)[len(date_xs) // 2] - layout.applied_x) > 3.0:
        raise LayoutError(
            f"page {page_no}: applied-date column is not at header x {layout.applied_x:.1f}"
        )

    first_y = anchors[0][1]
    head = [w for w in words if w[1] < first_y - ANCHOR_SLACK_Y]
    body = [w for w in words if w[1] >= first_y - ANCHOR_SLACK_Y]
    anchor_y = [a[1] for a in anchors]
    rows: list[_Row] = []
    for i, anchor in enumerate(anchors):
        lo = -1e9 if i == 0 else (anchor_y[i - 1] + anchor_y[i]) / 2
        hi = 1e9 if i == len(anchors) - 1 else (anchor_y[i] + anchor_y[i + 1]) / 2
        in_row = [w for w in body if lo <= w[1] < hi]
        rows.append(_Row(page=page_no, serial_text=anchor[4], anchor_y=anchor[1], words=in_row))
    return rows, head, nxt, jumps


def _build_record(part: int, layout: Layout, row: _Row) -> tuple[RegistryRecord | None, str | None]:
    """Build one record from its row. Returns (record, None) or (None, reason)."""
    ws = row.words
    name_words, glued_status = split_status(
        [w for w in ws if in_column(w, layout.name_x, layout.inspection_x)]
    )
    status_words = sorted(
        (w for w in ws if in_column(w, layout.inspection_x, layout.email_x)),
        key=lambda w: (round(w[1]), w[0]),
    )
    status = next(
        (STATUS_BY_LOWER[w[4].lower()] for w in status_words if w[4].lower() in STATUS_BY_LOWER),
        glued_status,
    )
    name = clean_text(join_words(name_words))
    address_words = [
        w
        for w in ws
        if in_column(w, layout.address_x, layout.sector_x) and not is_contact_token(w[4])
    ]
    address = clean_text(join_words(address_words))
    pin_match = PIN_RE.search(address)
    sector = clean_text(
        join_words([w for w in ws if in_column(w, layout.sector_x, layout.system_x)])
    )
    system = clean_text(
        join_words([w for w in ws if in_column(w, layout.system_x, layout.system_spec_x)])
    )
    system_spec = clean_text(
        join_words([w for w in ws if in_column(w, layout.system_spec_x, layout.type_x)])
    )

    # Entry lines are the lines that carry an applied date.
    date_words = [
        w
        for w in ws
        if DATE_RE.match(w[4])
        and layout.applied_x - TOL <= w[0] < layout.applied_x + APPLIED_WINDOW
    ]
    if not date_words:
        return None, "no_entry_date"
    entry_ys = sorted({w[1] for w in date_words})

    def nearest(y: float) -> float:
        return min(entry_ys, key=lambda t: (abs(t - y), t))

    beds_words = [
        w
        for w in ws
        if BEDS_RE.match(w[4])
        and layout.specify_x - TOL <= w[0] < layout.applied_x - TOL
        and layout.applied_x - w[2] <= BEDS_MAX_GAP
        and min(abs(w[1] - y) for y in entry_ys) < 2.0
    ]
    beds_set = set(beds_words)
    type_by_y: dict[float, list] = {y: [] for y in entry_ys}
    spec_by_y: dict[float, list] = {y: [] for y in entry_ys}
    beds_by_y: dict[float, list] = {y: [] for y in entry_ys}
    for w in ws:
        if in_column(w, layout.type_x, layout.specify_x):
            type_by_y[nearest(w[1])].append(w)
        elif in_column(w, layout.specify_x, layout.applied_x) and w not in beds_set:
            spec_by_y[nearest(w[1])].append(w)
    for w in beds_words:
        beds_by_y[nearest(w[1])].append(w)
    date_by_y = {w[1]: w[4] for w in date_words}

    entries: list[Entry] = []
    for y in entry_ys:
        beds_here = beds_by_y[y]
        entries.append(
            Entry(
                type_text=clean_text(join_words(type_by_y[y])),
                specify_text=clean_text(join_words(spec_by_y[y])),
                beds=int(beds_here[0][4]) if len(beds_here) == 1 else None,
                applied_date=date_by_y[y],
            )
        )
    record = RegistryRecord(
        part=part,
        page=row.page,
        serial=int(row.serial_text),
        name=name,
        inspection_status=status,
        address=address,
        pincode=pin_match.group(1) if pin_match else None,
        sector=sector,
        system_of_medicine=system,
        system_of_medicine_specify=system_spec,
        entries=entries,
    )
    return record, None


def extract_part(path: Path, part: int) -> PartExtraction:
    """Extract one registry PDF, with serial-continuity checks."""
    doc = pymupdf.open(str(path))
    rows: list[_Row] = []
    quarantined: list[dict] = []
    layout: Layout | None = None
    try:
        expected = 1
        for page_index in range(doc.page_count):
            page = doc[page_index]
            if layout is None:
                # The header row sits on the first page of each part.
                layout = read_layout(page.get_text("words"))
            page_rows, head, expected, jumps = _page_rows(page, page_index + 1, layout, expected)
            quarantined.extend(jumps)
            if head and rows:
                # Continuation of the previous page's last record.
                rows[-1].words.extend(head)
            rows.extend(page_rows)
        page_count = doc.page_count
    finally:
        doc.close()

    records: list[RegistryRecord] = []
    for row in rows:
        rec, reason = _build_record(part, layout, row)
        if rec is None:
            quarantined.append({"reason": reason, "page": row.page, "serial": row.serial_text})
            continue
        records.append(rec)

    # Serial continuity within the part: each serial must appear once and the
    # sequence must be contiguous. Gaps are recorded, not filled.
    seen: dict[int, RegistryRecord] = {}
    kept: list[RegistryRecord] = []
    for rec in records:
        if rec.serial in seen:
            quarantined.append(
                {"reason": "duplicate_serial", "page": rec.page, "serial": rec.serial}
            )
            continue
        seen[rec.serial] = rec
        kept.append(rec)
    serials = sorted(seen)
    gaps = [s for s in range(serials[0], serials[-1] + 1) if s not in seen] if serials else []
    for s in gaps:
        quarantined.append({"reason": "serial_gap", "page": None, "serial": s})
    return PartExtraction(
        part=part,
        filename=path.name,
        pages=page_count,
        records=kept,
        quarantined=quarantined,
    )
