# ripdoc

**Rip the text out of documents – and say how far to trust it.**

ripdoc turns PDFs and Word documents into machine-readable text, page by page, with a
quality verdict for every page. It was built for documents that defeat ordinary
extractors: court and registry PDFs whose fonts copy out as garbage, scans and
screenshots inside filings, PDF portfolios with the real content tucked away as
attachments, and Word files disguised as `.pdf`.

It is tuned and tested on Czech official documents (the default language profile is
Czech); other languages are added through [language profiles](#languages).

## What it does

For every document ripdoc decides on its own what it needs:

| Action | When | How |
|---|---|---|
| `plain` | the text layer is fine | `pdftotext` |
| `fix` | fonts without a ToUnicode map (text renders, copies out as `3UD]H QiPČVWt`) | [isirfix](https://git.blba.cz/public-projects/isirfix) rebuilds the maps, then `pdftotext` |
| `ocr` | text only in images (scans, screenshots), or no text layer | `ocrmypdf --redo-ocr` + tesseract only where content is in images; vector text stays |
| `ocr-force` | the text layer is unreadable even after the font repair | whole pages rasterised and OCRed |
| `unpack` | PDF portfolio / embedded files | every embedded file is unpacked and processed recursively |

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
| `foreign_language` | readable, but none of the selected languages | no |
| `ocr`, `empty`, `few_unresolved_glyphs` | information | no |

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
work/         fixed.pdf, ocr.pdf (PDF with text layer), ocr-only.txt, converted.pdf, logs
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

To be decided. Test documents in `tests/fixtures/` are public documents of the Czech
insolvency registry, see [tests/fixtures/README.md](tests/fixtures/README.md).
