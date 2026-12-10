# PaperLens — visual scientific review

**Version 1.0 (final).** PaperLens takes a scientific PDF plus any supporting materials — tables, data, code, corrections — and runs a bounded, evidence-first review from the browser or the command line. Every finding is shown beside the original PDF page, each quote is verified against the exact page, and only calculations that can actually be reproduced from the supplied files are executed. A numerical match verifies that specific calculation; it is **not** a claim that the whole study was reproduced.

It works with **any paper**, not only the competition samples, and you can **attach extra sources** (supplements, data, code) alongside the PDF.

---

## What it checks

1. Inventories files and SHA-256 hashes; extracts `paper.pdf` text page by page.
2. Sends the model bounded PDF text, supplement excerpts, the file inventory, table schemas and small CSV/XLS/XLSX previews, and asks for exact PDF quotes plus a defensible calculation plan.
3. Rejects a proposed citation if the quote is not on the proposed PDF page, or if the reported number is absent from that quote.
4. Reads cells directly and runs `sum`, `difference`, `ratio`, `percent`, `percent_of_sum`, `mean`, `product`; or `count`, `sum`, `mean`, `median`, `stdev`, `min`, `max`, `proportion`, `correlation`, `group_count`, `group_mean` across table rows with up to four filters. Rejects missing columns, non-numeric values, path escapes, invalid tolerances and unsupported operations. Uploaded code is inventoried but **never executed**.
5. Reports computed value, published value, tolerance, source location + SHA-256, row counts and a conservative verdict. The JSON includes `check_verdict` (`verified` / `contradicted` / `unassessable`) and `reproduction_status`.

The overall result is summarized in three places so it is impossible to miss:

- **Dossier** — a `## Final verdict` section (`Status: …`).
- **`report.json`** — a `verdict_summary` object.
- **Web UI** — a verdict banner: *discrepancies found* / *verified figures consistent* / *some consistent* / *not assessable*.

> Honesty note: verifying a few numbers checks the internal arithmetic of the published summary. It does not replicate the original participant-level analysis. The dossier now includes a `## Recommendation` section that states a **tool-suggested editorial action** (Accept / Minor revision / Major revision) with a confidence level, derived only from the checks above and clearly labelled as not a peer-review decision.

## Install

Use Python 3.11 or newer on Windows, macOS, or Linux.

```bash
python -m venv .venv
python -m pip install -r requirements.txt
```

Activate `.venv` first if your system requires it. On Windows, `py -3.14 -m pip install -r requirements.txt` also works.

Download the five-paper ZIP through the competition and extract `AI_Robotix_Hackathon_Papers/` beside this README. Competition data are git-ignored and are **not** part of this repository.

## Set an API key (terminal session only)

The default provider is **Gemini**. Create a key in [Google AI Studio](https://aistudio.google.com/api-keys) and set it as an environment variable **in the same terminal that runs PaperLens**. Never paste it into code, `.env.example`, GitHub, or a Kaggle Writeup.

**PowerShell**

```powershell
$secret = Read-Host "Gemini API key" -AsSecureString
$env:GEMINI_API_KEY = [System.Net.NetworkCredential]::new("", $secret).Password
Remove-Variable secret
```

**macOS / Linux**

```bash
export GEMINI_API_KEY="your-key-here"
```

Other providers: set `OPENAI_API_KEY` and add `--provider openai`, or set `ANTHROPIC_API_KEY` and use `--provider anthropic`. The browser UI also accepts a key for a single review and clears the field after submission; it is never saved to disk.

Free-tier availability and limits depend on the project and region. Google's free tier may use submitted content to improve its products — check whether that is acceptable for the material you submit. PaperLens sends bounded paper/supplement text, table schemas and data previews to the selected model; the full uploaded files stay local.

## Run

Start with one paper to check setup and cost:

```bash
python review_agent.py --provider gemini --input "AI_Robotix_Hackathon_Papers/01_Meigs_2008_Type_2_Diabetes" --output outputs
```

Then the full collection:

```bash
python review_agent.py --provider gemini --input AI_Robotix_Hackathon_Papers --output outputs
```

On macOS/Linux replace `py -3.14` with `python`. Flags:

| Flag | Meaning | Default |
|---|---|---|
| `--input` | Paper folder, or a parent collection folder | required |
| `--output` | Output directory | `outputs` |
| `--provider` | `gemini`, `openai`, `anthropic` | `gemini` |
| `--model` | Override the provider's default model | provider default |
| `--max-claims` | Quantitative claims per paper (1–30) | `12` |
| `--plan` | Run a source-checked local audit plan, **no API call** | — |

Each paper produces `outputs/<folder>/dossier.md` and `report.json`; `outputs/collection_summary.md` and `.json` list success or failure. An API or extraction failure still produces an error dossier for that paper, and the process returns a nonzero exit code if any paper fails.

Default models: Gemini `gemini-3.5-flash-lite`, OpenAI `gpt-6.2-sol`, Anthropic `claude-opus-5-5`.

### Run without an API key (offline smoke test)

The Meigs starter paper ships with a checked local audit plan. This verifies four Figure 1 consistency checks with **no API key and no cost**:

```bash
python review_agent.py --input "AI_Robotix_Hackathon_Papers/01_Meigs_2008_Type_2_Diabetes" --output outputs --plan "audits/01_Meigs_2008_Type_2_Diabetes.json"
```

The CSV in that plan transcribes published summary numbers, so a match shows internal consistency, not independent replication of the Framingham participant-level analysis.

## PaperLens visual workspace

Launch the local interface:

```bash
python paperlens_server.py
```

Open `http://localhost:8502` (binds to `127.0.0.1`; change the port with `--port`). Upload **one main PDF** and optional CSV/Excel/text/code files in the same picker, or **one ZIP** containing `paper.pdf` and all its materials. Selection uploads and opens the document automatically. Choose Gemini, OpenAI or Anthropic, enter an API key if needed, and press **Analizar**.

The progress bar names the real stage — reading, planning with AI, checking each claim, saving — and never invents a percentage while waiting for an API response. Reviewed papers show clickable source highlights, the quote, reported vs recomputed values, the inputs/execution trace, and evidence limits. **Download PDF comentado** exports an annotated copy of the original; the original file is never modified.

The interface lists only documents uploaded through this version of PaperLens; the five starter papers remain available through the command-line reviewer. Uploaded files live in the git-ignored `uploads/` folder and results in the git-ignored `outputs/` folder. Stop the server with Ctrl+C.

Colors: **red** = possible numeric discrepancy, **green** = checked calculation, **amber** = not assessable yet. If the PDF text renderer cannot locate an exact quote, the exported PDF leaves a page note instead of marking unrelated text. The UI visualizes the agent's findings; it does not assert author corrections on its own.

The earlier Streamlit interface remains available with `python -m streamlit run review_viewer.py`.

## What this version checks

1. Inventory files and SHA-256 hashes; extract `paper.pdf` text page by page.
2. Bound the model's view to PDF text, supplement excerpts, file inventory, table schemas and small data previews; ask for exact quotes and a defensible calculation plan.
3. Verify the exact quote and its page, and that the reported number appears in that quote.
4. Execute allowed operations over real cells/rows; record file, SHA-256, sheet/columns, filters, rows used, computed value, difference and tolerance.
5. Report a conservative verdict, separating `check_verdict` (that calculation) from `reproduction_status` (its scope).

The model cannot execute arbitrary code. Source files remain local; only bounded excerpts and data previews are sent to the selected API. No web retrieval is performed.

## Limits and documented failure

This is a **working first version**, not a universal reproduction engine. It does not run author R code or full statistical pipelines, inspect figures visually, fetch cited public files, verify qualitative methods, or write a cross-paper synthesis. It proposes at most `--max-claims` (default 12) claims per run rather than exhaustively checking every statement. PDF text extraction can mangle characters or tables; if the model quotes a visually correct sentence with different extracted characters, the validator rejects it and marks the claim **Cannot be assessed** — a documented false negative that sacrifices coverage to avoid accepting an invented citation. A calculation using only values transcribed from the paper checks internal arithmetic, not the original participant-level analysis.

Some papers may therefore receive few or no checked claims. The output is meant for human inspection, not an automatic publication decision. See [APPROACH.md](APPROACH.md) for next implementation steps.

## Tests

```bash
python -m unittest discover -s tests -v
node --check paperlens/app.js
```

The tests use mocked model clients and temporary PDFs. They check arithmetic, source validation, path safety, the PaperLens API, annotated PDF export, and opening papers without reports. They do not establish that a live model returns correct plans; test one paper before running the collection.

## Model and cost disclosure

Default model: Google `gemini-3.5-flash-lite` via the Google Gen AI Python SDK. Optional: OpenAI `gpt-6.2-sol` and Anthropic `claude-opus-5-5`, each via its official SDK. Google's free tier depends on rate limits and regional availability. Anthropic's pricing is listed at [their model table](https://platform.claude.com/docs/en/models/overview); for illustration, 50,000 input tokens and 3,000 output tokens would cost about US$0.26 before other charges. Use the free or low-cost model while building; reserve Opus for targeted final checks. The Opus integration test uses a mock client, so no live Opus call or charge has been made here. Record `python -m pip freeze` and provider usage with a judged run.

## Repository hygiene

`uploads/`, `outputs/` and `AI_Robotix_Hackathon_Papers/` are git-ignored. The repository syncs code and documentation only — no papers, results, or keys. Never commit credentials; a key entered in the web UI is used only for that execution.