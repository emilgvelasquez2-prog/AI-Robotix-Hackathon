"""PDF highlighting and annotated export for source-checked review findings."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

import pymupdf as fitz


COLORS = {
    "Supported": (0.15, 0.55, 0.35),
    "Partially supported": (0.10, 0.43, 0.71),
    "Not supported": (0.85, 0.25, 0.22),
    "Cannot be assessed": (0.82, 0.56, 0.13),
}


def load_report(path: Path, pdf_path: Path) -> dict[str, Any]:
    report = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(report, dict) or not isinstance(report.get("claims"), list):
        raise ValueError("Invalid report.json")
    recorded = next((item.get("sha256") for item in report.get("inventory", []) if item.get("path") == "paper.pdf"), None)
    if recorded:
        actual = hashlib.sha256(pdf_path.read_bytes()).hexdigest()
        if actual != recorded:
            raise ValueError("The paper.pdf differs from the one used for this review. Run the reviewer again.")
    return report


def claim_page(claim: dict[str, Any], total_pages: int) -> int | None:
    match = re.search(r"PDF page (\d+)", str(claim.get("paper_location", "")))
    if not match:
        return None
    number = int(match.group(1))
    return number if 1 <= number <= total_pages else None


def locate_quote(page: fitz.Page, quote: str) -> tuple[list[fitz.Quad], str]:
    """Find the full quote, or a marked partial anchor when PDF encodings differ."""
    if not quote or len(quote.strip()) < 12:
        return [], "not_found"
    exact = page.search_for(quote, quads=True)
    if exact:
        return exact, "full_quote"
    words = quote.split()
    # Short distinctive fragments cope with line breaks and extraction differences.
    for count in (12, 9, 6):
        if len(words) < count:
            continue
        for start in (0, max(0, len(words) // 2 - count // 2), len(words) - count):
            fragment = " ".join(words[start : start + count])
            matches = page.search_for(fragment, quads=True)
            if matches:
                return matches, "partial_anchor"
    return [], "not_found"


def annotation_note(claim: dict[str, Any]) -> str:
    parts = [f"Finding {claim.get('id', '?')}: {claim.get('claim', '')}", f"Verdict: {claim.get('verdict', 'Cannot be assessed')}"]
    if "computed_value" in claim:
        parts.append(f"Reported: {claim.get('reported_value')} | Recomputed: {claim.get('computed_value')} | Tolerance: {claim.get('tolerance')}")
    parts.append(str(claim.get("reason", "")))
    return "\n".join(parts)[:1800]


def mark_page(page: fitz.Page, claims: list[dict[str, Any]], page_number: int, selected_id: int | None = None) -> list[dict[str, Any]]:
    locations = []
    note_positions: list[float] = []
    for claim in claims:
        if claim_page(claim, page.parent.page_count) != page_number:
            continue
        quads, quality = locate_quote(page, str(claim.get("quote", ""))) if claim.get("citation_verified") else ([], "not_verified")
        color = COLORS.get(str(claim.get("verdict")), COLORS["Cannot be assessed"])
        if quads:
            annot = page.add_highlight_annot(quads)
            annot.set_colors(stroke=color)
            annot.set_opacity(0.55 if claim.get("id") == selected_id else 0.32)
            annot.set_info(title=f"Finding {claim.get('id', '?')}", content=annotation_note(claim))
            annot.update()
            note_y = quads[0].rect.y0
        else:
            note_y = 28 + 22 * len(locations)
        while any(abs(note_y - previous) < 20 for previous in note_positions):
            note_y += 20
        note_y = min(note_y, page.rect.height - 24)
        note_positions.append(note_y)
        anchor = fitz.Point(20, note_y)
        note = page.add_text_annot(anchor, annotation_note(claim))
        note.set_info(title=f"Finding {claim.get('id', '?')}", content=annotation_note(claim))
        note.set_colors(stroke=color)
        note.update()
        locations.append({
            "id": claim.get("id"),
            "quality": quality,
            "anchor": (anchor.x, anchor.y),
            "rects": [[quad.rect.x0, quad.rect.y0, quad.rect.x1, quad.rect.y1] for quad in quads],
        })
    return locations


def page_preview(pdf_path: Path, report: dict[str, Any], page_number: int, selected_id: int | None = None, zoom: float = 1.5) -> tuple[bytes, list[dict[str, Any]]]:
    with fitz.open(pdf_path) as doc:
        if not 1 <= page_number <= doc.page_count:
            raise ValueError("Page number is out of range")
        page = doc[page_number - 1]
        locations = mark_page(page, report["claims"], page_number, selected_id)
        pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False, annots=True)
        return pix.tobytes("png"), locations


def annotated_pdf(pdf_path: Path, report: dict[str, Any]) -> bytes:
    with fitz.open(pdf_path) as doc:
        for number in range(1, doc.page_count + 1):
            mark_page(doc[number - 1], report["claims"], number)
        output = doc.tobytes(garbage=4, deflate=True)
    with fitz.open(stream=output, filetype="pdf") as check:
        if check.page_count == 0:
            raise ValueError("Annotated PDF has no pages")
    return output
