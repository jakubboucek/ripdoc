# ripdoc

**Rip the text out of documents – and say how far to trust it.**

ripdoc turns PDFs and Word documents into machine-readable text, page by page, with a
quality verdict for every page. It was built for documents that defeat ordinary
extractors: court and registry PDFs whose fonts copy out as garbage, scans and
screenshots inside filings, PDF portfolios with the real content tucked away as
attachments, and Word files disguised as `.pdf`.

It is tuned and tested on Czech official documents (the default language profile is
Czech); other languages are added through [language profiles](#languages).

## Why another PDF text extractor?

General-purpose converters assume that a PDF's text layer tells the truth. Documents
published by Czech courts and public registries often do not: their generators embed
fonts without a ToUnicode map, so the page looks right but copies out as garbage; filings
arrive as scans or with screenshots pasted in; delivery receipts and court instructions
hide as attachments of PDF portfolios; Word documents are attached under a `.pdf` name.

We compared [microsoft/markitdown](https://github.com/microsoft/markitdown) (0.1.10, local
converters only) with ripdoc's pipeline on the hardest documents of one insolvency case:

| Problem | markitdown | ripdoc |
|---|---|---|
| fonts without ToUnicode (most problem documents) | `(cid:46)(cid:85)…`, 0–18 % of the words | font repair, full text |
| scans, screenshots | no local OCR (only Azure or an LLM) | local OCR, only on the pages that need it |
| text layer present but tricky | words glued together (`KrajskýsoudvPraze`), faux-bold doubled (`ooddlluužžeenníí`) | `pdftotext` spacing and deduplication |
| PDF portfolios | only the "open in Acrobat 9" cover page | every attachment unpacked and processed |
| page boundaries | lost, one Markdown stream | kept, quality per page |

markitdown is a fine converter of Office formats to Markdown; it is not built for
documents whose text layer lies.

ripdoc is optimised for that environment – Czech government documents as they are
published in public registries – and adds what makes processing large volumes
affordable: **measured signals of extraction quality**. Each document is analysed before
anything expensive runs (fonts, readability of the text in the selected languages,
image coverage, a quick OCR of the page rendered without its text layer), so the costly
steps – font repair, OCR – run only where they are needed. Each page then gets flags that
say whether its text can be trusted. Language models, which are expensive at volume, are
needed neither to choose the method nor to check every page: only the pages flagged
`needs_check` are worth a look, by a person or a model.

## What it does

For every document ripdoc decides on its own what it needs:

| Action | When | How |
|---|---|---|
| `plain` | the text layer is fine | `pdftotext` |
| `fix` | fonts without a ToUnicode map (text renders, copies out as `3UD]H QiPČVWt`) | [isirfix](https://git.blba.cz/public-projects/isirfix) rebuilds the maps, then `pdftotext` |
| `ocr` | text only in images (scans, screenshots), or no text layer | `ocrmypdf --redo-ocr` + tesseract only where content is in images; vector text stays |
| `ocr-force` | the text layer is unreadable even after the font repair | whole pages rasterised and OCRed |
| `unpack` | PDF portfolio / embedded files | every embedded file is unpacked and processed recursively |

Whatever the action, pages whose text is still unreadable afterwards – glyphs the font
repair could not map, garbage text that `--redo-ocr` keeps because it is vector text – are
rasterised and OCRed one by one (`ocrmypdf --force-ocr --pages`, `work/ocr-fallback.pdf`).
The OCR text replaces the page's text only when it is better; such pages carry the flag
`ocr_fallback` and are listed in `ocr_fallback_pages`.

Word documents (`.docx`, legacy `.doc`) are detected by content, not by name. With
LibreOffice (the `:doc` image) they are converted to PDF and go through the same
page-based pipeline; a `.docx` also gets a Markdown rendition (mammoth).

How the decision is made: fonts are inspected with `pdffonts`; text quality is measured
by two signals (share of word-shaped tokens, share of common words of the language);
image placement is computed from the content stream; and every page is rendered
*without its vector text* and OCRed quickly to find text hidden in graphics – a
letterhead logo does not count, a screenshot of an e-mail does.

Every page then gets quality flags; `needs_check` marks pages that should be verified
against the rendered page:

| Flag | Meaning | needs_check |
|---|---|---|
| `garbled` | word-shaped tokens below 0.5 | yes |
| `unresolved_glyphs` | more than 3 U+FFFD characters | yes |
| `low_ocr_conf` | mean OCR confidence below 80 | yes |
| `grey_zone_not_ocr` | a few words in graphics, but the page was not OCRed | yes |
| `graphic_without_text` | no text, images over ≥ 50 % of the page body | yes |
| `redacted` | no text, one solid black block over ≥ 85 % of the page body (blacked out when anonymised) | no |
| `foreign_language` | readable, but none of the selected languages | no |
| `ocr`, `ocr_fallback`, `empty`, `few_unresolved_glyphs` | information | no |

Known standard forms can waive some flags, see [Page types](#page-types).

## Usage

Images on Docker Hub ([`jakubboucek/ripdoc`](https://hub.docker.com/r/jakubboucek/ripdoc)), mirrored
to `ghcr.io/jakubboucek/ripdoc`, for amd64 and arm64. Tags: `:pdf`, `:doc` (latest release),
`:0.1-pdf`, `:0.1.0-doc` and so on (pinned).

- `jakubboucek/ripdoc:pdf` – PDF tooling: poppler, qpdf, ghostscript, ocrmypdf, tesseract (`ces`, `eng`), pikepdf, mammoth, isirfix
- `jakubboucek/ripdoc:doc` – `:pdf` + LibreOffice for legacy `.doc` and page-faithful `.docx`, with substitutes for
  Office fonts common in Czech letters: metric-compatible Liberation (Times New Roman, Arial,
  Courier New), Carlito (Calibri), Caladea (Cambria), Tahoma (Wine), URW P052/C059 (Book Antiqua,
  Palatino Linotype, Century Schoolbook) and EB Garamond for Garamond (similar design, different
  metrics: line breaks may differ from Word)

```sh
docker run --rm --network none --read-only --tmpfs /tmp \
  -v "$PWD:/work" jakubboucek/ripdoc:doc process filing.pdf -o out/filing
```

Output directory:

```
result.json   type, analysis, action, per-page quality, attachments, tool versions
text.txt      text, pages separated by form feed (\f); a portfolio has the text of all
              embedded files, each under "===== <file> ====="
text.md       Markdown of a .docx
work/         fixed.pdf, ocr.pdf (PDF with text layer), ocr-only.txt, ocr-fallback.pdf
              (pages OCRed because their text layer was unreadable), converted.pdf, logs
attachments/  embedded files unchanged (NN-<name>) and NN-<name>/ processed the same way
```

A finished output directory is reused when the input, the ripdoc and analysis version and
the languages match; `--force` redoes it.

Other commands: `ripdoc probe <pdf>…` (analysis only, JSON), `ripdoc langs` (profiles and
OCR models), `ripdoc version` (versions of all tools – record them with the text).

Python, inside the image:

```python
import ripdoc
result = ripdoc.process("filing.pdf", "out/filing", lang="cs+en")
result["action"], result["check_pages"]
```

## Page types

Some pages are standard forms whose flags are known to be harmless: the Czech POINT
conversion clause has a clean text layer and a small stamp or QR code whose OCR always has
low confidence. Page types recognise such forms by their fixed wording and say which flags
do not make the page one to check. The page then gets `page_type` and `page_type_score`,
and the waived flags in `check_waived`; the flags themselves stay in `flags`.

A page type is a TOML file; built in is `cz-conversion-clause`, more are added at runtime
from directories in `RIPDOC_DOCTYPE_PATH` (a type with the same `id` overrides a built-in
one):

```toml
id = "cz-conversion-clause"
name = "Czech POINT conversion clause"
threshold = 0.7                 # share of the total weight a page needs

[[signals]]                     # phrase: compared without case and diacritics, fuzzily
phrase = "Doložka z konverze dokumentu do elektronické podoby"
weight = 3
min_ratio = 0.85                # optional similarity needed (default 0.85)

[[signals]]                     # regex on the normalised text (lower case, no diacritics)
regex = "czechpoint cz overovacidolozky"
weight = 1

[waive]
flags = ["low_ocr_conf"]        # do not make the page one to check
max_img_body = 0.15             # only when images cover at most this share of the body
```

The score is the weighted share of matched signals (a phrase counts with its similarity),
so a page still matches when OCR misreads a word or two. Unresolved glyphs, garbled text and
the like are waived only if a type lists them.

## Languages

A language profile says which OCR models to use and which common words make text
"readable" in that language. Built in: `cs` (default) and `en`.

```sh
ripdoc process doc.pdf --lang cs+en       # or RIPDOC_LANG=cs+en
```

Profiles combine like tesseract languages: `cs+en` OCRs with the models of both and a
page is readable when it is readable in at least one.

Adding a language at runtime takes a profile file and the OCR model:

```toml
# /etc/ripdoc/profiles/de.toml   (or any directory listed in RIPDOC_PROFILE_PATH)
code = "de"
name = "Deutsch"
ocr = ["deu"]
script = "latin"
stopwords = "der die das und ist nicht ein eine zu den von mit sich des auf für im dem"

[thresholds]
stopword_ratio = 0.12
foreign_below = 0.08
```

```dockerfile
FROM jakubboucek/ripdoc:pdf
USER root
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr-deu \
    && rm -rf /var/lib/apt/lists/*
COPY de.toml /etc/ripdoc/profiles/
USER ripdoc
```

`ripdoc langs` shows which profiles are usable and which OCR models are missing.
Thresholds of a new language should be checked on a few known-good documents of that
language; the `wordlike` signal works for any script with letter case (Latin, Cyrillic,
Greek), other scripts are not supported yet.

## Building

```sh
docker build -f docker/Dockerfile --target pdf -t ripdoc:pdf .
docker build -f docker/Dockerfile --target doc -t ripdoc:doc .
```

The font repair ([isirfix](https://git.blba.cz/public-projects/isirfix), MIT) is
installed from a pinned commit by default. Pick another version, a local checkout, or
none (PDFs with broken fonts then fall back to forced OCR):

```sh
docker build ... --build-arg ISIRFIX="isirfix @ https://git.blba.cz/public-projects/isirfix/-/archive/<ref>/isirfix-<ref>.tar.gz"
docker build ... --build-context isirfix=../isirfix
docker build ... --build-arg ISIRFIX=
```

Tests run in the test image:

```sh
docker build -f docker/Dockerfile --target test -t ripdoc:test .
docker run --rm ripdoc:test
```

## Licence

[MIT](LICENSE). The images also contain third-party software under its own licences,
among them [isirfix](https://git.blba.cz/public-projects/isirfix) (MIT) and EB Garamond
(SIL Open Font License, licence text next to the font files). The test documents in
`tests/fixtures/` are public documents of the Czech insolvency registry included for
testing, see [tests/fixtures/README.md](tests/fixtures/README.md).
