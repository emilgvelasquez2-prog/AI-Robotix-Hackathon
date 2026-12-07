"""Local PaperLens web app for browsing source-checked PDF reviews."""

from __future__ import annotations

import argparse
import re
from pathlib import Path

import pymupdf as fitz
import uvicorn
from starlette.applications import Starlette
from starlette.exceptions import HTTPException
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from review_visual import annotated_pdf, load_report, mark_page, page_preview


ROOT = Path(__file__).resolve().parent
COLLECTION = ROOT / "AI_Robotix_Hackathon_Papers"
RESULTS = ROOT / "outputs"
FRONTEND = ROOT / "paperlens"


def paper_folder(paper_id: str) -> Path:
    """Only accept a paper name from the local collection; never trust a URL as a path."""
    if not COLLECTION.is_dir():
        raise HTTPException(503, "No se encontró la colección de papers.")
    for folder in COLLECTION.iterdir():
        if folder.is_dir() and folder.name == paper_id and (folder / "paper.pdf").is_file():
            return folder
    raise HTTPException(404, "Paper no encontrado.")


def paper_report(folder: Path, required: bool = True) -> dict | None:
    report_path = RESULTS / folder.name / "report.json"
    if not report_path.is_file():
        if required:
            raise HTTPException(404, "Este paper aún no tiene revisión. Ejecuta review_agent.py primero.")
        return None
    try:
        return load_report(report_path, folder / "paper.pdf")
    except (ValueError, OSError) as exc:
        raise HTTPException(409, str(exc)) from exc


def display_title(folder: Path) -> str:
    readme = folder / "README.md"
    if readme.is_file():
        for line in readme.read_text(encoding="utf-8").splitlines():
            if line.startswith("# "):
                return line[2:].strip()
    return folder.name.replace("_", " ")


async def list_papers(request) -> JSONResponse:
    papers = []
    if COLLECTION.is_dir():
        for folder in sorted(COLLECTION.iterdir()):
            if folder.is_dir() and (folder / "paper.pdf").is_file():
                papers.append({
                    "id": folder.name,
                    "title": display_title(folder),
                    "has_report": (RESULTS / folder.name / "report.json").is_file(),
                })
    return JSONResponse({"papers": papers}, headers={"Cache-Control": "no-store"})


async def get_paper(request) -> JSONResponse:
    folder = paper_folder(request.path_params["paper_id"])
    report = paper_report(folder, required=False)
    with fitz.open(folder / "paper.pdf") as doc:
        page_count = doc.page_count
    return JSONResponse({
        "id": folder.name,
        "title": display_title(folder),
        "page_count": page_count,
        "report": report,
    }, headers={"Cache-Control": "no-store"})


def valid_page(request, folder: Path) -> tuple[int, int]:
    number = int(request.path_params["page_number"])
    with fitz.open(folder / "paper.pdf") as doc:
        total = doc.page_count
    if not 1 <= number <= total:
        raise HTTPException(404, "Página fuera del PDF.")
    return number, total


async def get_page(request) -> JSONResponse:
    folder = paper_folder(request.path_params["paper_id"])
    report = paper_report(folder, required=False) or {"claims": []}
    number, total = valid_page(request, folder)
    with fitz.open(folder / "paper.pdf") as doc:
        page = doc[number - 1]
        annotations = mark_page(page, report["claims"], number)
        width, height = page.rect.width, page.rect.height
    return JSONResponse({
        "number": number,
        "total": total,
        "width": width,
        "height": height,
        "annotations": annotations,
        "image_url": f"/api/papers/{folder.name}/pages/{number}/image",
    }, headers={"Cache-Control": "no-store"})


async def get_page_image(request) -> Response:
    folder = paper_folder(request.path_params["paper_id"])
    report = paper_report(folder, required=False) or {"claims": []}
    number, _ = valid_page(request, folder)
    selected = request.query_params.get("selected")
    try:
        selected_id = int(selected) if selected is not None else None
    except ValueError:
        selected_id = None
    image, _ = page_preview(folder / "paper.pdf", report, number, selected_id, zoom=1.8)
    return Response(image, media_type="image/png", headers={"Cache-Control": "no-store"})


async def download_pdf(request) -> Response:
    folder = paper_folder(request.path_params["paper_id"])
    report = paper_report(folder)
    output = annotated_pdf(folder / "paper.pdf", report)
    safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", folder.name)
    return Response(
        output,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}_PaperLens.pdf"'},
    )


async def download_report(request) -> FileResponse:
    folder = paper_folder(request.path_params["paper_id"])
    paper_report(folder)
    return FileResponse(
        RESULTS / folder.name / "report.json",
        media_type="application/json",
        filename=f"{folder.name}_report.json",
    )


async def homepage(request) -> FileResponse:
    return FileResponse(FRONTEND / "index.html")


async def http_error(request, exc: HTTPException) -> JSONResponse:
    return JSONResponse({"error": exc.detail}, status_code=exc.status_code)


app = Starlette(
    routes=[
        Route("/", homepage),
        Route("/api/papers", list_papers),
        Route("/api/papers/{paper_id}", get_paper),
        Route("/api/papers/{paper_id}/pages/{page_number:int}", get_page),
        Route("/api/papers/{paper_id}/pages/{page_number:int}/image", get_page_image),
        Route("/api/papers/{paper_id}/downloads/annotated.pdf", download_pdf),
        Route("/api/papers/{paper_id}/downloads/report.json", download_report),
        Mount("/assets", app=StaticFiles(directory=FRONTEND), name="assets"),
    ],
    exception_handlers={HTTPException: http_error},
)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Start the local PaperLens review interface")
    parser.add_argument("--port", type=int, default=8502)
    args = parser.parse_args()
    uvicorn.run(app, host="127.0.0.1", port=args.port)
