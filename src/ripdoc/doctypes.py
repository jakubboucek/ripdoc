"""Known page types: recognise standard forms by their fixed wording and waive checks for them.

Some pages are standard forms whose quality flags are known to be harmless: the conversion
clause of Czech POINT has a small stamp and QR code whose OCR always has low confidence,
while its text is a clean text layer. Instead of hard-coded exceptions, page types are
described in TOML files and matched by weighted signals tolerant to OCR errors.

A page type is a TOML file ``<id>.toml``. Built-in types live in ``ripdoc/doctypes/``;
more can be added at runtime with ``RIPDOC_DOCTYPE_PATH`` (``:``-separated directories). A
type found there overrides a built-in one of the same id.

    id = "cz-conversion-clause"
    name = "Czech POINT conversion clause"
    threshold = 0.7                 # share of the total weight a page needs to match

    [[signals]]                     # a phrase, matched without diacritics and case, fuzzily
    phrase = "Doložka z konverze dokumentu do elektronické podoby"
    weight = 3
    min_ratio = 0.85                # optional, default MIN_RATIO

    [[signals]]                     # a regular expression on the normalised text
    regex = "dokument \\\\S+ pdf vznikl prevedenim"
    weight = 2

    [waive]                         # flags that do not make this page a page to check
    flags = ["low_ocr_conf"]
    max_img_body = 0.15             # only when images cover at most this share of the page body

Score = sum of the weights of matched signals (a phrase counts with its similarity ratio)
divided by the sum of all weights. The page gets the type with the highest score at or above
its threshold; flags of a matched type are still reported, only ``needs_check`` ignores them.
"""
from __future__ import annotations

import difflib
import os
import re
import tomllib
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from importlib.resources import files
from pathlib import Path

MIN_RATIO = 0.85


class DocTypeError(ValueError):
    pass


def normalise(text: str) -> str:
    """Lower case, no diacritics, only letters and digits separated by single spaces."""
    s = unicodedata.normalize("NFKD", text.lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^\w]+|_", " ", s).split())


def phrase_ratio(phrase: str, text: str) -> float:
    """Best similarity of the (normalised) phrase with any run of words of the (normalised) text."""
    if not phrase or not text:
        return 0.0
    if phrase in text:
        return 1.0
    pw, tw = phrase.split(), text.split()
    n = len(pw)
    best = 0.0
    sm = difflib.SequenceMatcher(autojunk=False)
    sm.set_seq2(phrase)
    for size in (n - 1, n, n + 1):
        if size < 1:
            continue
        for i in range(0, max(1, len(tw) - size + 1)):
            sm.set_seq1(" ".join(tw[i:i + size]))
            if sm.real_quick_ratio() <= best or sm.quick_ratio() <= best:
                continue
            best = max(best, sm.ratio())
            if best == 1.0:
                return best
    return best


@dataclass(frozen=True)
class Signal:
    weight: float
    phrase: str | None = None
    regex: re.Pattern | None = None
    min_ratio: float = MIN_RATIO

    def strength(self, norm_text: str) -> float:
        if self.regex is not None:
            return 1.0 if self.regex.search(norm_text) else 0.0
        r = phrase_ratio(self.phrase, norm_text)
        return r if r >= self.min_ratio else 0.0


@dataclass(frozen=True)
class DocType:
    id: str
    name: str
    threshold: float
    signals: tuple[Signal, ...]
    waive_flags: frozenset[str]
    max_img_body: float | None
    source: str = ""

    @classmethod
    def from_toml(cls, path: Path | str, data: bytes | None = None) -> "DocType":
        raw = tomllib.loads((data if data is not None else Path(path).read_bytes()).decode("utf-8"))
        try:
            sigs = []
            for s in raw["signals"]:
                w = float(s.get("weight", 1))
                if "phrase" in s:
                    sigs.append(Signal(w, phrase=normalise(s["phrase"]), min_ratio=float(s.get("min_ratio", MIN_RATIO))))
                elif "regex" in s:
                    sigs.append(Signal(w, regex=re.compile(s["regex"])))
                else:
                    raise DocTypeError(f"{path}: a signal needs 'phrase' or 'regex'")
            waive = raw.get("waive", {})
            t = cls(id=raw["id"], name=raw.get("name", raw["id"]), threshold=float(raw.get("threshold", 0.7)),
                    signals=tuple(sigs), waive_flags=frozenset(waive.get("flags", [])),
                    max_img_body=float(waive["max_img_body"]) if "max_img_body" in waive else None,
                    source=str(path))
        except KeyError as e:
            raise DocTypeError(f"{path}: missing key {e}") from None
        if not t.signals or sum(s.weight for s in t.signals) <= 0:
            raise DocTypeError(f"{path}: no signals with a positive weight")
        return t

    def score(self, norm_text: str) -> float:
        total = sum(s.weight for s in self.signals)
        return round(sum(s.weight * s.strength(norm_text) for s in self.signals) / total, 3)

    def waived(self, flags: list[str], img_body: float | None) -> set[str]:
        """Flags this type waives on a page with the given image coverage."""
        if self.max_img_body is not None and (img_body or 0) > self.max_img_body:
            return set()
        return set(flags) & self.waive_flags


def _search_dirs() -> list[Path]:
    env = os.environ.get("RIPDOC_DOCTYPE_PATH", "")
    return [Path(d) for d in env.split(os.pathsep) if d]


@lru_cache(maxsize=None)
def _load_all(env: str) -> tuple[DocType, ...]:
    types: dict[str, DocType] = {}
    for f in sorted(files("ripdoc").joinpath("doctypes").iterdir(), key=lambda f: f.name):
        if f.name.endswith(".toml"):
            t = DocType.from_toml(f"built-in:{f.name}", f.read_bytes())
            types[t.id] = t
    for d in _search_dirs():
        if d.is_dir():
            for f in sorted(d.glob("*.toml")):
                t = DocType.from_toml(f)
                types[t.id] = t
    return tuple(types.values())


def load_all() -> tuple[DocType, ...]:
    return _load_all(os.environ.get("RIPDOC_DOCTYPE_PATH", ""))


def match(text: str, types: tuple[DocType, ...] | None = None) -> tuple[DocType | None, float | None]:
    """The best matching page type and its score, or (None, best score below threshold)."""
    types = load_all() if types is None else types
    if not types or not text.strip():
        return None, None
    norm = normalise(text)
    scored = [(t.score(norm), t) for t in types]
    hits = [(s, t) for s, t in scored if s >= t.threshold]
    if hits:
        s, t = max(hits, key=lambda h: h[0])
        return t, s
    return None, max(s for s, _ in scored)
