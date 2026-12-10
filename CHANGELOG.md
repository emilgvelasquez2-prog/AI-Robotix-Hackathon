# Changelog

## 1.1

- **Spec-aligned review dossier** — `dossier.md` now contains every section the hackathon brief asks for:
  - `## Summary` (≤150 words synthesised from the paper's claims).
  - `## Main claims and evidence checks` — numbered claims, each with a `Verified` / `Contradicted` / `Cannot be assessed` verdict and its exact source citation.
  - `## Data and code check` — what was verified, what failed beyond tolerance, and what could not be run.
  - `## Reporting gaps` — documented problems kept separate from missing information.
  - `## Questions for the authors`.
  - `## Recommendation` — a tool-suggested editorial action (Accept / Minor revision / Major revision) with a confidence level, explicitly labelled as not a peer-review decision.
- **Collection summary** — `collection_summary.{json,md}` now synthesises across papers: conflicting findings, studies that share the same data (by content hash), and the further evidence needed.

## 1.0 (final)

- **Final verdict** surfaced in three places so the result is unambiguous:
  - `## Final verdict` section in `dossier.md`.
  - `verdict_summary` object in `report.json`.
  - Verdict banner in the web UI (discrepancies / consistent / partial / not assessable).
- Evidence-first review: per-claim source hash, exact-page quote verification, reported-number check, executed operation and evidence limits.
- Restrictive calculation engine over CSV/Excel (`sum`, `difference`, `ratio`, `percent`, `mean`, `median`, `stdev`, `min`, `max`, `proportion`, `correlation`, `group_count`, `group_mean`, …); uploaded code is inventoried but never executed.
- Mocked-API test suite (22 tests) covering arithmetic, source validation, path safety, the PaperLens API, annotated PDF export and opening papers without reports.
- Annotated PDF export ("PDF comentado") without modifying the original.

## Earlier components (present in the repo)

- PaperLens visual workspace: PDF/materials upload, provider + key selection, **Analizar**, progress stages.
- Local Starlette API (`paperlens_server.py`) and Streamlit viewer (`review_viewer.py`).
- ZIP/PDF upload, local file inventory, git-ignored `uploads/` and `outputs/`.