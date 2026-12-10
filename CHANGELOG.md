# Changelog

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