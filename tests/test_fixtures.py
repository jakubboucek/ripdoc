"""End-to-end tests on real documents (tests/fixtures, described in tests/fixtures/README.md).

Expectations live in tests/expected.json: the chosen action, pages sent to OCR, pages to
check, and phrases the text must contain (and garbage it must not). Text is compared by
phrases, not byte for byte, because OCR output may shift between tesseract versions.
"""
import json
from pathlib import Path

import pytest

import ripdoc
from ripdoc import fix, office

HERE = Path(__file__).parent
EXPECTED = json.loads((HERE / "expected.json").read_text(encoding="utf-8"))


def _norm(s: str) -> str:
    return " ".join(s.split())


@pytest.fixture(scope="session")
def results(tmp_path_factory):
    cache = {}

    def get(name):
        if name not in cache:
            out = tmp_path_factory.mktemp(name)
            cache[name] = (ripdoc.process(HERE / "fixtures" / name, out, lang="cs"), out)
        return cache[name]

    return get


def _check(r, out, exp):
    assert r["status"] == "ok", r["errors"]
    if "action" in exp:
        assert r["action"] == exp["action"]
    if "image_text_pages" in exp:
        assert r["probe"]["image_text_pages"] == exp["image_text_pages"]
    if "pages" in exp:
        assert len(r["pages"]) == exp["pages"]
    if "check_pages" in exp:
        assert r["check_pages"] == exp["check_pages"]
    if "ocr_fallback_pages" in exp:
        assert r.get("ocr_fallback_pages", []) == exp["ocr_fallback_pages"]
    for page, flags in exp.get("page_flags", {}).items():
        got = r["pages"][int(page) - 1]["flags"]
        for f in flags:
            assert (f[1:] not in got) if f.startswith("!") else (f in got), (page, f, got)
    for page, t in exp.get("page_types", {}).items():
        assert r["pages"][int(page) - 1].get("page_type") == t, r["pages"][int(page) - 1]
    text = _norm((out / "text.txt").read_text(encoding="utf-8"))
    for phrase in exp.get("contains", []):
        assert _norm(phrase) in text
    for phrase in exp.get("not_contains", []):
        assert _norm(phrase) not in text
    for f in exp.get("files", []):
        assert (out / f).exists(), f
    for i, sub in enumerate(exp.get("attachments", [])):
        a = r["attachments"][i]
        assert a["type"] == sub["type"], a
        _check(json.loads((out / a["result"] / "result.json").read_text(encoding="utf-8")), out / a["result"], sub)


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_fixture(name, results):
    exp = EXPECTED[name]
    needs = set(exp.get("needs", []))
    if "fix" in needs and not fix.available():
        pytest.skip("isirfix is not installed")
    if "office" in needs and not office.can_convert():
        pytest.skip("LibreOffice is not installed (:doc image)")
    r, out = results(name)
    _check(r, out, exp)


def test_reuse(results, tmp_path):
    src = HERE / "fixtures" / "B-35-plain.pdf"
    first = ripdoc.process(src, tmp_path / "o")
    again = ripdoc.process(src, tmp_path / "o")
    assert again.get("reused") and again["source"]["sha256"] == first["source"]["sha256"]
    assert not ripdoc.process(src, tmp_path / "o", lang="cs+en").get("reused")


def test_without_font_repair_falls_back_to_forced_ocr(tmp_path, monkeypatch):
    if not office.tools.have("ocrmypdf"):
        pytest.skip("ocrmypdf is not installed")
    monkeypatch.setattr(fix, "_isirfix", None)
    r = ripdoc.process(HERE / "fixtures" / "B-28-broken-fonts.pdf", tmp_path / "o", lang="cs")
    assert r["status"] == "ok", r["errors"]
    assert r["action"] == "ocr-force"
    assert "font repair (isirfix) is not installed" in r["probe"]["reasons"]
    assert "příspěvek na mobilitu" in _norm((tmp_path / "o" / "text.txt").read_text(encoding="utf-8"))
