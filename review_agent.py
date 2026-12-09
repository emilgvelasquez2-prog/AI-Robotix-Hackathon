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


def render_dossier(report: dict[str, Any]) -> str:
    lines = [f"# Review dossier: {report['paper_id']}", "", "## Summary", "", "Automated first pass over the supplied paper. This is not a complete peer review.", "", "## Main claims and evidence checks", ""]
    for item in report["claims"]:
        lines += [f"### {item['id']}. {item['claim'] or 'Unspecified claim'}", "", f"- Verdict: **{item['verdict']}**", f"- Source: {item['paper_location']}", f"- Verified PDF citation: {'yes' if item['citation_verified'] else 'no'}", f"- Quoted evidence: {json.dumps(item['quote'], ensure_ascii=False)}", f"- Reproduction status: {item['reproduction_status']}"]
        if "computed_value" in item:
            if "analysis" in item:
                trace = item["analysis"]
                lines += [f"- Calculation: `{item['operation']}` on {trace['source']} (SHA-256 {trace['sha256']}); {trace['rows_used']} rows used, filters {json.dumps(trace['filters'], ensure_ascii=False)}"]
            else:
                lines += [f"- Calculation: `{item['operation']}` on " + ", ".join(f"{v['value']} ({v['location']})" for v in item["inputs"])]
            lines += [f"- Reported: {item['reported_value']}; computed: {item['computed_value']:.8g}; absolute difference: {item['absolute_difference']:.8g}; tolerance: {item['tolerance']}"]
        lines += [f"- Limit: {item['reason']}", ""]
    if not report["claims"]:
        lines += ["No claim passed the planning stage. The paper remains unassessed.", ""]
    lines += ["## Data and code check", "", f"Inventoried {len(report['inventory'])} files. See `report.json` for hashes. Listed arithmetic and tabular calculations were executed when possible. Supplied code and full statistical pipelines were not run.", "", "## Reporting gaps", "", "Claims without verified locations or sufficient numeric inputs are marked Cannot be assessed. This version does not inspect figures visually or run R objects or author code.", "", "## Questions for the authors", "", "Which underlying participant-level data, analysis scripts, and exact preprocessing settings can be made available for independent reruns?", "", "## Final verdict"]
    verdict = aggregate_verdict(report)
    lines += ["", f"**Status: {verdict['label']}**", "", verdict["summary"], "", f"- Checked claims: {verdict['total']}", f"- Consistent within tolerance: {verdict['supported']}", f"- Discrepancies beyond tolerance: {verdict['contradicted']}", f"- Could not be assessed: {verdict['unassessable']}"]
    if verdict["discrepancy_claims"]:
        lines += ["", "Claims with discrepancies:", ""]
        for c in verdict["discrepancy_claims"]:
            computed = c.get("computed_value")
            computed_text = f"{computed:.8g}" if isinstance(computed, (int, float)) else "n/a"
            lines.append(f"- {c['id']}. {c['claim'] or 'Unspecified claim'} — reported {c.get('reported_value')}, computed {computed_text} ({c.get('source')})")
    lines += ["", "## Recommendation", "", "No publication recommendation is made by this first-pass tool; a human reviewer must inspect the dossier and remaining evidence.", ""]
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
    for folder in folders:
        print(f"Reviewing {folder.name}...", flush=True)
        try:
            report = review_folder(folder, args.output / folder.name, model, args.max_claims, args.provider, args.plan)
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
    (args.output / "collection_summary.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    summary_lines = ["# Collection run summary", "", "This file reports execution status only; cross-paper scientific synthesis requires further review.", ""]
    for item in results:
        detail = f"{item['claims']} proposed claims, {item['recalculated']} summary calculations completed" if item["status"] == "completed" else item["error"]
        summary_lines.append(f"- {item['paper_id']}: {item['status']} — {detail}")
    (args.output / "collection_summary.md").write_text("\n".join(summary_lines) + "\n", encoding="utf-8")
    return 1 if any(item["status"] == "failed" for item in results) else 0


if __name__ == "__main__":
    raise SystemExit(main())
