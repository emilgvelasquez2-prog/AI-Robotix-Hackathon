"""Local PaperLens web app for browsing source-checked PDF reviews."""

from __future__ import annotations

import argparse
import asyncio
import io
import os
import re
import uuid
import zipfile
from pathlib import Path

import pymupdf as fitz
import uvicorn
from starlette.applications import Starlette
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from review_visual import annotated_pdf, load_report, mark_page, page_preview
from review_agent import review_folder


ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "outputs"
FRONTEND = ROOT / "paperlens"
UPLOADS = ROOT / "uploads"
UPLOAD_MARKER = ".paperlens-upload"
JOBS: dict[str, dict] = {}
UPLOAD_LIMIT = 75 * 1024 * 1024
ZIP_UNPACK_LIMIT = 300 * 1024 * 1024


def paper_folder(paper_id: str) -> Path:
    """Only serve papers uploaded through this app; never trust a URL as a path."""
    if UPLOADS.is_dir():
        for folder in UPLOADS.iterdir():
            if folder.is_dir() and folder.name.startswith("upload_") and folder.name == paper_id and (folder / UPLOAD_MARKER).is_file() and (folder / "paper.pdf").is_file():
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
    if UPLOADS.is_dir():
        for folder in sorted(UPLOADS.iterdir(), key=lambda path: path.stat().st_mtime, reverse=True):
            if folder.is_dir() and folder.name.startswith("upload_") and (folder / UPLOAD_MARKER).is_file() and (folder / "paper.pdf").is_file():
                papers.append({
                    "id": folder.name,
                    "title": display_title(folder),
                    "has_report": (RESULTS / folder.name / "report.json").is_file(),
                })
    return JSONResponse({"papers": papers}, headers={"Cache-Control": "no-store"})


def _safe_member(name: str) -> Path:
    normalized = name.replace("\\", "/")
    path = Path(normalized)
    if path.is_absolute() or ".." in path.parts or ":" in normalized or not path.parts:
        raise ValueError("El ZIP contiene una ruta insegura.")
    return path


def _validate_pdf(path: Path) -> None:
    try:
        with fitz.open(path) as doc:
            if doc.page_count < 1 or doc.page_count > 500:
                raise ValueError("El PDF debe tener entre 1 y 500 páginas.")
    except (fitz.FileDataError, fitz.EmptyFileError) as exc:
        raise ValueError("El archivo no es un PDF válido.") from exc


def _extract_zip(payload: bytes, folder: Path) -> None:
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        files = [item for item in archive.infolist() if not item.is_dir()]
        if len(files) > 500 or sum(item.file_size for item in files) > ZIP_UNPACK_LIMIT:
            raise ValueError("El ZIP excede el límite de 500 archivos o 300 MB extraídos.")
        pdfs = [item for item in files if _safe_member(item.filename).suffix.lower() == ".pdf"]
        preferred = [item for item in pdfs if _safe_member(item.filename).name.lower() == "paper.pdf"]
        if len(preferred) == 1:
            primary = preferred[0]
        elif len(pdfs) == 1:
            primary = pdfs[0]
        else:
            raise ValueError("El ZIP debe incluir un único paper.pdf, o un único PDF.")
        common_parent = _safe_member(primary.filename).parent
        written: set[Path] = set()
        for item in files:
            raw = _safe_member(item.filename)
            if (item.external_attr >> 16) & 0o170000 == 0o120000:
                raise ValueError("El ZIP no puede incluir enlaces simbólicos.")
            if item.file_size > UPLOAD_LIMIT:
                raise ValueError("Un archivo del ZIP supera 75 MB.")
            try:
                relative = raw.relative_to(common_parent)
            except ValueError:
                continue
            if not relative.parts:
                continue
            target = folder / ("paper.pdf" if item == primary else relative)
            if target in written:
                raise ValueError("El ZIP contiene nombres de archivo duplicados.")
            written.add(target)
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(item) as source, target.open("wb") as sink:
                remaining = item.file_size
                while remaining:
                    block = source.read(min(1024 * 1024, remaining))
                    if not block:
                        raise ValueError("Archivo ZIP incompleto.")
                    sink.write(block)
                    remaining -= len(block)
        _validate_pdf(folder / "paper.pdf")


async def upload_paper(request) -> JSONResponse:
    form = await request.form(max_files=50, max_fields=10)
    files = form.getlist("files")
    if not files or len(files) > 50 or any(not isinstance(item, UploadFile) for item in files):
        await form.close()
        raise HTTPException(400, "Adjunta un PDF o un ZIP con paper y materiales.")
    title = str(form.get("title", "")).strip()[:180]
    folder = UPLOADS / f"upload_{uuid.uuid4().hex[:12]}"
    folder.mkdir(parents=True, exist_ok=False)
    try:
        if len(files) == 1 and str(files[0].filename).lower().endswith(".zip"):
            payload = await files[0].read(UPLOAD_LIMIT + 1)
            if len(payload) > UPLOAD_LIMIT:
                raise ValueError("El ZIP supera 75 MB.")
            _extract_zip(payload, folder)
        else:
            pdfs = [item for item in files if str(item.filename).lower().endswith(".pdf")]
            if len(pdfs) != 1:
                raise ValueError("Selecciona exactamente un PDF principal; los materiales adicionales pueden ser CSV o Excel.")
            written: set[Path] = set()
            for item in files:
                name = _safe_member(str(item.filename)).name
                if Path(name).suffix.lower() not in {".pdf", ".csv", ".xlsx", ".xls", ".txt", ".md", ".r", ".py", ".rda"}:
                    raise ValueError(f"Formato no admitido: {name}")
                target = folder / ("paper.pdf" if item == pdfs[0] else "data/" + name)
                if target in written:
                    raise ValueError("Hay archivos con el mismo nombre. Usa un ZIP con carpetas para distinguirlos.")
                written.add(target)
                target.parent.mkdir(parents=True, exist_ok=True)
                payload = await item.read(UPLOAD_LIMIT + 1)
                if len(payload) > UPLOAD_LIMIT:
                    raise ValueError(f"El archivo supera 75 MB: {name}")
                target.write_bytes(payload)
            _validate_pdf(folder / "paper.pdf")
        if not title:
            title = str(files[0].filename).rsplit(".", 1)[0]
        (folder / "README.md").write_text(f"# {title.replace(chr(10), ' ').replace(chr(13), ' ')}\n", encoding="utf-8")
        (folder / UPLOAD_MARKER).write_text("PaperLens upload\n", encoding="utf-8")
    except (ValueError, zipfile.BadZipFile) as exc:
        import shutil
        shutil.rmtree(folder)
        raise HTTPException(400, str(exc)) from exc
    finally:
        await form.close()
    return JSONResponse({"id": folder.name, "title": title}, status_code=201)


async def _run_job(job_id: str, folder: Path, provider: str, model: str, max_claims: int, plan_path: Path | None, api_key: str | None) -> None:
    JOBS[job_id]["status"] = "running"
    JOBS[job_id]["stage"] = "reading"
    try:
        def on_progress(stage: str, done: int = 0, total: int = 0) -> None:
            JOBS[job_id].update(stage=stage, done=done, total=total)

        await asyncio.to_thread(review_folder, folder, RESULTS / folder.name, model, max_claims, provider, plan_path, api_key, on_progress)
        JOBS[job_id].update(status="completed", stage="completed")
    except Exception as exc:
        JOBS[job_id].update(status="failed", error=f"{type(exc).__name__}: {exc}")


async def start_review(request) -> JSONResponse:
    folder = paper_folder(request.path_params["paper_id"])
    try:
        body = await request.json()
    except ValueError:
        raise HTTPException(400, "Opciones de revisión inválidas.")
    provider = body.get("provider", "gemini")
    if provider not in {"gemini", "openai", "anthropic", "local"}:
        raise HTTPException(400, "Proveedor inválido.")
    max_claims = body.get("max_claims", 12)
    if not isinstance(max_claims, int) or not 1 <= max_claims <= 30:
        raise HTTPException(400, "El número de afirmaciones debe estar entre 1 y 30.")
    models = {"gemini": "gemini-3.5-flash-lite", "openai": "gpt-6.2-sol", "anthropic": "claude-opus-5-5", "local": "source-checked-local-plan"}
    model = str(body.get("model") or models[provider]).strip()[:100]
    api_key = body.get("api_key")
    if api_key is not None and (not isinstance(api_key, str) or len(api_key) > 512):
        raise HTTPException(400, "Clave de API inválida.")
    api_key = api_key.strip() if api_key else None
    plan_path = None
    if provider == "local":
        plan_path = ROOT / "audits" / f"{folder.name}.json"
        if not plan_path.is_file():
            raise HTTPException(400, "Este paper no tiene un plan local; selecciona una API.")
    else:
        key_name = {"gemini": "GEMINI_API_KEY", "openai": "OPENAI_API_KEY", "anthropic": "ANTHROPIC_API_KEY"}[provider]
        if not api_key and not os.getenv(key_name):
            raise HTTPException(400, f"Introduce una clave para esta revisión o define {key_name} en la terminal que inició PaperLens.")
    if any(job["paper_id"] == folder.name and job["status"] in {"queued", "running"} for job in JOBS.values()):
        raise HTTPException(409, "Ya hay una revisión en curso para este paper.")
    job_id = uuid.uuid4().hex
    JOBS[job_id] = {"id": job_id, "paper_id": folder.name, "status": "queued", "stage": "queued", "done": 0, "total": 0, "provider": provider}
    asyncio.create_task(_run_job(job_id, folder, provider, model, max_claims, plan_path, api_key))
    return JSONResponse(JOBS[job_id], status_code=202)


async def get_job(request) -> JSONResponse:
    job = JOBS.get(request.path_params["job_id"])
    if not job:
        raise HTTPException(404, "Trabajo no encontrado; pudo reiniciarse el servidor.")
    return JSONResponse(job, headers={"Cache-Control": "no-store"})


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
    return FileResponse(FRONTEND / "index.html", headers={"Cache-Control": "no-store"})


async def http_error(request, exc: HTTPException) -> JSONResponse:
    return JSONResponse({"error": exc.detail}, status_code=exc.status_code)


app = Starlette(
    routes=[
        Route("/", homepage),
        Route("/api/papers", list_papers),
        Route("/api/uploads", upload_paper, methods=["POST"]),
        Route("/api/jobs/{job_id}", get_job),
        Route("/api/papers/{paper_id}", get_paper),
        Route("/api/papers/{paper_id}/reviews", start_review, methods=["POST"]),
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
