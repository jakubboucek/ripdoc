"""Thin wrappers around the external programs ripdoc drives."""
from __future__ import annotations

import shutil
import subprocess


def run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, check=False, **kw)


def have(program: str) -> bool:
    return shutil.which(program) is not None


def pdftotext(path: str, *, layout: bool = False) -> str:
    cmd = ["pdftotext", "-enc", "UTF-8"] + (["-layout"] if layout else []) + [path, "-"]
    r = run(cmd)
    if r.returncode != 0:
        raise RuntimeError(f"pdftotext failed on {path}: {r.stderr.decode('utf-8', 'replace').strip()}")
    return r.stdout.decode("utf-8", "replace")


def split_pages(text: str) -> list[str]:
    pages = text.split("\f")
    if pages and not pages[-1].strip():
        pages = pages[:-1]
    return pages


def pdftotext_pages(path: str) -> list[str]:
    return split_pages(pdftotext(path))


def first_line(cmd: list[str]) -> str | None:
    try:
        r = run(cmd)
    except FileNotFoundError:
        return None
    out = (r.stdout or r.stderr).decode("utf-8", "replace").strip().splitlines()
    return out[0].strip() if out else None


def tesseract_langs() -> set[str]:
    r = run(["tesseract", "--list-langs"])
    lines = r.stdout.decode("utf-8", "replace").splitlines()
    return {ln.strip() for ln in lines[1:] if ln.strip()}


def versions() -> dict[str, str | None]:
    from . import __version__, fix, probe

    v = {"ripdoc": __version__, "probe": str(probe.PROBE_VERSION)}
    v.update(fix.versions())
    v["poppler"] = first_line(["pdftotext", "-v"])
    v["tesseract"] = first_line(["tesseract", "--version"])
    v["ocrmypdf"] = first_line(["ocrmypdf", "--version"])
    v["ghostscript"] = first_line(["gs", "--version"])
    v["libreoffice"] = first_line(["soffice", "--version"]) if have("soffice") else None
    return v
