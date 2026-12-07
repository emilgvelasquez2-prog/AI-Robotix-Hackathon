# PaperLens: visual scientific review

**Version 0.3** combines a visual PDF review workspace with a conservative claim-checking engine. Gemini 3.5 Flash-Lite (default) or GPT-6.2 Sol proposes quantitative claims and calculations; Python verifies the proposed PDF quote and spreadsheet cells, executes a small whitelist of arithmetic operations, and records the limits of each check. A match with numbers transcribed from a publication is labeled **Partially supported**, never a full reproduction of the underlying study.

## Install

Use Python 3.11 or newer on Windows, macOS, or Linux. Clone this repository, then run:

```bash
python -m venv .venv
python -m pip install -r requirements.txt
```

Activate `.venv` first if your system requires it. On Windows, `py -3.14 -m pip install -r requirements.txt` is also supported.

Download the five-paper ZIP through the competition and extract `AI_Robotix_Hackathon_Papers/` beside this README. Competition data are ignored by Git and are not in this repository.

For the default Gemini provider, create a key in [Google AI Studio](https://aistudio.google.com/api-keys) in a project that has access to the free tier. Set it as an environment variable **in your terminal session**; do not paste it into code, `.env.example`, GitHub, or a Kaggle Writeup:

```powershell
$secret = Read-Host "Gemini API key" -AsSecureString
$env:GEMINI_API_KEY = [System.Net.NetworkCredential]::new("", $secret).Password
Remove-Variable secret
```

For macOS/Linux, use `export GEMINI_API_KEY="your-key-here"`. Free-tier availability and limits depend on the project and region. Google's free tier may use submitted content to improve its products; check whether that is acceptable for the material you submit. The program sends bounded PDF text and data previews, not entire files.

To use OpenAI instead, set `OPENAI_API_KEY` in the same manner and add `--provider openai` to the run command. OpenAI API billing is separate from a ChatGPT subscription. For a later, more demanding check, set `ANTHROPIC_API_KEY` and use `--provider anthropic`; its default model is `claude-opus-5-5`. The key stays in your terminal session and is never entered in the PaperLens interface.

## Run

Start with one paper to check setup and cost:

```powershell
py -3.14 review_agent.py --provider gemini --input "AI_Robotix_Hackathon_Papers/01_Meigs_2008_Type_2_Diabetes" --output outputs
```

Then run the full collection:

```powershell
py -3.14 review_agent.py --provider gemini --input AI_Robotix_Hackathon_Papers --output outputs
```

On macOS/Linux, replace `py -3.14` with `python`. The default provider is Gemini with model `gemini-3.5-flash-lite`; OpenAI uses `gpt-6.2-sol`; Anthropic uses `claude-opus-5-5`. Optional flags: `--model` and `--max-claims` (default 4, maximum 10). Each paper gets `outputs/<folder>/dossier.md` and `report.json`; `outputs/collection_summary.md` and `.json` list success or failure. An API or extraction failure still produces an error dossier for that paper. The process returns a nonzero exit code if any paper fails.

## PaperLens visual workspace

Launch the local interface:

```powershell
py -3.14 paperlens_server.py
```

The Meigs starter paper also has a checked local audit plan. To regenerate its four Figure 1 consistency checks without an API key or API cost:

```powershell
py -3.14 review_agent.py --input "AI_Robotix_Hackathon_Papers\01_Meigs_2008_Type_2_Diabetes" --output outputs --plan "audits\01_Meigs_2008_Type_2_Diabetes.json"
```

The CSV in this plan transcribes published summary numbers. Matching the paper therefore shows internal consistency, not independent replication of the Framingham participant-level analysis.

Open `http://localhost:8502`. The interface lists all five papers. It opens original PDFs even when a review is still pending; papers with a report show clickable, source-linked highlights and a finding panel with the quote, formula, reported and recomputed values, inputs, and evidence limits. Page navigation, finding selection, focus mode, and the responsive mobile menu have lightweight animations. Download **PDF comentado** to get a copy of the original paper with native PDF annotations. The original file is never modified. The server binds to `127.0.0.1` by default, and the viewer checks the PDF hash against the review's inventory before displaying any findings.

Colors: red means a possible arithmetic discrepancy, blue means a partial summary check, amber means the finding cannot yet be assessed. If the PDF text renderer cannot locate an exact quote, the exported PDF leaves a page note instead of silently marking unrelated text. The UI visualizes the agent's findings; it does not create new scientific checks or assert author corrections on its own. Stop the server with Ctrl+C. The earlier Streamlit interface remains available with `py -3.14 -m streamlit run review_viewer.py`.

## What version 0.1 actually checks

1. Inventory files and SHA-256 hashes; extract `paper.pdf` text page by page.
2. Show the model a bounded PDF excerpt plus small previews of CSV/XLS/XLSX data. Ask for exact PDF quotes and cell addresses.
3. Reject a proposed citation if the quote does not occur on the proposed PDF page. Reject a reported number if it is absent from that quote.
4. Read cells directly and run `sum`, `difference`, `ratio`, `percent`, `percent_of_sum`, `mean`, or `product`. Reject missing cells, nonnumeric values, path escapes, invalid tolerances, and division by zero.
5. Report the computed value, reported value, tolerance, source locations, and a conservative verdict.

The model cannot execute arbitrary code. Source files remain local; text excerpts and data previews are sent to the selected API for claim planning. No web retrieval is performed by this version.

## Limits and documented failure

This is a **first version**, not the finished hackathon submission. It does not run author R code or full statistical pipelines, inspect figures visually, fetch cited public files, verify qualitative methods, or write a substantive cross-paper synthesis. PDF text extraction can mangle characters or tables. If the model quotes a visually correct sentence with different extracted characters, the validator rejects it and marks the claim **Cannot be assessed**. That is a documented false negative: it sacrifices coverage to avoid accepting an invented citation. Likewise, a calculation using only values transcribed from the paper checks internal arithmetic, not the original participant-level analysis.

**Observed failure in the first live run (Meigs):** the model proposed totals of 2,434 participants and 255 cases from the three Figure 1B groups, but cited a sentence containing only the component counts. Both claims were marked Cannot be assessed. A checked local plan now verifies four explicitly reported Figure 1 numbers without an API call. The model prompt also requires the reported number in the exact source quote; a new live model run is still needed to evaluate that prompt change.

Some papers may therefore receive few or no checked claims. The output is meant for human inspection, not an automatic publication decision. See [APPROACH.md](APPROACH.md) for the next implementation steps.

## Test without API usage

```bash
python -m unittest discover -s tests -v
```

The tests use mocked model clients and temporary PDFs. They check arithmetic, source validation, path safety, the PaperLens API, annotated PDF export, and opening papers without reports. They do not establish that a live model returns correct plans; test one paper before running the collection.

## Model and cost disclosure

Default model: Google `gemini-3.5-flash-lite`, accessed through the Google Gen AI Python SDK. Google's free tier depends on rate limits and regional availability. Optional models: OpenAI `gpt-6.2-sol` and Anthropic `claude-opus-5-5`, each using its official Python SDK. [Anthropic's model table](https://platform.claude.com/docs/en/models/overview) currently lists Opus 5.5 at US$4 per million input tokens and US$20 per million output tokens. For illustration, 50,000 input tokens and 3,000 output tokens would cost about US$0.26 before any other applicable charges. Actual usage depends on the paper, model response, and retries. Use the free or low-cost model while building; reserve Opus for targeted final checks. An Opus integration test uses a mock client, so no live Opus call or charge has been made here. Record `python -m pip freeze` and provider usage with a judged run.
