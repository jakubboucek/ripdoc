# ripdoc

Extracts machine-readable text from documents (PDF, Word) page by page with a quality
verdict per page. User documentation is in [README.md](README.md); this file is for
working on the code.

## Rules

- Everything runs in the Docker image (`docker/Dockerfile`), never on the host. The host
  needs only Docker. Nothing is installed globally.
- Code, comments, README and commit messages are in English (public project).
- No `final`-style restrictions or clever indirection: plain functions, plain dicts in results.
- The result format (`result.json`, `text.txt`, output layout) is the public API. Changing
  it is a breaking change: note it in the release notes.
- Raise `PROBE_VERSION` in `src/ripdoc/probe.py` whenever signals or thresholds of the
  analysis change: cached results of older versions are then redone.
- Domain extraction (amounts, case numbers, references between documents) does not belong
  here. ripdoc returns text and quality; meaning is the job of the projects using it.

## Layout

| Module | Role |
|---|---|
| `pipeline.py` | `process()`: type → analysis → action → text, quality, attachments; caching |
| `probe.py` | analysis of a PDF and the decision `plain` / `fix` / `ocr` / `ocr-force` / `unpack` |
| `metrics.py` | language-neutral `wordlike`, `stopword_ratio` |
| `profiles.py` | language profiles (`profiles/*.toml`, `RIPDOC_PROFILE_PATH`), combination `cs+en` |
| `quality.py` | per-page flags and `needs_check`, which unreadable pages get fallback OCR |
| `doctypes.py` | known page types (`doctypes/*.toml`, `RIPDOC_DOCTYPE_PATH`): weighted fuzzy signals, waived flags |
| `fix.py` | optional isirfix (font repair); without it broken fonts go to `ocr-force` |
| `unpack.py` | embedded files of portfolios (name tree, file attachment annotations) |
| `sniff.py` | real file type from content (Word files named `.pdf`) |
| `office.py` | LibreOffice conversion (`:doc` image), mammoth for `.docx` |
| `cli.py` | `ripdoc process | probe | langs | version` |

## Images and isirfix

- Targets `pdf`, `doc` (+ LibreOffice) and `test` (+ pytest and tests) in one Dockerfile.
- isirfix (MIT) lives on GitLab (`git.blba.cz/public-projects/isirfix`), this project on
  GitHub. The image installs it from `ARG ISIRFIX` in the Dockerfile, a pip specification
  pinned to a commit archive; bump the pin deliberately (a new glyph DB changes extracted
  text). For development of both, `--build-context isirfix=<checkout>` installs a local
  checkout instead: it is bind-mounted and only its package files are installed.
- `--build-arg ISIRFIX=` builds without it: PDFs with broken fonts then go to `ocr-force`
  and the tests that need isirfix are skipped.
- Without isirfix the tests that need it are skipped.

## Tests

```sh
docker build -f docker/Dockerfile --target test -t ripdoc:test .
docker run --rm ripdoc:test            # all
docker run --rm ripdoc:test -k units   # without external programs
```

- `tests/test_units.py`: metrics, profiles, type detection.
- `tests/test_fixtures.py` + `tests/expected.json`: real documents from `tests/fixtures/`
  (see its README). Text is checked by phrases, not byte for byte, because OCR output may
  shift between tesseract versions. When an expectation changes, check the page visually
  (render with `pdftoppm`) before updating it.

## Origin

The pipeline was developed in a project analysing one Czech insolvency case; its
thresholds were calibrated on the documents of that case. When ripdoc was extracted
(v0.1.0), it was run on all 129 documents of the case (92 main documents, 29 portfolios,
8 originals of filings): the same action for every document and the same text for 127;
the other two are Word documents converted by LibreOffice, where a different substitute
for Garamond moved one line break. Pages to check matched except pages verified by hand
in that project.
