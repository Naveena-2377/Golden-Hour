"""OCR the image-only evidence PDFs with Tesseract (eng+tam), keeping page markers.

Local only. Inputs and outputs live under data/statewide/raw/downloads-2026-12-20/evidence/
(git-ignored). For each PDF this writes:
  evidence/ocr/<stem>.ocr.txt   text with "=== PAGE n ===" markers
  evidence/ocr/pages/<stem>/    rasterised page PNGs (scratch, reproducible)
and evidence/ocr/ocr_manifest.json with the PDF sha256, engine version, languages, dpi and psm.

Usage: .venv/Scripts/python.exe -I scripts/v2/ocr_evidence_pdfs.py [--only STEM] [--dpi 300]
Requires Tesseract at TESSERACT_EXE (default C:/Program Files/Tesseract-OCR/tesseract.exe) and
traineddata for eng and tam in TESSDATA_DIR (default C:/Users/LOUJAN B/tessdata, because the
Program Files tessdata folder is not writable).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from datetime import date
from pathlib import Path

import pymupdf

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "data" / "statewide" / "raw" / "downloads-2026-12-20" / "evidence"
OCR_DIR = EVIDENCE / "ocr"
TESSERACT_EXE = os.environ.get("TESSERACT_EXE", "C:/Program Files/Tesseract-OCR/tesseract.exe")
TESSDATA_DIR = os.environ.get("TESSDATA_DIR", "C:/Users/LOUJAN B/tessdata")
LANGS = "eng+tam"
PSM = "6"
SCANNED = [
    "96th_EDC.pdf",
    "93rd_EDC_minutes.pdf",
    "90th_EDC_Meeting.pdf",
    "TAEI-G.O.No_.41-HR-dt5.2.20-4.pdf",
]


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def tesseract_version() -> str:
    out = subprocess.run([TESSERACT_EXE, "--version"], capture_output=True, text=True, check=True)
    return out.stdout.splitlines()[0].strip()


def ocr_page(png: Path, dpi: int) -> str:
    env = dict(os.environ, TESSDATA_PREFIX=TESSDATA_DIR)
    proc = subprocess.run(
        [TESSERACT_EXE, str(png), "stdout", "-l", LANGS, "--psm", PSM, "--dpi", str(dpi)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        check=True,
    )
    return proc.stdout


def ocr_pdf(pdf: Path, dpi: int) -> dict:
    stem = pdf.stem
    pages_dir = OCR_DIR / "pages" / stem
    pages_dir.mkdir(parents=True, exist_ok=True)
    parts: list[str] = []
    doc = pymupdf.open(pdf)
    try:
        for i, page in enumerate(doc, start=1):
            png = pages_dir / f"p{i:03d}.png"
            if not png.exists():
                page.get_pixmap(dpi=dpi).save(str(png))
            text = ocr_page(png, dpi).strip()
            parts.append(f"=== PAGE {i} ===\n{text}\n")
        n_pages = doc.page_count
    finally:
        doc.close()
    (OCR_DIR / f"{stem}.ocr.txt").write_text("\n".join(parts), encoding="utf-8")
    return {
        "file": pdf.name,
        "pages": n_pages,
        "sha256": sha256(pdf),
        "ocr_file": f"{stem}.ocr.txt",
        "languages": LANGS,
        "psm": PSM,
        "dpi": dpi,
        "engine": tesseract_version(),
        "ocr_date": date.today().isoformat(),
        "method": "tesseract_ocr",
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default=None)
    ap.add_argument("--dpi", type=int, default=300)
    args = ap.parse_args()
    OCR_DIR.mkdir(parents=True, exist_ok=True)
    manifest_path = OCR_DIR / "ocr_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
    for name in SCANNED:
        if args.only and args.only not in name:
            continue
        entry = ocr_pdf(EVIDENCE / name, args.dpi)
        manifest[name] = entry
        print(f"{name}: {entry['pages']} pages OCR'd", file=sys.stderr)
        manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
