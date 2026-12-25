"""Language profiles: which OCR models to use and how to tell readable text from garbage.

A profile is a TOML file ``<code>.toml``. Built-in profiles live in ``ripdoc/profiles/``;
more can be added at runtime by pointing ``RIPDOC_PROFILE_PATH`` (``:``-separated
directories) at a folder with further ``.toml`` files. A profile found there overrides a
built-in one of the same code.

Profiles combine with ``+`` like tesseract languages: ``cs+en`` OCRs with every model of
both and counts a text as readable when it is readable in at least one of them.
"""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from importlib.resources import files
from pathlib import Path

from . import metrics

DEFAULT_LANG = "cs"
SCRIPTS = {"latin"}  # metric variants implemented in metrics.py


class ProfileError(ValueError):
    pass


@dataclass(frozen=True)
class Profile:
    code: str
    name: str
    ocr: tuple[str, ...]
    script: str
    stopwords: frozenset[str]
    stopword_ratio: float = 0.12
    foreign_below: float = 0.08
    source: str = ""

    @classmethod
    def from_toml(cls, path: Path | str, data: bytes | None = None) -> "Profile":
        raw = tomllib.loads((data if data is not None else Path(path).read_bytes()).decode("utf-8"))
        try:
            th = raw.get("thresholds", {})
            p = cls(
                code=raw["code"],
                name=raw.get("name", raw["code"]),
                ocr=tuple(raw["ocr"]),
                script=raw.get("script", "latin"),
                stopwords=frozenset(w.lower() for w in raw["stopwords"].split()),
                stopword_ratio=float(th.get("stopword_ratio", 0.12)),
                foreign_below=float(th.get("foreign_below", 0.08)),
                source=str(path),
            )
        except KeyError as e:
            raise ProfileError(f"{path}: missing key {e}") from None
        if p.script not in SCRIPTS:
            raise ProfileError(f"{path}: unsupported script {p.script!r} (supported: {', '.join(sorted(SCRIPTS))})")
        if not p.ocr or not p.stopwords:
            raise ProfileError(f"{path}: 'ocr' and 'stopwords' must not be empty")
        return p


def _search_dirs() -> list[Path]:
    env = os.environ.get("RIPDOC_PROFILE_PATH", "")
    return [Path(d) for d in env.split(os.pathsep) if d]


def available() -> dict[str, str]:
    """Code → source of every profile that can be loaded (user directories win)."""
    out = {}
    for f in files("ripdoc").joinpath("profiles").iterdir():
        if f.name.endswith(".toml"):
            out[f.name[:-5]] = f"built-in:{f.name}"
    for d in _search_dirs():
        if d.is_dir():
            for f in sorted(d.glob("*.toml")):
                out[f.stem] = str(f)
    return out


def load(code: str) -> Profile:
    for d in reversed(_search_dirs()):
        f = d / f"{code}.toml"
        if f.is_file():
            return Profile.from_toml(f)
    f = files("ripdoc").joinpath("profiles", f"{code}.toml")
    if f.is_file():
        return Profile.from_toml(f"built-in:{code}.toml", f.read_bytes())
    raise ProfileError(f"unknown language profile {code!r}; available: {', '.join(sorted(available()))}")


@dataclass(frozen=True)
class Languages:
    """One or more profiles used together (``cs+en``)."""

    profiles: tuple[Profile, ...]
    spec: str = field(default="")

    @property
    def codes(self) -> str:
        return "+".join(p.code for p in self.profiles)

    @property
    def ocr(self) -> str:
        """Tesseract ``-l`` argument: every model of every profile, in order, without duplicates."""
        seen = []
        for p in self.profiles:
            for m in p.ocr:
                if m not in seen:
                    seen.append(m)
        return "+".join(seen)

    def scores(self, text: str) -> dict[str, float | None]:
        return {p.code: metrics.stopword_ratio(text, p.stopwords)[0] for p in self.profiles}

    def best(self, text: str) -> tuple[str | None, float | None, int]:
        """(code, ratio, tokens) of the profile the text fits best."""
        tokens = 0
        best_code, best = None, None
        for p in self.profiles:
            r, tokens = metrics.stopword_ratio(text, p.stopwords)
            if r is not None and (best is None or r > best):
                best_code, best = p.code, r
        return best_code, best, tokens

    def readable(self, text: str) -> bool | None:
        """True if the text reads as one of the languages; None if too short to say."""
        any_score = False
        for p in self.profiles:
            r, _ = metrics.stopword_ratio(text, p.stopwords)
            if r is None:
                continue
            any_score = True
            if r >= p.stopword_ratio:
                return True
        return False if any_score else None

    def foreign(self, text: str) -> bool:
        """Readable-looking text that is none of the languages (all ratios below foreign_below)."""
        rs = [(metrics.stopword_ratio(text, p.stopwords)[0], p.foreign_below) for p in self.profiles]
        return bool(rs) and all(r is not None and r < lim for r, lim in rs)


def resolve(spec: str | None = None) -> Languages:
    spec = spec or os.environ.get("RIPDOC_LANG") or DEFAULT_LANG
    codes = [c.strip() for c in spec.split("+") if c.strip()]
    if not codes:
        raise ProfileError("empty language specification")
    return Languages(tuple(load(c) for c in codes), spec)
