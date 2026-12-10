"""Conservative, source-checked first pass at scientific review dossiers."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import re
import sys
from pathlib import Path
from typing import Any, Callable

from openpyxl import load_workbook
from pypdf import PdfReader


MAX_PDF_CHARS = 140_000
MAX_DATA_CHARS = 28_000
MAX_PREVIEW_ROWS = 14
MAX_PREVIEW_SHEETS = 12
ALLOWED_OPERATIONS = {"sum", "difference", "ratio", "percent", "percent_of_sum", "mean", "product"}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def safe_file(folder: Path, relative: str) -> Path:
    if not relative or Path(relative).is_absolute():
        raise ValueError("File path must be relative to the paper folder")
    target = (folder / relative).resolve()
    if not target.is_relative_to(folder.resolve()) or not target.is_file():
        raise ValueError(f"File is absent or outside paper folder: {relative}")
    return target


def inventory(folder: Path) -> list[dict[str, Any]]:
    return [
        {"path": p.relative_to(folder).as_posix(), "bytes": p.stat().st_size, "sha256": sha256(p)}
        for p in sorted(folder.rglob("*"))
        if p.is_file()
    ]


def read_pdf(folder: Path, pdf: Path) -> dict[int, str]:
    pages: dict[int, str] = {}
    for number, page in enumerate(PdfReader(pdf).pages, 1):
        try:
            pages[number] = page.extract_text() or ""
        except Exception as exc:
            pages[number] = f"[text extraction failed: {type(exc).__name__}]"
    return pages


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).casefold().strip()


def pdf_quote_exists(pages: dict[int, str], page: Any, quote: Any) -> bool:
    try:
        number = int(page)
    except (TypeError, ValueError):
        return False
    return isinstance(quote, str) and len(norm(quote)) >= 12 and norm(quote) in norm(pages.get(number, ""))


def reported_number_in_quote(value: float, quote: str) -> bool:
    """Require the purported reported number to occur in the verified excerpt."""
    for token in re.findall(r"(?<!\w)[+-]?(?:\d[\d,]*\.?\d*|\.\d+)(?!\w)", quote):
        try:
            if math.isclose(float(token.replace(",", "")), value, rel_tol=1e-9, abs_tol=1e-12):
                return True
        except ValueError:
            continue
    return False


def rounding_limit(value: float, quote: str) -> float:
    """Maximum defensible absolute tolerance from the printed decimal precision."""
    limits = []
    for token in re.findall(r"(?<!\w)[+-]?(?:\d[\d,]*\.?\d*|\.\d+)(?!\w)", quote):
        try:
            if math.isclose(float(token.replace(",", "")), value, rel_tol=1e-9, abs_tol=1e-12):
                decimals = len(token.split(".", 1)[1]) if "." in token else 0
                limits.append(0.5 * 10 ** -decimals)
        except ValueError:
            continue
    if not limits:
        raise ValueError("Reported value is absent from verified PDF quote")
    return min(limits) + 1e-9


def spreadsheet_preview(path: Path) -> str:
    parts: list[str] = []
    if path.suffix.lower() == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as stream:
            for number, row in enumerate(csv.reader(stream), 1):
                if number > MAX_PREVIEW_ROWS:
                    break
                parts.append(f"row {number}: {json.dumps(row, ensure_ascii=False)}")
    elif path.suffix.lower() == ".xlsx":
        book = load_workbook(path, read_only=True, data_only=True)
        try:
            for sheet in book.worksheets[:MAX_PREVIEW_SHEETS]:
                parts.append(f"sheet {sheet.title!r}, rows={sheet.max_row}, columns={sheet.max_column}")
                for row in sheet.iter_rows(min_row=1, max_row=min(sheet.max_row, MAX_PREVIEW_ROWS)):
                    cells = [f"{cell.coordinate}={str(cell.value)[:90]}" for cell in row if cell.value is not None]
                    if cells:
                        parts.append("  " + "; ".join(cells[:18]))
        finally:
            book.close()
    elif path.suffix.lower() == ".xls":
        try:
            import xlrd

            book = xlrd.open_workbook(path, on_demand=True)
            for sheet in book.sheets()[:MAX_PREVIEW_SHEETS]:
                parts.append(f"sheet {sheet.name!r}, rows={sheet.nrows}, columns={sheet.ncols}")
                for index in range(min(sheet.nrows, MAX_PREVIEW_ROWS)):
                    values = [f"{xlrd.formula.colname(col)}{index + 1}={str(sheet.cell_value(index, col))[:90]}" for col in range(min(sheet.ncols, 18)) if sheet.cell_value(index, col) != ""]
                    if values:
                        parts.append("  " + "; ".join(values))
        except ImportError:
            parts.append("[xlrd unavailable; legacy XLS not previewed]")
    return "\n".join(parts)


def read_numeric_cell(folder: Path, spec: dict[str, Any]) -> tuple[float, str]:
    relative = str(spec.get("path", ""))
    path = safe_file(folder, relative)
    suffix = path.suffix.lower()
    if suffix == ".csv":
        row = int(spec.get("row", 0))
        column = int(spec.get("column", 0))
        if row < 1 or column < 1:
            raise ValueError("CSV row and column must be 1-based positive integers")
        with path.open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.reader(stream))
        if row > len(rows) or column > len(rows[row - 1]):
            raise ValueError(f"CSV cell out of range: {relative} row {row} column {column}")
        value = rows[row - 1][column - 1]
        location = f"{relative}, row {row}, column {column}"
    elif suffix in {".xlsx", ".xls"}:
        sheet_name = str(spec.get("sheet", ""))
        address = str(spec.get("cell", "")).upper()
        if not re.fullmatch(r"[A-Z]{1,3}[1-9][0-9]*", address):
            raise ValueError("Spreadsheet input needs a valid cell such as B2")
        if suffix == ".xlsx":
            book = load_workbook(path, read_only=True, data_only=True)
            try:
                if sheet_name not in book.sheetnames:
                    raise ValueError(f"Sheet missing: {sheet_name}")
                value = book[sheet_name][address].value
            finally:
                book.close()
        else:
            import xlrd

            book = xlrd.open_workbook(path, on_demand=True)
            if sheet_name not in book.sheet_names():
                raise ValueError(f"Sheet missing: {sheet_name}")
            match = re.fullmatch(r"([A-Z]+)([1-9][0-9]*)", address)
            assert match
            col = 0
            for letter in match.group(1):
                col = col * 26 + ord(letter) - ord("A") + 1
            sheet = book.sheet_by_name(sheet_name)
            value = sheet.cell_value(int(match.group(2)) - 1, col - 1)
        location = f"{relative}, sheet {sheet_name!r}, cell {address}"
    else:
        raise ValueError(f"Unsupported numeric source: {relative}")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Cell is not numeric: {location} = {value!r}") from exc
    if not math.isfinite(number):
        raise ValueError(f"Cell is not finite: {location}")
    return number, location


def calculate(operation: str, numbers: list[float]) -> float:
    if operation not in ALLOWED_OPERATIONS or not numbers:
        raise ValueError(f"Unsupported operation or empty inputs: {operation}")
    if operation == "sum":
        return sum(numbers)
    if operation == "difference" and len(numbers) == 2:
        return numbers[0] - numbers[1]
    if operation in {"ratio", "percent"} and len(numbers) == 2:
        if numbers[1] == 0:
            raise ValueError("Division by zero")
        return numbers[0] / numbers[1] * (100 if operation == "percent" else 1)
    if operation == "percent_of_sum" and len(numbers) >= 3:
        denominator = sum(numbers[1:])
        if denominator == 0:
            raise ValueError("Division by zero")
        return numbers[0] / denominator * 100
    if operation == "mean":
        return sum(numbers) / len(numbers)
    if operation == "product":
        return math.prod(numbers)
    raise ValueError(f"Wrong input count for {operation}")


def prompt_context(folder: Path, pages: dict[int, str]) -> tuple[str, str]:
    paper = []
    remaining = MAX_PDF_CHARS
    for number, content in pages.items():
        if remaining <= 0:
            break
        excerpt = content[:remaining]
        paper.append(f"--- PDF page {number} ---\n{excerpt}")
        remaining -= len(excerpt)
    data = []
    data.append("--- FILE INVENTORY ---\n" + json.dumps([p.relative_to(folder).as_posix() for p in sorted(folder.rglob("*")) if p.is_file()][:500], ensure_ascii=False))
    remaining = MAX_DATA_CHARS
    for path in sorted(folder.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in {".csv", ".xlsx", ".xls"}:
            continue
        try:
            preview = spreadsheet_preview(path)
        except Exception as exc:
            preview = f"[preview failed: {type(exc).__name__}: {exc}]"
        excerpt = f"--- {path.relative_to(folder).as_posix()} ---\n{preview[:remaining]}"
        data.append(excerpt)
        remaining -= len(preview)
        if remaining <= 0:
            break
    supplement_budget = 25_000
    for path in sorted(folder.rglob("*")):
        if supplement_budget <= 0 or not path.is_file() or path.name == "paper.pdf":
            continue
        relative = path.relative_to(folder).as_posix()
        if path.suffix.lower() == ".pdf":
            try:
                text = "\n".join(f"page {index}: {page.extract_text() or ''}" for index, page in enumerate(PdfReader(path).pages[:30], 1))
            except Exception as exc:
                text = f"[supplement extraction failed: {type(exc).__name__}]"
        elif path.suffix.lower() in {".txt", ".md", ".r"} and path.stat().st_size < 2_000_000:
            text = path.read_text(encoding="utf-8", errors="replace")
        else:
            continue
        excerpt = text[:min(8_000, supplement_budget)]
        data.append(f"--- SUPPLEMENT {relative} ---\n{excerpt}")
        supplement_budget -= len(excerpt)
    from reproduction_engine import table_schema

    schemas = []
    for path in sorted(folder.rglob("*")):
        if path.is_file() and path.suffix.lower() in {".csv", ".xlsx", ".xls"}:
            try:
                schema = table_schema(path)
                schema["path"] = path.relative_to(folder).as_posix()
                schemas.append(schema)
            except Exception as exc:
                schemas.append({"path": path.relative_to(folder).as_posix(), "error": str(exc)[:200]})
    data.append("--- TABLE SCHEMAS ---\n" + json.dumps(schemas, ensure_ascii=False)[:30_000])
    return "\n".join(paper), "\n".join(data)


def build_prompt(folder: Path, pages: dict[int, str], max_claims: int) -> str:
    pdf_text, data_text = prompt_context(folder, pages)
    return f"""You are planning a reproducibility audit, not summarizing a paper. Use ONLY the material below. Cover up to {max_claims} important quantitative claims from methods, results, tables and figures. Return one JSON object with key 'claims' (array). Each claim has: 'claim' (short text), 'page' (1-based PDF page), 'quote' (an EXACT contiguous excerpt of at least 12 characters from that PDF page), 'reported_value' (number or null), 'operation' (one of sum, difference, ratio, percent, percent_of_sum, mean, product, or null), 'inputs' (array of numeric source cells), 'analysis' (a tabular analysis object or null), and 'tolerance' (nonnegative absolute numeric tolerance). The reported_value MUST occur as a numeral in the exact quote on the specified PDF page. Do not propose a total or percentage calculated from the paper's component numbers as though the authors explicitly reported it. For CSV input use {{'path':'data/file.csv','row':2,'column':3}} where row and column are 1-based and include the header row. For Excel input use {{'path':'data/file.xlsx','sheet':'Sheet1','cell':'B2'}}. For percent_of_sum, the first input is the numerator and all remaining inputs are summed for the denominator. Prefer analysis over individual cells when the table has independent observational rows. Analysis schema: {{'path':'data/file.csv','sheet':null,'operation':'count|sum|mean|median|stdev|min|max|proportion|correlation|group_count|group_mean','column':'exact column name or null','other_column':'exact column name or null','filters':[{{'column':'exact name','operator':'eq|ne|gt|ge|lt|le','value':'literal value'}}], 'group_value':'literal value or null', 'numerator_value':'literal value or null', 'scale':'percent or null'}}. A group_count counts rows with other_column equal to group_value; group_mean takes the mean of column within that group. Proportion counts numerator_value occurrences in column divided by selected rows; scale percent multiplies by 100. Use only column names and files present in TABLE SCHEMAS. Do not equate a descriptive calculation with reproducing a regression, model or full study. Use analysis ONLY when its specified operation truly matches the published metric; otherwise null. If no defensible calculation exists, set operation and analysis null and inputs []. Include important unassessable claims rather than inventing evidence. Never supply a number or location not visible below. Return JSON only.

PAPER FOLDER: {folder.name}
PAPER:\n{pdf_text}
DATA PREVIEWS:\n{data_text}
"""


def propose_claims(folder: Path, pages: dict[int, str], model: str, max_claims: int, provider: str = "openai", api_key: str | None = None) -> list[dict[str, Any]]:
    prompt = build_prompt(folder, pages, max_claims)
    if provider == "openai":
        from openai import OpenAI

        client = OpenAI(api_key=api_key) if api_key else OpenAI()
        response = client.responses.create(
            model=model,
            input=prompt,
            text={"format": {"type": "json_object"}},
        )
        raw = response.output_text.strip()
    elif provider == "gemini":
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=api_key or os.environ["GEMINI_API_KEY"])
        response = client.models.generate_content(
            model=model,
            contents=prompt,
            config=types.GenerateContentConfig(response_mime_type="application/json"),
        )
        raw = (response.text or "").strip()
    elif provider == "anthropic":
        from anthropic import Anthropic

        client = Anthropic(api_key=api_key or os.environ["ANTHROPIC_API_KEY"])
        response = client.messages.create(
            model=model,
            max_tokens=6000,
            messages=[{"role": "user", "content": prompt}],
        )
        raw = "\n".join(block.text for block in response.content if getattr(block, "type", None) == "text").strip()
    else:
        raise ValueError(f"Unknown provider: {provider}")
    if not raw:
        raise ValueError("Model returned no text")
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.IGNORECASE)
    parsed = json.loads(raw)
    claims = parsed.get("claims", [])
    if not isinstance(claims, list):
        raise ValueError("Model response has no claims array")
    return [item for item in claims[:max_claims] if isinstance(item, dict)]


def evaluate(folder: Path, pages: dict[int, str], proposal: dict[str, Any], number: int) -> dict[str, Any]:
    result: dict[str, Any] = {
        "id": number,
        "claim": str(proposal.get("claim", ""))[:500],
        "paper_location": f"paper.pdf, PDF page {proposal.get('page')}",
        "quote": proposal.get("quote", ""),
        "citation_verified": False,
        "verdict": "Cannot be assessed",
        "check_verdict": "unassessable",
        "reproduction_status": "not_run",
        "reason": "",
    }
    if not pdf_quote_exists(pages, proposal.get("page"), proposal.get("quote")):
        result["reason"] = "Proposed PDF quote or page could not be verified; no finding accepted."
        return result
    result["citation_verified"] = True
    if isinstance(proposal.get("analysis"), dict):
        try:
            from reproduction_engine import execute_table_analysis

            trace = execute_table_analysis(folder, proposal["analysis"])
            computed = trace["value"]
            reported = float(proposal["reported_value"])
            tolerance = float(proposal.get("tolerance", 0))
            if not all(map(math.isfinite, [computed, reported, tolerance])) or tolerance < 0:
                raise ValueError("Nonfinite result or invalid tolerance")
            if not reported_number_in_quote(reported, str(proposal["quote"])):
                raise ValueError("Reported value is absent from verified PDF quote")
            if tolerance > rounding_limit(reported, str(proposal["quote"])):
                raise ValueError("Tolerance exceeds the rounding precision visible in the PDF")
            delta = abs(computed - reported)
            result.update({"analysis": trace, "operation": trace["operation"], "reported_value": reported,
                           "computed_value": computed, "absolute_difference": delta, "tolerance": tolerance,
                           "reproduction_status": "tabular_recalculation",
                           "check_verdict": "verified" if delta <= tolerance else "contradicted",
                           "verdict": "Partially supported" if delta <= tolerance else "Not supported",
                           "reason": "The stated operation was rerun on supplied table rows and agrees within tolerance. This does not reproduce other methods or the full study." if delta <= tolerance else "The stated operation was rerun on supplied table rows and differs beyond tolerance. Inspect cohort definition, preprocessing and rounding before treating this as a paper error."})
            return result
        except (TypeError, ValueError, KeyError, IndexError, OSError) as exc:
            result["reason"] = f"Tabular analysis could not be validated: {exc}"
            return result
    operation = proposal.get("operation")
    inputs = proposal.get("inputs")
    if operation is None or not isinstance(inputs, list) or not inputs:
        result["reason"] = "No independently computable result specified from the available data."
        return result
    try:
        if len(inputs) > 12:
            raise ValueError("Too many input cells")
        values_and_locations = [read_numeric_cell(folder, item) for item in inputs]
        computed = calculate(str(operation), [value for value, _ in values_and_locations])
        reported = float(proposal["reported_value"])
        tolerance = float(proposal.get("tolerance", 0))
        if not all(map(math.isfinite, [computed, reported, tolerance])) or tolerance < 0:
            raise ValueError("Nonfinite result or invalid tolerance")
        if not reported_number_in_quote(reported, str(proposal["quote"])):
            raise ValueError("Reported value is absent from the verified PDF quote")
        if tolerance > rounding_limit(reported, str(proposal["quote"])):
            raise ValueError("Tolerance exceeds the rounding precision visible in the PDF")
    except (TypeError, ValueError, KeyError, IndexError, OSError) as exc:
        result["reason"] = f"Calculation could not be validated: {exc}"
        return result
    result.update({
        "operation": operation,
        "inputs": [{"value": value, "location": location} for value, location in values_and_locations],
        "reported_value": reported,
        "computed_value": computed,
        "absolute_difference": abs(computed - reported),
        "tolerance": tolerance,
        "reproduction_status": "published_summary_recalculation",
        "check_verdict": "verified" if abs(computed - reported) <= tolerance else "contradicted",
        "verdict": "Partially supported" if abs(computed - reported) <= tolerance else "Not supported",
        "reason": "Published summary arithmetic agrees within tolerance; original analysis was not rerun." if abs(computed - reported) <= tolerance else "Published summary arithmetic differs beyond tolerance; inspect definitions and rounding before inferring a study-level error.",
    })
    if proposal.get("source_provenance") == "paper_transcription":
        result["source_provenance"] = "paper_transcription"
        result["reason"] += " The CSV transcribes published numbers; this is an internal consistency check, not an independent replication."
    return result


def aggregate_verdict(report: dict[str, Any]) -> dict[str, Any]:
    """Aggregate the per-claim checks into one overall paper assessment.

    The verdict is deliberately conservative: a numerical contradiction is
    reported as a discrepancy to inspect, a full match is reported as internal
    consistency of the published summary (not a replication), and a paper with
    no checkable claims stays unassessed.
    """
    claims = report.get("claims", [])
    if not claims:
        return {
            "status": "no_claims",
            "label": "Not assessable",
            "summary": "No claims passed the planning stage, so the paper remains unassessed by this tool.",
            "total": 0, "supported": 0, "contradicted": 0, "unassessable": 0,
            "discrepancy_claims": [],
        }
    supported = sum(1 for c in claims if c.get("check_verdict") == "verified")
    contradicted = sum(1 for c in claims if c.get("check_verdict") == "contradicted")
    unassessable = sum(1 for c in claims if c.get("check_verdict") == "unassessable")
    total = len(claims)
    discrepancy_claims = [c for c in claims if c.get("check_verdict") == "contradicted"]
    if contradicted > 0:
        status, label = "discrepancies", "Numerical discrepancies found"
        summary = (
            f"{contradicted} of {total} checked calculations differ from the reported value beyond the "
            "stated tolerance. Inspect the definitions, rounding and printed precision before inferring a "
            "study-level error; this does not by itself prove the underlying analysis is wrong."
        )
    elif supported > 0 and unassessable == 0:
        status, label = "consistent", "Checked figures are consistent"
        summary = (
            f"All {total} checked calculations agree within tolerance. This verifies the internal arithmetic "
            "of the published summary, not a rerun of the original participant-level analysis."
        )
    elif supported > 0:
        status, label = "partially_consistent", "Some figures consistent, others not assessable"
        summary = (
            f"{supported} of {total} checked calculations agree within tolerance; {unassessable} could not be "
            "independently assessed from the supplied evidence."
        )
    else:
        status, label = "not_assessable", "Could not be independently assessed"
        summary = (
            "No calculation could be verified from the supplied evidence, so the paper remains unassessed. "
            "This is a coverage limit of the tool, not a judgement about the study."
        )
    return {
        "status": status, "label": label, "summary": summary,
        "total": total, "supported": supported, "contradicted": contradicted,
        "unassessable": unassessable, "discrepancy_claims": discrepancy_claims,
    }


def _spec_verdict(item: dict[str, Any]) -> str:
    """Map an internal check_verdict to the dossier's spec verdict label."""
    return {
        "verified": "Verified",
        "contradicted": "Contradicted",
        "unassessable": "Cannot be assessed",
    }.get(str(item.get("check_verdict")), "Cannot be assessed")


def _claim_text(report: dict[str, Any]) -> str:
    """Synthesize a <=150-word summary of what the paper claims, from its claims."""
    claims = report.get("claims", [])
    parts = [f"Claim {c['id']}: {c.get('claim', '')}".strip() for c in claims if c.get("claim")]
    if not parts:
        return "No claims passed the planning stage, so the paper remains unassessed by this tool."
    text = " ".join(parts)
    words = text.split()
    if len(words) > 150:
        text = " ".join(words[:150]) + " ..."
    return text


def _recommendation(report: dict[str, Any]) -> tuple[str, str, str]:
    """Derive a tool-suggested editorial action and confidence from the evidence.

    This is a transparent, evidence-tied suggestion, not a peer-review verdict.
    """
    aggregate = report.get("verdict_summary", {})
    total = int(aggregate.get("total", 0))
    supported = int(aggregate.get("supported", 0))
    contradicted = int(aggregate.get("contradicted", 0))
    unassessable = int(aggregate.get("unassessable", 0))
    checkable = supported + contradicted
    coverage = (checkable / total) if total else 0.0
    if total == 0:
        return ("Cannot assess", "low", "No claims passed the planning stage, so no editorial action can be supported.")
    if contradicted > 0:
        action = "Major revision"
        confidence = "high" if coverage >= 0.5 else "medium"
        rationale = f"{contradicted} of {total} claims show discrepancies beyond tolerance; resolve these before acceptance."
    elif supported > 0 and unassessable == 0:
        action = "Accept"
        confidence = "high" if coverage >= 0.5 else "medium"
        rationale = f"All {total} checkable claims agree within tolerance; internal arithmetic is consistent."
    elif supported > 0:
        action = "Minor revision"
        confidence = "medium" if coverage >= 0.3 else "low"
        rationale = f"{supported} of {total} claims agree; {unassessable} could not be assessed from supplied evidence."
    else:
        action = "Major revision"
        confidence = "low"
        rationale = f"None of {total} claims could be independently assessed; evidence is insufficient to support acceptance."
    return (action, confidence, rationale)


def render_dossier(report: dict[str, Any]) -> str:
    lines = [f"# Review dossier: {report['paper_id']}", "", "## Summary", "", _claim_text(report), "", "## Main claims and evidence checks", ""]
    for item in report.get("claims", []):
        lines += [f"### {item['id']}. {item.get('claim') or 'Unspecified claim'}", "", f"- Verdict: **{_spec_verdict(item)}**", f"- Source: {item.get('paper_location', 'n/a')}", f"- Verified PDF citation: {'yes' if item.get('citation_verified') else 'no'}", f"- Quoted evidence: {json.dumps(item.get('quote', ''), ensure_ascii=False)}", f"- Reproduction status: {item.get('reproduction_status', 'not_run')}"]
        if "computed_value" in item:
            if "analysis" in item:
                trace = item["analysis"]
                lines += [f"- Calculation: `{item['operation']}` on {trace['source']} (SHA-256 {trace['sha256']}); {trace['rows_used']} rows used, filters {json.dumps(trace['filters'], ensure_ascii=False)}"]
            else:
                lines += [f"- Calculation: `{item['operation']}` on " + ", ".join(f"{v['value']} ({v['location']})" for v in item["inputs"])]
            lines += [f"- Reported: {item['reported_value']}; computed: {item['computed_value']:.8g}; absolute difference: {item['absolute_difference']:.8g}; tolerance: {item['tolerance']}"]
        lines += [f"- Limit: {item.get('reason', 'n/a')}", ""]
    if not report.get("claims"):
        lines += ["No claim passed the planning stage. The paper remains unassessed.", ""]
    verified = [c for c in report.get("claims", []) if c.get("check_verdict") == "verified"]
    failed = [c for c in report.get("claims", []) if c.get("check_verdict") == "contradicted"]
    not_run = [c for c in report.get("claims", []) if c.get("check_verdict") == "unassessable"]
    lines += ["## Data and code check", "", f"Inventoried {len(report.get('inventory', []))} files (see `report.json` for hashes). Arithmetic and tabular checks executed where inputs allowed: {len(verified)} verified, {len(failed)} failed beyond tolerance, {len(not_run)} could not be run. Supplied code and full statistical pipelines were not executed.", ""]
    lines += ["## Reporting gaps", "", "**Documented problems (verified location, but a discrepancy or failed check):**"]
    documented_problems = [c for c in failed if c.get("citation_verified")]
    if documented_problems:
        for c in documented_problems:
            lines.append(f"- Claim {c['id']}: {c.get('reason', '')}")
    else:
        lines.append("- None identified.")
    lines += ["", "**Missing information (unverified location or insufficient numeric inputs):**"]
    missing_information = [c for c in not_run]
    if missing_information:
        for c in missing_information:
            lines.append(f"- Claim {c['id']}: {c.get('reason', '')}")
    else:
        lines.append("- None identified.")
    lines += ["", "This version does not inspect figures visually or run R objects or author code.", ""]
    lines += ["## Questions for the authors", ""]
    if missing_information:
        lines.append("- Which participant-level data, analysis scripts, and exact preprocessing settings back the claims marked above, so they can be independently rerun?")
    lines.append("- Can you provide the exact cohort definitions, unit conventions, and rounding rules used for each reported summary statistic?")
    lines.append("- Are any reported figures derived from simulations or models not included in the supplied materials?")
    lines.append("")
    lines += ["## Final verdict"]
    verdict = aggregate_verdict(report)
    lines += ["", f"**Status: {verdict['label']}**", "", verdict["summary"], "", f"- Checked claims: {verdict['total']}", f"- Consistent within tolerance: {verdict['supported']}", f"- Discrepancies beyond tolerance: {verdict['contradicted']}", f"- Could not be assessed: {verdict['unassessable']}"]
    if verdict["discrepancy_claims"]:
        lines += ["", "Claims with discrepancies:", ""]
        for c in verdict["discrepancy_claims"]:
            computed = c.get("computed_value")
            computed_text = f"{computed:.8g}" if isinstance(computed, (int, float)) else "n/a"
            lines.append(f"- {c['id']}. {c['claim'] or 'Unspecified claim'} — reported {c.get('reported_value')}, computed {computed_text} ({c.get('source')})")
    lines.append("")
    action, confidence, rationale = _recommendation(report)
    lines += ["## Recommendation", "", f"**Suggested editorial action: {action}** (confidence: {confidence})", "", rationale, "", "This is a tool-generated suggestion derived from the checks above, not a peer-review decision; a human reviewer must inspect the dossier and remaining evidence.", ""]
    return "\n".join(lines)


def review_folder(folder: Path, output: Path, model: str, max_claims: int, provider: str = "openai", plan_path: Path | None = None, api_key: str | None = None, on_progress: Callable[[str, int, int], None] | None = None) -> dict[str, Any]:
    pdf = folder / "paper.pdf"
    if not pdf.is_file():
        raise ValueError(f"Missing paper.pdf in {folder}")
    if on_progress:
        on_progress("reading", 0, 0)
    pages = read_pdf(folder, pdf)
    if on_progress:
        on_progress("planning", 0, 0)
    if plan_path is None:
        proposed = propose_claims(folder, pages, model, max_claims, provider, api_key)
    else:
        plan = json.loads(plan_path.read_text(encoding="utf-8"))
        if not isinstance(plan, dict) or plan.get("paper_id") != folder.name or not isinstance(plan.get("claims"), list):
            raise ValueError("Audit plan does not match the paper folder or lacks claims")
        proposed = plan["claims"][:max_claims]
    claims = []
    if on_progress:
        on_progress("checking", 0, len(proposed))
    for index, proposal in enumerate(proposed, 1):
        claims.append(evaluate(folder, pages, proposal, index))
        if on_progress:
            on_progress("checking", index, len(proposed))
    if on_progress:
        on_progress("saving", len(proposed), len(proposed))
    report = {"paper_id": folder.name, "provider": provider, "model": model, "pdf_pages": len(pages), "inventory": inventory(folder), "claims": claims}
    report["verdict_summary"] = aggregate_verdict(report)
    output.mkdir(parents=True, exist_ok=True)
    (output / "report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    (output / "dossier.md").write_text(render_dossier(report), encoding="utf-8")
    (output / "error.txt").unlink(missing_ok=True)
    return report


def build_collection_summary(reports: list[dict[str, Any]]) -> dict[str, Any]:
    """Cross-paper synthesis: conflicting findings, shared data, further evidence needed.

    Deterministic and honest: only reports what the per-paper checks support.
    """
    conflicting: list[dict[str, Any]] = []
    further_evidence: list[str] = []
    by_sha: dict[str, list[str]] = {}
    per_paper: list[dict[str, Any]] = []
    for report in reports:
        paper = report.get("paper_id", "?")
        claims = report.get("claims", [])
        contradicted = [c for c in claims if c.get("check_verdict") == "contradicted"]
        unassessable = [c for c in claims if c.get("check_verdict") == "unassessable"]
        verdict = report.get("verdict_summary", {}).get("label", "unknown")
        per_paper.append({"paper_id": paper, "verdict": verdict, "claims": len(claims),
                          "contradicted": len(contradicted), "unassessable": len(unassessable)})
        if contradicted:
            conflicting.append({"paper_id": paper, "count": len(contradicted),
                                "claims": [c.get("claim", "") for c in contradicted]})
        for c in unassessable:
            reason = c.get("reason", "").strip()
            if reason:
                further_evidence.append(f"{paper}, claim {c.get('id')}: {reason}")
        for entry in report.get("inventory", []):
            sha = entry.get("sha256")
            rel = entry.get("path")
            if sha and rel:
                by_sha.setdefault(sha, []).append(f"{paper}:{rel}")
    shared_data = [{"sha256": sha, "references": refs} for sha, refs in by_sha.items() if len(refs) > 1]
    return {
        "per_paper": per_paper,
        "conflicting_findings": conflicting,
        "shared_data": shared_data,
        "further_evidence_needed": further_evidence,
    }


def render_collection_markdown(summary: dict[str, Any]) -> str:
    lines = ["# Collection summary", "",
             "Cross-paper synthesis of the automated checks. This is not a peer review.", ""]
    lines.append("## Per-paper verdicts")
    for p in summary["per_paper"]:
        lines.append(f"- {p['paper_id']}: {p['verdict']} ({p['claims']} claims, {p['contradicted']} contradicted, {p['unassessable']} unassessable)")
    lines.append("")
    lines.append("## Conflicting findings across papers")
    if summary["conflicting_findings"]:
        for c in summary["conflicting_findings"]:
            lines.append(f"- {c['paper_id']}: {c['count']} claim(s) differ beyond tolerance")
    else:
        lines.append("- No numerical discrepancies found across the checked papers.")
    lines.append("")
    lines.append("## Studies that share the same data")
    if summary["shared_data"]:
        for s in summary["shared_data"]:
            lines.append(f"- Data file SHA-256 {s['sha256'][:12]}… referenced by: {', '.join(s['references'])}")
    else:
        lines.append("- No shared data files detected by content hash.")
    lines.append("")
    lines.append("## Further evidence needed")
    if summary["further_evidence_needed"]:
        for e in summary["further_evidence_needed"]:
            lines.append(f"- {e}")
    else:
        lines.append("- None identified from the supplied evidence.")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Create source-checked first-pass review dossiers")
    parser.add_argument("--input", type=Path, required=True, help="Paper folder or parent collection folder")
    parser.add_argument("--output", type=Path, default=Path("outputs"))
    parser.add_argument("--provider", choices=["gemini", "openai", "anthropic"], default="gemini")
    parser.add_argument("--model", help="Override the provider's default model")
    parser.add_argument("--max-claims", type=int, default=12)
    parser.add_argument("--plan", type=Path, help="Use a source-checked local audit plan without an API call (one paper folder only)")
    args = parser.parse_args(argv)
    if not args.input.is_dir() or args.max_claims < 1 or args.max_claims > 30:
        parser.error("--input must be a folder and --max-claims must be 1 through 30")
    model = args.model or {"gemini": "gemini-3.5-flash-lite", "openai": "gpt-6.2-sol", "anthropic": "claude-opus-5-5"}[args.provider]
    key_name = {"gemini": "GEMINI_API_KEY", "openai": "OPENAI_API_KEY", "anthropic": "ANTHROPIC_API_KEY"}[args.provider]
    if args.plan is None and not os.getenv(key_name):
        parser.error(f"{key_name} is missing. Set it in your shell; never commit it.")
    folders = [args.input] if (args.input / "paper.pdf").is_file() else sorted(p for p in args.input.iterdir() if p.is_dir() and (p / "paper.pdf").is_file())
    if not folders:
        parser.error("No paper.pdf found in --input")
    if args.plan is not None and (len(folders) != 1 or not args.plan.is_file()):
        parser.error("--plan requires one paper folder and an existing JSON plan")
    if args.plan is not None:
        model = "source-checked-local-plan"
        args.provider = "local"
    results = []
    reports = []
    for folder in folders:
        print(f"Reviewing {folder.name}...", flush=True)
        try:
            report = review_folder(folder, args.output / folder.name, model, args.max_claims, args.provider, args.plan)
            reports.append(report)
            results.append({"paper_id": folder.name, "status": "completed", "claims": len(report["claims"]), "recalculated": sum(item["reproduction_status"] == "published_summary_recalculation" for item in report["claims"])})
        except Exception as exc:
            dest = args.output / folder.name
            dest.mkdir(parents=True, exist_ok=True)
            (dest / "error.txt").write_text(f"{type(exc).__name__}: {exc}\n", encoding="utf-8")
            fallback = {"paper_id": folder.name, "provider": args.provider, "model": model, "inventory": inventory(folder), "claims": [], "error": f"{type(exc).__name__}: {exc}"}
            (dest / "report.json").write_text(json.dumps(fallback, indent=2, ensure_ascii=False), encoding="utf-8")
            (dest / "dossier.md").write_text(render_dossier(fallback) + f"\n## Execution error\n\n{fallback['error']}\n", encoding="utf-8")
            results.append({"paper_id": folder.name, "status": "failed", "error": f"{type(exc).__name__}: {exc}"})
            print(f"  Failed: {exc}", file=sys.stderr)
    args.output.mkdir(parents=True, exist_ok=True)
    collection = build_collection_summary(reports)
    collection["execution"] = results
    (args.output / "collection_summary.json").write_text(json.dumps(collection, indent=2), encoding="utf-8")
    (args.output / "collection_summary.md").write_text(render_collection_markdown(collection), encoding="utf-8")
    return 1 if any(item["status"] == "failed" for item in results) else 0


if __name__ == "__main__":
    raise SystemExit(main())
