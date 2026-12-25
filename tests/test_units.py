"""Unit tests without external programs: metrics, profiles, type detection."""
import io
import zipfile

import pytest

from ripdoc import metrics, profiles, sniff

CZECH = ("Krajský soud v Praze rozhodl ve věci dlužníka tak, že insolvenční správce je povinen "
         "do patnácti dnů od právní moci tohoto usnesení předložit soudu zprávu o plnění oddlužení, "
         "a to podle zákona a vyhlášky, které se na řízení vztahují.")
ENGLISH = ("The court decided in the matter of the debtor that the insolvency administrator must "
           "submit a report on the performance of the debt relief to the court within fifteen days "
           "after this resolution becomes final, as required by the law and the decree.")
GARBLED = (("3UD]H QiPČVWt .LQVNêFK 6RXG Y 3UDH GOXåQtN LQVROYHQþQt VSUiYFH SRGOH ]iNRQD "
            "3UD]H 'Oxå 9 SUiYQt PRFL 8VQHVHQt ]SUiYX R SOQČQt RGGOXåHQt ,QVROYHQþQt NUDMVNê ") * 2)


def test_wordlike_separates_text_from_garbage():
    assert metrics.wordlike(CZECH) > 0.8
    assert metrics.wordlike(ENGLISH) > 0.8
    assert metrics.wordlike(GARBLED) < 0.5


def test_wordlike_ignores_numbers():
    table = " ".join(["1 089,00", "2 500,00Kč", "12,2022 %"] * 10) + " " + CZECH
    assert metrics.wordlike(table) == metrics.wordlike(CZECH)


def test_short_text_has_no_score():
    assert metrics.wordlike("krátký text") is None
    assert metrics.stopword_ratio("krátký text", frozenset({"text"})) == (None, 2)


def test_default_profile_is_czech(monkeypatch):
    monkeypatch.delenv("RIPDOC_LANG", raising=False)
    langs = profiles.resolve()
    assert langs.codes == "cs"
    assert langs.ocr == "ces+eng"
    assert langs.readable(CZECH) is True
    assert langs.readable(GARBLED) is False


def test_combined_profiles():
    langs = profiles.resolve("cs+en")
    assert langs.ocr == "ces+eng"
    assert langs.best(ENGLISH)[0] == "en"
    assert langs.best(CZECH)[0] == "cs"
    assert profiles.resolve("cs").foreign(ENGLISH)
    assert not langs.foreign(ENGLISH)


def test_user_profile_overrides_and_extends(tmp_path, monkeypatch):
    (tmp_path / "de.toml").write_text(
        'code = "de"\nname = "Deutsch"\nocr = ["deu"]\nstopwords = "der die das und ist nicht"\n', encoding="utf-8")
    monkeypatch.setenv("RIPDOC_PROFILE_PATH", str(tmp_path))
    assert "de" in profiles.available()
    de = profiles.load("de")
    assert de.ocr == ("deu",) and de.stopword_ratio == 0.12
    assert profiles.resolve("cs+de").ocr == "ces+eng+deu"


def test_unknown_profile():
    with pytest.raises(profiles.ProfileError, match="unknown language profile"):
        profiles.resolve("xx")


def test_invalid_profile(tmp_path, monkeypatch):
    (tmp_path / "ar.toml").write_text('code = "ar"\nocr = ["ara"]\nscript = "arabic"\nstopwords = "و"\n')
    monkeypatch.setenv("RIPDOC_PROFILE_PATH", str(tmp_path))
    with pytest.raises(profiles.ProfileError, match="unsupported script"):
        profiles.load("ar")


def _zip(names):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for n in names:
            z.writestr(n, "x")
    return b.getvalue()


def test_sniff():
    assert sniff.sniff_bytes(b"%PDF-1.7\n...") == sniff.PDF
    assert sniff.sniff_bytes(b"\r\n%PDF-1.4") == sniff.PDF
    assert sniff.sniff_bytes(_zip(["[Content_Types].xml", "word/document.xml"])) == sniff.DOCX
    assert sniff.sniff_bytes(_zip(["xl/workbook.xml"])) == sniff.XLSX
    assert sniff.sniff_bytes(_zip(["a.txt"])) == sniff.ZIP
    ole = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 100
    assert sniff.sniff_bytes(ole + "WordDocument".encode("utf-16-le")) == sniff.DOC
    assert sniff.sniff_bytes(ole) == sniff.OLE
    assert sniff.sniff_bytes(b"hello") is None
