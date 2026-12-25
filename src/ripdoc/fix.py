"""Font repair: rebuild missing ToUnicode maps with isirfix, an optional dependency.

Without isirfix ripdoc still works: PDFs with broken fonts go to forced OCR instead.
"""
from __future__ import annotations

from typing import Any

try:
    import isirfix as _isirfix
except ImportError:  # optional
    _isirfix = None


def available() -> bool:
    return _isirfix is not None


def fix(data: bytes, name: str = "document.pdf") -> Any:
    """isirfix FixResult (``.pdf`` fixed bytes, ``.stats``, ``.complete``)."""
    if _isirfix is None:
        raise RuntimeError("isirfix is not installed")
    return _isirfix.fix_pdf(data, name=name)


def text(pdf: bytes) -> str:
    """Text of a fixed PDF, always with pdftotext (the engine changes word splitting)."""
    return _isirfix.extract_text(pdf, engine="pdftotext")


def versions() -> dict[str, str | None]:
    if _isirfix is None:
        return {"isirfix": None}
    return {"isirfix": _isirfix.__version__, "glyphdb": getattr(_isirfix, "GLYPHDB_VERSION", None)}
