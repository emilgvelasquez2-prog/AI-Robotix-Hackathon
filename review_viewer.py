"""Local visual review workspace. Start with: python -m streamlit run review_viewer.py"""

from __future__ import annotations

import html
from pathlib import Path

import pymupdf as fitz
import streamlit as st

from review_visual import COLORS, annotated_pdf, claim_page, load_report, page_preview


ROOT = Path(__file__).resolve().parent
DEFAULT_COLLECTION = ROOT / "AI_Robotix_Hackathon_Papers"
DEFAULT_RESULTS = ROOT / "outputs"
VERDICT_LABELS = {
    "Not supported": "Posible discrepancia",
    "Partially supported": "Verificación parcial",
    "Cannot be assessed": "No evaluable",
}


def badge(verdict: str) -> str:
    color = COLORS.get(verdict, COLORS["Cannot be assessed"])
    rgb = tuple(round(channel * 255) for channel in color)
    label = VERDICT_LABELS.get(verdict, verdict)
    return f'<span class="status" style="color:rgb{rgb};border-color:rgba{rgb + (0.45,)};background:rgba{rgb + (0.10,)}">{html.escape(label)}</span>'


def section(title: str, body: str) -> None:
    st.markdown(f"<div class='section-label'>{html.escape(title)}</div>", unsafe_allow_html=True)
    st.write(body)


st.set_page_config(page_title="PaperLens · Visor clásico", page_icon="🔬", layout="wide", initial_sidebar_state="collapsed")
st.markdown(
    """
    <style>
      .block-container {padding-top: 1.5rem; max-width: 1700px;}
      h1 {letter-spacing: -.04em; font-weight: 760; margin-bottom: .1rem;}
      h2,h3 {letter-spacing: -.02em;}
      .muted {color: #687180; font-size: .94rem;}
      .section-label {font-size:.72rem; font-weight:750; letter-spacing:.12em; text-transform:uppercase; color:#66768b; margin-top:1.25rem; margin-bottom:.28rem;}
      .status {display:inline-block; border:1px solid; border-radius:999px; padding:.26rem .65rem; font-weight:700; font-size:.78rem;}
      .paper-frame {border:1px solid #dce2ea; border-radius:10px; padding:7px; background:#e9edf2;}
      div[data-testid="stMetric"] {border:1px solid #e0e5eb; border-radius:12px; padding:11px 15px; background:#f8fafc;}
      @media (max-width: 1000px) {
        .st-key-review_layout [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] > div > div > [data-testid="stHeading"]) {flex-direction:column;}
        .st-key-review_layout [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] > div > div > [data-testid="stHeading"]) > [data-testid="stColumn"] {width:100% !important; min-width:0 !important;}
      }
    </style>
    """,
    unsafe_allow_html=True,
)

st.title("PaperLens · Visor clásico")
st.markdown("<div class='muted'>Revisión visual con evidencia localizable y límites explícitos</div>", unsafe_allow_html=True)

with st.sidebar:
    st.header("Colección")
    collection_text = st.text_input("Carpeta de papers", str(DEFAULT_COLLECTION))
    results_text = st.text_input("Carpeta de resultados", str(DEFAULT_RESULTS))
    collection = Path(collection_text).expanduser()
    results = Path(results_text).expanduser()
    if not collection.is_dir():
        st.error("No encuentro la carpeta de papers.")
        st.stop()
    papers = sorted(p for p in collection.iterdir() if p.is_dir() and (p / "paper.pdf").is_file())
    if not papers:
        st.error("No hay carpetas con paper.pdf.")
        st.stop()
    paper = st.selectbox("Paper", papers, format_func=lambda p: p.name)
    report_path = results / paper.name / "report.json"
    if not report_path.is_file():
        st.info("Este paper aún no tiene dossier. Ejecuta review_agent.py primero.")
        st.stop()
    try:
        report = load_report(report_path, paper / "paper.pdf")
    except (ValueError, OSError) as exc:
        st.error(str(exc))
        st.stop()
    st.caption(f"Modelo: {report.get('provider', 'desconocido')} / {report.get('model', 'desconocido')}")
    claims = report.get("claims", [])

with fitz.open(paper / "paper.pdf") as source_doc:
    total_pages = source_doc.page_count

counts = {
    "discrepancies": sum(c.get("verdict") == "Not supported" for c in claims),
    "partial": sum(c.get("verdict") == "Partially supported" for c in claims),
    "unassessed": sum(c.get("verdict") == "Cannot be assessed" for c in claims),
}
metric_cols = st.columns(4)
metric_cols[0].metric("Hallazgos", len(claims))
metric_cols[1].metric("Discrepancias", counts["discrepancies"])
metric_cols[2].metric("Verificación parcial", counts["partial"])
metric_cols[3].metric("Sin evaluar", counts["unassessed"])
if counts["discrepancies"] == 0 and counts["unassessed"]:
    st.info("Esta revisión todavía no demuestra un error del paper. Los hallazgos sin evaluar necesitan evidencia o cálculos adicionales.")

selected = st.selectbox(
    "Ir a un hallazgo",
    [None] + claims,
    format_func=lambda c: "Vista general" if c is None else f"{c.get('id', '?')} · {str(c.get('claim', ''))[:72]}",
)
if selected is not None:
    st.markdown(badge(str(selected.get("verdict", "Cannot be assessed"))), unsafe_allow_html=True)
    st.markdown(f"**{html.escape(str(selected.get('claim', 'Hallazgo')))}**")
    st.caption(f"Fuente: {selected.get('paper_location', 'sin ubicación')}")

with st.container(key="review_layout"):
    left, right = st.columns([1.6, 1], gap="large")
with left:
    st.subheader("Paper original")
    toolbar = st.columns([1, 1, 2])
    if "current_paper" not in st.session_state or st.session_state.current_paper != paper.name:
        st.session_state.current_paper = paper.name
        st.session_state.page_number = 1
    target = claim_page(selected, total_pages) if selected else None
    if toolbar[0].button("◀ Anterior", disabled=st.session_state.page_number <= 1, width="stretch"):
        st.session_state.page_number -= 1
    if toolbar[1].button("Siguiente ▶", disabled=st.session_state.page_number >= total_pages, width="stretch"):
        st.session_state.page_number += 1
    if target and toolbar[2].button(f"Ir a la cita · pág. {target}", width="stretch"):
        st.session_state.page_number = target
    page_number = st.number_input("Página del PDF", min_value=1, max_value=total_pages, key="page_number")
    try:
        preview, locations = page_preview(paper / "paper.pdf", report, int(page_number), selected.get("id") if selected else None)
        st.image(preview, width="stretch")
    except Exception as exc:
        st.error(f"No pude renderizar la página: {exc}")
        locations = []
    if locations:
        partial = [item for item in locations if item["quality"] == "partial_anchor"]
        missing = [item for item in locations if item["quality"] in {"not_found", "not_verified"}]
        st.caption(f"{len(locations)} anotación(es) en esta página. " + (f"{len(partial)} resalta solo un fragmento. " if partial else "") + (f"{len(missing)} sin resaltado localizable." if missing else ""))

with right:
    st.subheader("Evidencia y revisión")
    if selected is None:
        st.info("Selecciona un hallazgo arriba para saltar a su cita y ver el cálculo.")
        st.markdown("**Leyenda:** rojo = discrepancia calculada; azul = verificación parcial; ámbar = no evaluable.")
    else:
        verdict = str(selected.get("verdict", "Cannot be assessed"))
        st.markdown(badge(verdict), unsafe_allow_html=True)
        st.markdown(f"### {html.escape(str(selected.get('claim', 'Hallazgo')))}")
        section("Ubicación", str(selected.get("paper_location", "Sin ubicación")))
        section("Texto del paper", str(selected.get("quote", "Sin cita")))
        if selected.get("citation_verified"):
            st.caption("La cita coincide con el texto extraído del PDF. El resaltado visual puede ser parcial si el PDF codifica las palabras de otra forma.")
        else:
            st.error("La cita propuesta no pudo verificarse contra el PDF.")
        if selected.get("source_provenance") == "paper_transcription":
            st.info("Esta tabla CSV transcribe las cifras del paper. El cálculo comprueba coherencia interna; no reproduce el análisis con datos individuales.")
        if "computed_value" in selected:
            st.markdown("#### Comparación numérica")
            a, b = st.columns(2)
            a.metric("Reportado", selected.get("reported_value"))
            b.metric("Recalculado", f"{selected['computed_value']:.8g}")
            st.caption(f"Diferencia absoluta: {selected.get('absolute_difference'):.8g} · Tolerancia: {selected.get('tolerance')}")
            for source in selected.get("inputs", []):
                st.write(f"• {source.get('value')} — {source.get('location')}")
            if verdict == "Not supported":
                st.error("Posible discrepancia: revisa el denominador, las unidades y el redondeo antes de proponer una corrección al paper.")
            else:
                st.info("Coincide con las cifras publicadas. Esto verifica aritmética de resumen, no reproduce el análisis original.")
        section("Interpretación", str(selected.get("reason", "Sin explicación")))

st.divider()
exports = st.columns([1, 1, 2])
with exports[0]:
    try:
        pdf_bytes = annotated_pdf(paper / "paper.pdf", report)
        st.download_button("Descargar PDF comentado", data=pdf_bytes, file_name=f"{paper.name}_review.pdf", mime="application/pdf", width="stretch")
    except Exception as exc:
        st.warning(f"No pude crear el PDF comentado: {exc}")
with exports[1]:
    st.download_button("Descargar reporte JSON", data=report_path.read_bytes(), file_name=f"{paper.name}_report.json", mime="application/json", width="stretch")
with exports[2]:
    st.caption("El PDF exportado conserva el original y agrega resaltados y notas. Ningún texto del paper se modifica.")
