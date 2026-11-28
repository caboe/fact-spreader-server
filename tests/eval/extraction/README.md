# Extraction benchmarks

Synthetic and cached real-document measurements for the three extraction improvements
discussed in the URL-document review:

1. routing URL PDFs through the file-upload asset pipeline (tables and figures),
2. extracting the main HTML article instead of flattening the whole DOM,
3. OCR fallback for scan-only PDFs.

The synthetic fixtures are generated locally. The real climate corpus is cached under
`.local/extraction-corpus/` and is never committed; only `climate.yaml` with URLs, hashes and
expected key phrases is in the repository. No network request or model call happens during a
measurement. This is a development tool, not part of `make verify` and not a production
benchmark.

## Run

The optional candidate dependencies are deliberately not in the application lockfile:

```bash
mkdir -p .local/bench-deps
python3 -m pip install --target .local/bench-deps \
  reportlab trafilatura rapidocr_onnxruntime pypdfium2 pillow numpy fonttools
PYTHONPATH="$PWD/.local/bench-deps:$PWD/backend" \
  backend/.venv/bin/python tests/eval/extraction/benchmark.py
```

The JSON result is written to `.local/extraction-benchmark.json`. `reportlab` is required
for the PDF fixtures; `trafilatura` and `rapidocr_onnxruntime` are optional and reported as
skipped when absent. The script warms the extractors once and reports median runtimes;
OCR inference time excludes engine and model initialisation.

### Real climate corpus

`climate.yaml` lists 10 HTML pages, 5 digital PDFs and 5 scan PDFs derived from real
body-text pages. Fetch the URLs into `.local/extraction-corpus/` (the manifest's `cache`
paths), verify the SHA-256 values, then run:

```bash
PYTHONPATH="$PWD/.local/bench-deps:$PWD/backend" \
  backend/.venv/bin/python tests/eval/extraction/real_benchmark.py
```

The real run writes `.local/climate-extraction-benchmark.json`. It reads only the cache; a
hash mismatch stops the run instead of silently measuring a changed page. The scan PDFs are
rasterized real pages, not a sample of bad physical scans; the multi-column OCR finding
therefore indicates a layout problem, not necessarily scanner noise.

## Fixtures and metrics

- **Table PDF:** one page with a grid table and a sentence. Baseline is the current URL
  `_extract` (pypdf text only). Candidate is `read_file_bytes` plus `parse_pdf_assets` with a
  fake vision function. Metrics: characters, whether a Markdown table exists, table-token
  coverage, runtime.
- **Figure-only PDF:** one page containing a generated bar chart. Baseline is the current
  URL extractor; candidate is the same asset pipeline. Metrics: characters, success, figure
  count. The fake vision description measures plumbing only, not model quality or cost.
- **HTML article:** header/nav, cookie banner, article with heading, list and table, footer.
  Baseline is `_extract_html`; candidate is Trafilatura with Markdown output and tables.
  Metrics: article coverage, boilerplate hits (lower is better), heading/list counts, table
  retention, title/author/date and runtime. A JavaScript-only shell is included to show
  that neither static extractor renders it.
- **Scanned PDF:** an image-only page with two sentences. Baseline is pypdf; candidate is
  pypdfium2 rendering plus RapidOCR. Metrics: characters, compact token coverage, character
  error rate, render/inference time. This is a clean synthetic scan, not a hard real-world
  scan.

## Limits

One fixture per case cannot represent the web. The numbers compare approaches under
controlled conditions; they do not predict the corpus-wide gain. Before adopting a
candidate, run the same harness on a licensed, representative sample of real pages and
PDFs, including poor scans, multi-column layouts, cookie walls and non-English text.
