"""Unpack embedded files of a PDF (portfolios, file attachment annotations).

Files are written unchanged (byte-identical with ``pdfdetach -saveall``). Looks in both
places a PDF can carry them: ``/Root/Names/EmbeddedFiles`` (name tree including ``/Kids``)
and ``/FileAttachment`` annotations. Names come from an untrusted PDF, so they are reduced
to a safe basename.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

import pikepdf

from .sniff import sniff_bytes


def _str(v):
    if v is None:
        return None
    try:
        return str(v)
    except Exception:  # noqa: BLE001
        return repr(v)


def safe_name(name: str | None, used: set[str]) -> str:
    base = re.split(r"[\\/]", name or "")[-1].strip() or "attachment"
    base = re.sub(r"[^\w.\-]+", "_", base, flags=re.UNICODE).lstrip(".") or "attachment"
    base = base[:150]
    cand, i = base, 1
    while cand.lower() in used:
        stem, dot, ext = base.rpartition(".")
        cand = f"{stem or base}-{i}{dot}{ext}" if stem else f"{base}-{i}"
        i += 1
    used.add(cand.lower())
    return cand


def _walk_name_tree(node, out, seen):
    if node.objgen in seen and node.objgen != (0, 0):
        return
    seen.add(node.objgen)
    if "/Names" in node:
        arr = node.Names
        for i in range(0, len(arr) - 1, 2):
            out.append(("EmbeddedFiles", _str(arr[i]), arr[i + 1]))
    for kid in node.get("/Kids", []):
        _walk_name_tree(kid, out, seen)


def _collect(pdf):
    found = []
    names = pdf.Root.get("/Names")
    if names is not None and "/EmbeddedFiles" in names:
        _walk_name_tree(names.EmbeddedFiles, found, set())
    for pno, page in enumerate(pdf.pages, 1):
        for annot in page.obj.get("/Annots", []):
            if annot.get("/Subtype") == "/FileAttachment" and "/FS" in annot:
                found.append((f"page {pno} annotation", None, annot.FS))
    uniq, seen = [], set()  # the same filespec can sit in the name tree and in an annotation
    for src, key, fs in found:
        og = fs.objgen
        if og != (0, 0) and og in seen:
            continue
        seen.add(og)
        uniq.append((src, key, fs))
    return uniq


def _filespec(fs):
    ef = fs.get("/EF")
    if ef is None:
        return None, {}
    stream = ef.get("/UF") or ef.get("/F") or next(iter(ef.values()), None)
    if stream is None:
        return None, {}
    params = stream.get("/Params", {})
    meta = {
        "uf": _str(fs.get("/UF")),
        "f": _str(fs.get("/F")),
        "description": _str(fs.get("/Desc")),
        "af_relationship": _str(fs.get("/AFRelationship")),
        "subtype": _str(stream.get("/Subtype")),
        "creation_date": _str(params.get("/CreationDate")),
        "mod_date": _str(params.get("/ModDate")),
        "declared_size": int(params["/Size"]) if "/Size" in params else None,
        "declared_md5": bytes(params["/CheckSum"]).hex() if "/CheckSum" in params else None,
    }
    return stream.read_bytes(), meta


def unpack(path: str | Path, out_dir: str | Path) -> dict:
    """Write embedded files to out_dir as ``NN-<name>``; return a manifest (not recursive)."""
    path, out_dir = Path(path), Path(out_dir)
    with pikepdf.open(path) as pdf:
        coll = pdf.Root.get("/Collection")
        info = {
            "pages": len(pdf.pages),
            "is_portfolio": coll is not None,
            "collection_initial_document": _str(coll.get("/D")) if coll is not None else None,
            "attachments": [],
        }
        items = _collect(pdf)
        if not items:
            return info
        out_dir.mkdir(parents=True, exist_ok=True)
        used: set[str] = set()
        for n, (src, key, fs) in enumerate(items, 1):
            data, meta = _filespec(fs)
            if data is None:
                info["attachments"].append({"index": n, "found_in": src, "error": "filespec without data"})
                continue
            orig = meta["uf"] or meta["f"] or key
            fname = safe_name(f"{n:02d}-{orig}", used)
            (out_dir / fname).write_bytes(data)
            md5 = hashlib.md5(data).hexdigest()  # noqa: S324 – compared with the PDF's own checksum
            info["attachments"].append({
                "index": n,
                "file": fname,
                "original_name": orig,
                "name_tree_key": key,
                "found_in": src,
                "size": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
                "md5_matches_declared": (md5 == meta["declared_md5"]) if meta["declared_md5"] else None,
                "type": sniff_bytes(data),
                **{k: v for k, v in meta.items() if k not in ("uf", "f")},
            })
        return info
