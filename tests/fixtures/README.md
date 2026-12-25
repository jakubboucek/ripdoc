# Test documents

Real documents from the public Czech insolvency registry (ISIR,
[isir.justice.cz](https://isir.justice.cz)), case KSPH 68 INS 12141/2021, published there
in anonymised form. They are unchanged copies of the registry files, except
`B-3-p13-14-rotated-scan.pdf`, which is pages 13–14 of B-3 cut out with qpdf.

| File | ISIR document | What it tests |
|---|---|---|
| `B-35-plain.pdf` | B-35 | clean PDF: plain extraction, no OCR |
| `B-28-broken-fonts.pdf` | B-28 | CID fonts without ToUnicode: font repair (isirfix) |
| `B-64-letterhead-image.pdf` | B-64 | broken fonts + letterhead paper as one full-page image: must not go to OCR |
| `P3-2-image-text.pdf` | P3-2 | a claim form with text in an image on page 1: OCR |
| `B-39-screenshot.pdf` | B-39 | a screenshot inside a filing: OCR of one page |
| `B-3-p13-14-rotated-scan.pdf` | B-3, pages 13–14 | landscape scan: page rotation before OCR |
| `A-8-portfolio-docx.pdf` | A-8, side document | PDF portfolio: delivery receipts, a data box check sheet with broken fonts, and a Word .docx named `.pdf` |
| `B-1-portfolio-doc.pdf` | B-1, side document | PDF portfolio with a legacy Word .doc named `.pdf` |
