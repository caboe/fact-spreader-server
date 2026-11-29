# Extraction benchmark

Date: synthetic 2026-11-24; real corpus 2026-11-28. Environment: macOS arm64, Python 3.12.2, reportlab 5.1.0,
trafilatura 2.4.0, RapidOCR 1.4.4, pypdfium2 5.15.2. The harness is
`tests/eval/extraction/benchmark.py`; fixtures are synthetic and no model or network call
was made. Runtimes are medians after a warm-up and exclude OCR model initialisation.

## 1. URL PDFs through the file-asset pipeline

Baseline: current URL `_extract` (pypdf text only). Candidate: `read_file_bytes` plus
`parse_pdf_assets`; the figure description is a fake, so its text and latency do not
include a vision model.

| Fixture | Variant | Chars | Markdown table | Table coverage | Figures | Runtime |
| --- | --- | ---: | :---: | ---: | ---: | ---: |
| Table PDF | baseline | 86 | no | 100% | – | 0.71 ms |
| Table PDF | candidate | 177 | yes | 100% | 0 | 5.14 ms |
| Figure-only PDF | baseline | 0 | – | – | 0 | 0.23 ms |
| Figure-only PDF | candidate | 108 | – | – | 1 | 18.22 ms |

The table's cell text survives both ways; only the candidate preserves its structure. The
baseline produces no text for the figure-only PDF, so the current URL path would reject it
with `url_fetch_failed`. The candidate recovers a figure section and would create a
document. The 17 ms candidate time is plumbing only; a real vision call will dominate both
latency and cost, so URL submissions need a budget estimate or a cap before this is enabled
by default.

## 2. HTML main content and structure

One synthetic article with header/nav, cookie banner, article body, list, table and footer.

| Variant | Chars | Article coverage | Boilerplate hits | Headings | List items | Table | Title | Author | Date | Runtime |
| --- | ---: | ---: | ---: | ---: | ---: | :---: | --- | --- | --- | ---: |
| current `_extract_html` | 258 | 100% | 6/6 | 0 | 0 | yes | `Housing report` | – | – | 0.09 ms |
| Trafilatura Markdown | 178 | 100% | 0/6 | 2 | 2 | yes | `Rents rose sharply` | `Fixture Desk` | `2025-06-01` | 0.76 ms |

Trafilatura drops 80 characters of navigation, cookie and footer text while retaining all
article and table tokens, and it preserves headings and list structure. It takes the H1 as
the metadata title instead of `<title>`; the author and publication date come from meta
tags. The JavaScript-only shell yields zero characters in both variants, so this does not
replace the separate JavaScript-rendering question.

## 3. OCR for scan-only PDFs

A clean 150 dpi image-only PDF containing two sentences.

| Variant | Chars | Compact coverage | CER | Render | OCR inference |
| --- | ---: | ---: | ---: | ---: | ---: |
| current pypdf | 0 | 0% | – | – | – |
| pypdfium2 + RapidOCR | 71 | 100% | 2.82% | 8.95 ms | 237.03 ms |

The current URL path raises `url_fetch_failed` for textless PDFs. OCR recovers the content
with one spacing error (`SCANNED HOUSING REPORT` becomes `SCANNEDHOUSINGREPORT`) and all
expected tokens. Engine initialisation was 91.37 ms on this machine and is additional to the
inference time. This is a clean synthetic scan; real scans, skew, multi-column pages and
non-English text need a representative sample before sizing the fallback.

## Interpretation

- **Step 2 is the clearest structural win:** table and figure recovery is already available
  in the file path, but the URL path bypasses it. The main open issues are vision cost,
  latency and the missing URL estimate, not extraction capability.
- **Step 3 is a strong candidate for static pages:** it removes boilerplate and restores
  structure at sub-millisecond cost. The title semantics and table fidelity need checking on
  real pages before adopting Trafilatura as the default.
- **Step 4 works on a clean scan:** OCR recovers otherwise invisible text at roughly 0.27 s
  of inference per page. It should be a fallback for low-text pages, not an unconditional
  first pass, because real scans and model memory change the cost profile.

These synthetic numbers are a controlled comparison, not a corpus-wide quality estimate.
Section 4 repeats the comparison on cached real climate documents; the table and OCR
results there are noticeably more cautious than the clean synthetic fixtures.

## 4. Real climate corpus (2026-11-28)

Twenty cached documents, all climate-change sources, no network at measurement time:
10 English/German HTML pages (NASA, NOAA, Copernicus, UBA, European Commission, DWD),
5 digital PDFs (IPCC AR6 WGI SPM, IPCC AR6 SYR SPM, IPCC AR6 WGI Chapter 1, UBA Climate
Change 33/2026, BfN Skript 241), and 5 scan-only PDFs rasterized from real body-text pages
(four clean, one slightly rotated). The manifest is `tests/eval/extraction/climate.yaml`;
the source files live under `.local/extraction-corpus/` and are not committed.

### HTML main content

| Metric | Legacy | Trafilatura |
| --- | ---: | ---: |
| Documents | 10 | 10 |
| Mean article-token coverage | 96.7% | **100%** |
| Boilerplate markers found | 40 | **6** |
| Headings | 0 | **42** |
| Fallbacks to legacy | – | **1** (UBA Klimafolgen) |
| Mean runtime | 11.3 ms | 24.0 ms |

The one fallback is the intended behaviour: the candidate was not accepted and the legacy
text was kept. Every other page retained all expected article tokens while dropping most
navigation, cookie and footer markers. The sample is small and its expected tokens are
hand-picked, so the next check compared the full `<article>`/`<main>` prose. It found
dropped paragraphs and figure captions on several pages; a recovery pass now appends missing
`<p>`, `<figcaption>` and `<blockquote>` blocks from the article and excludes navigation,
footer, related/share content and `<li>` link lists. After that pass no such prose block was
missing on the ten pages, and boilerplate hits rose from 5 to 6. This supports enabling the
flag after the review; it is still not a guarantee against every possible boilerplate or
content-selection error.

**Activation (2026-11-28):** the reviewed instance sets
`HTML_MAIN_CONTENT_ENABLED=true`; the code default remains false. A live URL submission
returned the article with Markdown headings and without the site navigation. PDF table
extraction remains disabled.

### URL PDF tables

| Metric | Legacy | Table candidate |
| --- | ---: | ---: |
| Documents | 5 | 5 |
| Documents with Markdown table | 0/5 | 4/5 |
| Mean expected-table-token coverage | 80% | 80% |
| Table extraction characters | – | 0–9,001 |
| Mean runtime | 2.5 s | 2.2 s |

The candidate adds Markdown structure, but the table content is noisy: empty cells, merged
headers and table fragments. Mean expected-token coverage did not improve because pypdf
already contains the cell text as unstructured text. The runtime is dominated by PDF parsing
and varied between runs, so it is not a table-cost measurement. This is **not enough
evidence to enable `URL_PDF_TABLES_ENABLED` by default**; it needs a layout-aware table
parser or a quality filter before it helps the corpus.

**Quality filter (2026-11-29):** dropping all-empty rows and columns and rejecting
fragments below two rows or two columns changed the same five PDFs from 25 tables / 0.40
empty-cell ratio / 0.65 mean expected-token coverage to **24 tables / 0.22 empty-cell ratio
/ 0.65 coverage**. No expected token was lost. This is a worthwhile cleanup for the file
path, but it does not fix merged headers, so URL table extraction stays opt-in.

### OCR for scan-only PDFs

| Metric | Legacy | RapidOCR |
| --- | ---: | ---: |
| Documents | 5 | 5 |
| Baseline produced text | 0/5 | – |
| Mean compact token coverage | – | 83.3% |
| Mean CER (first 1,000 folded chars) | – | 43.4% |
| CER range | – | 0.4%–77.5% |
| Mean inference | – | 3.0 s/page |

OCR recovered text from every textless scan, but the quality is layout-dependent:
one clean single-column page reached 0.4% CER, while multi-column IPCC pages reached
72–78% CER because RapidOCR returned columns and headers out of reading order. The current
result supports a **fallback for low-text pages**, not unconditional OCR. A layout-aware
parser (Docling) or column reconstruction is required before enabling it by default.

#### Vision OCR follow-up (2026-11-29)

The configured vision model was measured on the same five cached scans before choosing an
implementation. The generic image prompt already recovered all expected phrases on all five
pages (compact coverage 100%), with per-document CER:

| Document | CER | Note |
| --- | ---: | --- |
| `scan-ipcc-wgi-spm` | 76.9% | pypdf's source order starts with the footnotes, so the reference sequence is misleading |
| `scan-ipcc-syr-spm` | 6.2% | two-column page |
| `scan-ipcc-wgi-ch1` | 25.2% | two-column page; visual inspection showed interleaved columns |
| `scan-uba-das` | 0.2% | single column |
| `scan-bfn-climate` | 0.2% | single column, slightly rotated |

A column-aware prompt ("left column top to bottom, then the next column, footnotes last")
was then tried on the two-column pages. Marker positions in the returned text were in
reading order: Executive Summary → Framing → Since AR5 → right column, and the SPM
footnotes came after the main text. The single-column pages were already near-perfect.
This supports the production fallback in `backend/app/services/pdf_ocr.py`: scan-only
pages only, a page cap, a visible `ocr_transcription` warning and provenance on the
version. It does not establish that every column layout is handled; the editorial review
remains the safety net, and a layout-aware parser is still the better long-term answer for
complex pages.

The real corpus is still small and internally licensed. It is a better signal than the
synthetic fixtures and a weaker signal than a production sample. Re-run after any source
changes; the manifest hashes fail closed rather than silently measuring different pages.
