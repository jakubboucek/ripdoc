"""ripdoc – rip the text out of documents, honestly.

    from ripdoc import process
    result = process("in.pdf", "out/")          # default language profile: cs (RIPDOC_LANG)
    result = process("in.pdf", "out/", lang="cs+en")
"""
from __future__ import annotations

__version__ = "0.1.0"


def process(src, out, lang: str | None = None, *, force: bool = False, jobs: int | None = None,
            graphics: bool = True) -> dict:
    """Process a document into directory ``out``; returns the result also stored as out/result.json."""
    from . import pipeline, profiles

    return pipeline.process(src, out, profiles.resolve(lang), force=force, jobs=jobs, graphics=graphics)
