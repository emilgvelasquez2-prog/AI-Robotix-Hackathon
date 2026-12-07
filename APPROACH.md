# Proposed approach

## Objective and output

For any paper folder with `paper.pdf` and optional data, code, and supplements, produce a dossier with numbered claims, reported values, the exact source of each value, the attempted reproduction, computed values, discrepancies, and a verdict. Retain the competition's four verdict labels: Supported, Partially supported, Not supported, and Cannot be assessed. Record an independent `reproduction_status` so a transcription check cannot be mistaken for a full rerun.

## Pipeline

1. **Inventory and provenance.** Record every supplied file, SHA-256 hash, type, and available method/data/code. Also resolve public datasets, records, or author code explicitly cited by the paper when needed to redo an analysis. Save the paper citation, retrieval URL, date, license, and hash for each acquired file. Do not perform unrestricted web retrieval during judging.
2. **Location-aware extraction.** Read PDF text with page numbers and table/figure references; parse CSV, Excel, R data, and supplied code. Preserve cell coordinates and code line numbers. Treat supplementary material and corrections as separate sources. Flag scanned pages for OCR rather than silently dropping them.
3. **Claim planning.** Use an LLM to propose the main quantitative and methodological claims as structured JSON, with a paper location and a proposed computation. Validate every proposed quote, number, and citation against extracted source spans. Reject claims with unresolvable locations. Prefer high-impact claims with computable outcomes.
4. **Deterministic execution.** Route each claim to an analysis adapter: counts/proportions, contingency tables, confidence intervals, diagnostic performance, regression/model metrics, survival analysis, gene alteration summaries, or supplied code. Run calculations in an isolated process with captured package versions, random seeds, parameters, logs, and input hashes. Adapters must declare which required inputs are absent.
5. **Comparison.** Compare the computed metric, denominator, subgroup, rounding, and uncertainty interval with the reported result. A tolerance is justified per metric. Distinguish arithmetic mismatches, different populations or definitions, and missing underlying data. A published summary table can verify arithmetic or internal consistency; it cannot establish that the original participant-level analysis is reproducible.
6. **Dossier and audit.** Generate the required sections and source citations. A final validator checks that every cited file exists and each page, table, cell, or line resolves. Include reproducible commands and artifacts for each calculation. Produce a dossier even when none of a paper's key claims can be rerun.

## Starter collection probes

| Paper | First reproducible check | Likely limit |
| --- | --- | --- |
| Meigs 2008 | Recalculate incidence proportions from Figure 1B counts and compare the Table 3 model metrics as reported | Individual Framingham data are controlled; model fitting cannot be rerun from the two CSV summaries |
| Cohen 2018 | Recompute selected detection rates and confusion counts from the author workbook, checking definitions of cases and controls | Full results may need the cited author scripts and additional inputs |
| Strittmatter 1993 | Recalculate allele frequencies and contingency tests from Table 1 counts | The one-patient-per-family comparison is a distinct population; raw genotypes are absent |
| Parsons 2008 | Recompute altered-gene frequencies from the processed R objects and compare Table 2 | Full mutation-calling pipeline and original reads are not supplied |
| Mathys 2019 | Audit supplementary table values and reported cell/donor summaries | Raw single-cell expression and donor metadata have separate access conditions |

These are candidate checks, not completed findings. The agent must inspect the actual files and methods before assigning verdicts.

## Implementation order

1. Build the generic inventory, PDF/CSV/Excel extraction, citation validator, and dossier schema.
2. Implement deterministic adapters and run the five starter probes, recording one documented failure and its cause.
3. Add optional model-assisted claim planning with versioned prompts and environment-variable credentials. Ensure the system still reports missing evidence when inference fails.
4. Test on unfamiliar paper folders to avoid hard-coding the five examples; benchmark runtime and API cost per paper.
5. Record model/provider versions, dependencies, setup, sample outputs, failure case, and demo video for the Kaggle Writeup.

## Evidence boundary

The working interpretation includes the supplied paper folder plus public datasets, records, and author code explicitly cited by that paper when needed for reproduction. The agent must prove the citation-to-source link before using an external file. If access is restricted or a cited file cannot be obtained, it records the missing input and marks the affected analysis as unassessable. It must not retrieve peer reviews, replication studies, commentaries, corrections, or published re-analyses as evidence. A correction already bundled with the starter collection is inventoried separately and never silently merged with the original paper. Because one supplied rule text says judging evidence is limited to the collection, this interpretation should be checked against the current official rules or a sponsor clarification before submission.
