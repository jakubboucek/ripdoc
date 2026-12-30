"""Unit tests without external programs: metrics, profiles, type detection, page types, quality."""
import io
import zipfile

import pytest

from ripdoc import doctypes, metrics, profiles, quality, sniff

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


# Text layer of a conversion clause (KSPH 60 INS 19742/2024-P10-1, page 6), with the OCR-style
# damage seen in the registry: unmapped capitals and a missing diacritic.
CLAUSE = """Doložka z konverze dokumentu do elektronické podoby – na žádost
Dokument 166373715-13654-240726143753.pdf vznikl převedením listinného dokumentu do elektronického
dokumentu pod pořadovým číslem 16637371513654-240726143753. Vzniklý dokument obsahem odpovídá
vstupnímu dokumentu. Počet stran dokumentu: 1
Konverzi provedl subjekt: Voi\ufffdt Luděk, advokát
Jméno a příjmení osoby, ktera konverzi provedla: LUD\ufffdK VOI\ufffdT
Konverzí dokumentu se nepotvrzuje správnost a pravdivost údajů obsažených v dokumentu. Kontrolu
doložky lze provést v centrální evidenci doložek na adrese https://www.czechpoint.cz/overovacidolozky ."""


def test_normalise_drops_case_diacritics_and_punctuation():
    assert doctypes.normalise("Doložka – z KONVERZE, dokumentu!") == "dolozka z konverze dokumentu"


def test_phrase_ratio_tolerates_ocr_errors():
    text = doctypes.normalise("Dolozka z konverse dokumentu do elektronicke podoby – na zadost")
    assert doctypes.phrase_ratio(doctypes.normalise("Doložka z konverze dokumentu do elektronické podoby"), text) > 0.9
    assert doctypes.phrase_ratio("uplne jina veta", text) < 0.6


def test_conversion_clause_is_recognised():
    t, score = doctypes.match(CLAUSE)
    assert t is not None and t.id == "cz-conversion-clause" and score >= 0.9
    assert doctypes.match(CZECH)[0] is None


def test_page_type_waives_only_listed_flags_and_small_images():
    langs = profiles.resolve("cs")
    pp = {"img_body": 0.05, "ocr_conf": 10.0}
    q = quality.page_quality(CLAUSE, pp, "SAG", langs)
    assert q["page_type"] == "cz-conversion-clause" and q["check_waived"] == ["low_ocr_conf"]
    assert "low_ocr_conf" in q["flags"] and not q["needs_check"]
    # A large image on the page: the exception does not apply.
    big = quality.page_quality(CLAUSE, {"img_body": 0.6, "ocr_conf": 10.0}, "SAG", langs)
    assert big["needs_check"] and "check_waived" not in big
    # Unresolved glyphs are not waived.
    broken = CLAUSE + " \ufffd\ufffd\ufffd\ufffd"
    assert quality.page_quality(broken, pp, "SAG", langs)["needs_check"]


def test_user_page_types(tmp_path, monkeypatch):
    (tmp_path / "receipt.toml").write_text(
        'id = "test-receipt"\nthreshold = 0.5\n[[signals]]\nphrase = "Potvrzení o dodání a doručení"\nweight = 1\n'
        '[waive]\nflags = ["low_ocr_conf"]\n', encoding="utf-8")
    monkeypatch.setenv("RIPDOC_DOCTYPE_PATH", str(tmp_path))
    t, _ = doctypes.match("Potvrzeni o dodani a doruceni do datove schranky")
    assert t is not None and t.id == "test-receipt"
    (tmp_path / "bad.toml").write_text('id = "bad"\n[[signals]]\nweight = 1\n', encoding="utf-8")
    monkeypatch.setenv("RIPDOC_DOCTYPE_PATH", str(tmp_path) + ":")
    with pytest.raises(doctypes.DocTypeError):
        doctypes.load_all()


def test_redacted_page_needs_no_check():
    langs = profiles.resolve("cs")
    black = quality.page_quality("", {"img_body": 1.0, "black_cover": 1.0, "black_purity": 1.0}, None, langs)
    assert black["flags"] == ["redacted"] and not black["needs_check"]
    partly = quality.page_quality("", {"img_body": 1.0, "black_cover": 0.8, "black_purity": 1.0}, None, langs)
    assert "graphic_without_text" in partly["flags"] and partly["needs_check"]
    dark_mode = quality.page_quality("", {"img_body": 1.0, "black_cover": 1.0, "black_purity": 0.9}, None, langs)
    assert "graphic_without_text" in dark_mode["flags"] and dark_mode["needs_check"]


def test_fallback_text_must_be_better():
    langs = profiles.resolve("cs")
    unmapped = "\ufffd" * 200
    assert quality.unreadable(unmapped) and not quality.unreadable(CZECH)
    assert quality.better(CZECH, unmapped, langs)
    assert not quality.better("", unmapped, langs)
    assert quality.better(CZECH, GARBLED, langs)
    assert not quality.better(GARBLED, GARBLED, langs)
