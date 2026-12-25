"""Detect the real type of a file from its content; the extension is not trusted.

Courts embed Word documents in PDF portfolios under a ``.pdf`` name, so the type always
comes from the bytes: magic numbers, then the inner layout of ZIP (OOXML) and OLE files.
"""
from __future__ import annotations

import io
import zipfile

PDF = "pdf"
DOCX = "docx"
DOC = "doc"
XLSX = "xlsx"
PPTX = "pptx"
OLE = "ole"     # OLE compound file that is not a Word document (xls, msg, ppt)
ZIP = "zip"
PNG = "png"
JPEG = "jpeg"
TIFF = "tiff"
XML = "xml"

_OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


def _ole_kind(data: bytes) -> str:
    # The directory of an OLE file stores stream names in UTF-16LE; Word has "WordDocument".
    return DOC if "WordDocument".encode("utf-16-le") in data[:1 << 20] else OLE


def _zip_kind(data: bytes) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            names = set(z.namelist())
    except zipfile.BadZipFile:
        return ZIP
    if "word/document.xml" in names:
        return DOCX
    if "xl/workbook.xml" in names:
        return XLSX
    if "ppt/presentation.xml" in names:
        return PPTX
    return ZIP


def sniff_bytes(data: bytes) -> str | None:
    head = data[:1024].lstrip()
    if head.startswith(b"%PDF"):
        return PDF
    if data.startswith(b"PK\x03\x04"):
        return _zip_kind(data)
    if data.startswith(_OLE_MAGIC):
        return _ole_kind(data)
    if data.startswith(b"\x89PNG"):
        return PNG
    if data.startswith(b"\xff\xd8\xff"):
        return JPEG
    if data.startswith((b"II*\x00", b"MM\x00*")):
        return TIFF
    if head.startswith(b"<?xml"):
        return XML
    if b"%PDF" in data[:1024]:  # junk before the header, tolerated by readers
        return PDF
    return None


def sniff(path) -> str | None:
    with open(path, "rb") as f:
        return sniff_bytes(f.read())
