const $ = (id) => document.getElementById(id);
const state = { papers: [], paper: null, selectedId: null, page: 1, pageData: null, requestId: 0, paperRequestId: 0, focused: false, jobTimer: null, pageTimer: null };
const labels = {
  "Partially supported": ["Verificación parcial", "partial"],
  "Supported": ["Verificado", "supported"],
  "Not supported": ["Posible discrepancia", "discrepancy"],
  "Cannot be assessed": ["Sin evaluar", "unassessed"],
};

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[char]));
}
function formatNumber(value) {
  const number = Number(value);
  return Number.isFinite(number) ? new Intl.NumberFormat("es-ES", { maximumFractionDigits: 3 }).format(number) : "—";
}
function pageOf(finding) {
  const match = String(finding?.paper_location || "").match(/PDF page (\d+)/);
  return match ? Number(match[1]) : null;
}
function slugNumber(paperId) {
  const match = paperId.match(/^(\d+)/);
  return match ? match[1] : "·";
}
async function getJSON(url) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 15000);
  try {
    const response = await fetch(url, { cache: "no-store", signal: controller.signal });
    let data;
    try { data = await response.json(); } catch { throw new Error(`Error HTTP ${response.status}`); }
    if (!response.ok) throw new Error(data.error || `Error HTTP ${response.status}`);
    return data;
  } catch (error) {
    if (error.name === "AbortError") throw new Error("El servidor tardó demasiado en responder. Reintenta o reinicia PaperLens.");
    throw error;
  } finally {
    clearTimeout(timer);
  }
}
let toastTimer;
function toast(message) {
  const el = $("toast");
  el.textContent = message;
  el.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove("show"), 4800);
}
function closeMobileMenu() {
  $("sidebar").classList.remove("open");
  $("mobile-backdrop").classList.remove("show");
  $("menu-toggle").setAttribute("aria-expanded", "false");
}
function renderPaperNav() {
  $("paper-count").textContent = state.papers.length;
  if (!state.papers.length) {
    $("paper-nav").innerHTML = `<p class="nav-empty">Tus documentos aparecerán aquí.</p>`;
    return;
  }
  $("paper-nav").innerHTML = state.papers.map((paper) => `
    <button class="paper-item ${state.paper?.id === paper.id ? "active" : ""}" data-paper="${escapeHtml(paper.id)}" aria-current="${state.paper?.id === paper.id ? "page" : "false"}">
      <span class="paper-index">◫</span>
      <span class="paper-item-content"><span class="paper-item-title">${escapeHtml(paper.title)}</span><span class="paper-item-subtitle">${paper.has_report ? "Revisión disponible" : "Pendiente de revisión"}</span></span>
    </button>`).join("");
}
function renderStats() {
  const claims = state.paper?.report?.claims || [];
  $("stats-grid").hidden = !state.paper?.report;
  $("stat-total").textContent = claims.length;
  $("stat-partial").textContent = claims.filter((item) => item.verdict === "Partially supported" || item.verdict === "Supported").length;
  $("stat-discrepancy").textContent = claims.filter((item) => item.verdict === "Not supported").length;
  $("stat-unassessed").textContent = claims.filter((item) => item.verdict === "Cannot be assessed").length;
  $("finding-count").textContent = claims.length;
}
function renderVerdict() {
  const banner = $("verdict-banner");
  if (!banner) return;
  const report = state.paper?.report;
  const claims = report?.claims || [];
  if (!report || !claims.length) { banner.hidden = true; return; }
  banner.hidden = false;
  const supported = claims.filter((c) => c.verdict === "Partially supported" || c.verdict === "Supported").length;
  const discrepancy = claims.filter((c) => c.verdict === "Not supported").length;
  const unassessed = claims.filter((c) => c.verdict === "Cannot be assessed").length;
  let tone, icon, title, detail;
  if (discrepancy > 0) {
    tone = "warn"; icon = "!";
    title = "Se encontraron discrepancias numéricas";
    detail = `${discrepancy} de ${claims.length} cálculos verificados difieren del valor publicado más allá de la tolerancia. Revisa definiciones y redondeo antes de concluir un error del estudio.`;
  } else if (supported > 0 && unassessed === 0) {
    tone = "ok"; icon = "✓";
    title = "Las cifras verificadas son consistentes";
    detail = `Los ${supported} cálculos verificados coinciden dentro de la tolerancia. Esto confirma la aritmética interna del resumen publicado, no una réplica del análisis original.`;
  } else if (supported > 0) {
    tone = "partial"; icon = "◐";
    title = "Algunas cifras consistentes";
    detail = `${supported} de ${claims.length} cálculos coinciden; ${unassessed} no pudieron evaluarse con la evidencia suministrada.`;
  } else {
    tone = "unknown"; icon = "?";
    title = "No se pudo evaluar de forma independiente";
    detail = "Ningún cálculo pudo verificarse con la evidencia suministrada; el paper queda sin evaluar por esta herramienta.";
  }
  banner.classList.remove("tone-ok", "tone-warn", "tone-partial", "tone-unknown");
  banner.classList.add("tone-" + tone);
  $("verdict-icon").textContent = icon;
  $("verdict-title").textContent = title;
  $("verdict-detail").textContent = detail;
}

function renderHeading() {
  const paper = state.paper;
  $("paper-title").textContent = paper?.title || "Selecciona un paper";
  const provider = paper?.report?.provider === "local" ? "plan verificado localmente" : paper?.report?.provider || "local";
  $("paper-subtitle").textContent = paper ? `${paper.page_count} páginas · ${paper.report ? `Revisión con ${paper.report.claims.length} hallazgos · ${provider}` : "Sin revisión generada"}` : "";
  const available = Boolean(paper?.report);
  $("review-state").classList.toggle("missing", !available);
  $("review-state").innerHTML = `<span class="state-dot"></span> ${available ? "Revisión disponible" : "Revisión pendiente"}`;
  for (const [id, suffix] of [["download-pdf", "annotated.pdf"], ["download-json", "report.json"]]) {
    const element = $(id);
    element.href = available ? `/api/papers/${encodeURIComponent(paper.id)}/downloads/${suffix}` : "#";
    element.setAttribute("aria-disabled", String(!available));
  }
}
function renderFindings() {
  const claims = state.paper?.report?.claims || [];
  if (!claims.length) {
    $("finding-list").innerHTML = `<div class="finding-list-empty">Aún no hay hallazgos para este paper. Genera una revisión para ver las citas y los cálculos.</div>`;
    return;
  }
  $("finding-list").innerHTML = claims.map((finding) => {
    const [label, tone] = labels[finding.verdict] || [finding.verdict, "unassessed"];
    return `<button class="finding-card ${state.selectedId === finding.id ? "active" : ""}" data-finding="${escapeHtml(finding.id)}" aria-pressed="${state.selectedId === finding.id}"><span class="finding-number">${escapeHtml(finding.id)}</span><span class="finding-body"><strong>${escapeHtml(finding.claim)}</strong><small>Pág. ${pageOf(finding) || "—"} · ${escapeHtml(label)}</small></span></button>`;
  }).join("");
}
function renderDetail() {
  const finding = state.paper?.report?.claims?.find((item) => item.id === state.selectedId);
  if (!finding) {
    $("insight-detail").innerHTML = `<div class="detail-empty"><span class="detail-empty-icon">◎</span><h4>Selecciona un hallazgo</h4><p>Explora la cita, el cálculo y el alcance de la evidencia.</p></div>`;
    return;
  }
  const [label, tone] = labels[finding.verdict] || [finding.verdict, "unassessed"];
  const isTranscription = finding.source_provenance === "paper_transcription";
  const interpretation = finding.reproduction_status === "tabular_recalculation"
    ? (finding.check_verdict === "verified" ? "El cálculo indicado se ejecutó sobre las filas de la tabla adjunta y coincide. Esto verifica ese número, no el resto del estudio." : "El cálculo indicado se ejecutó sobre la tabla adjunta y difiere. Revisa filtros, definiciones y redondeo antes de atribuir un error al paper.")
    : isTranscription
    ? "Las cifras publicadas son coherentes entre sí. El CSV transcribe números del paper; esto no reproduce el análisis con datos individuales."
    : finding.verdict === "Not supported"
      ? "El recálculo difiere del valor publicado. Antes de proponer una corrección, hay que revisar definiciones, unidades y redondeo."
      : finding.verdict === "Cannot be assessed"
        ? "La evidencia disponible no permite comprobar esta afirmación."
        : "El recálculo concuerda con el valor publicado dentro de la tolerancia indicada.";
  const trace = finding.analysis ? `<div class="detail-label">PASOS EJECUTADOS</div><ol class="trace-list"><li><strong>Fuente:</strong> ${escapeHtml(finding.analysis.source)} · SHA-256 ${escapeHtml(finding.analysis.sha256)}</li><li><strong>Selección:</strong> ${formatNumber(finding.analysis.rows_selected)} de ${formatNumber(finding.analysis.rows_total)} filas · ${escapeHtml(JSON.stringify(finding.analysis.filters || []))}</li><li><strong>Cálculo:</strong> ${escapeHtml(finding.analysis.operation)}(${escapeHtml(finding.analysis.column || "filas")}) · ${formatNumber(finding.analysis.rows_used)} filas utilizadas</li></ol>` : "";
  const comparison = typeof finding.computed_value === "number" ? `
    <div class="detail-label">COMPARACIÓN NUMÉRICA</div>
    <div class="formula-note">${finding.operation === "percent_of_sum" ? "Fórmula: grupo ÷ suma de los tres grupos × 100" : finding.operation === "sum" ? "Fórmula: suma de los grupos" : `Operación: ${escapeHtml(finding.operation || "cálculo")}`}</div>
    <div class="comparison"><div class="comparison-cell"><span>Publicado</span><strong>${formatNumber(finding.reported_value)}</strong></div><div class="comparison-cell recomputed"><span>Recalculado</span><strong>${formatNumber(finding.computed_value)}</strong></div></div>
    <div class="delta-line">Diferencia: ${formatNumber(finding.absolute_difference)} · Tolerancia: ${formatNumber(finding.tolerance)}</div>
    <div class="detail-label">DATOS USADOS</div>
    <ul class="input-list">${(finding.inputs || []).map((input) => `<li><span class="input-value">${formatNumber(input.value)}</span><span class="input-location">${escapeHtml(input.location)}</span></li>`).join("")}</ul>${trace}` : "";
  $("insight-detail").innerHTML = `
    <div class="detail-header"><span class="status-chip ${tone}">${escapeHtml(label)}</span><span class="detail-page">PDF · pág. ${pageOf(finding) || "—"}</span></div>
    <h4 class="detail-title">${escapeHtml(finding.claim)}</h4>
    <div class="detail-label">CITA DEL PAPER</div>
    <div class="quote-card">“${escapeHtml(finding.quote || "Sin cita verificada")}”</div>
    <div class="detail-label">QUÉ SIGNIFICA</div><div class="source-note">${escapeHtml(interpretation)}</div>
    ${comparison}
    ${!finding.citation_verified ? `<div class="detail-warning">La cita propuesta no coincide con el texto extraído del PDF.</div>` : ""}
    <details class="technical-note"><summary>Nota técnica de la revisión</summary><p>${escapeHtml(finding.reason || "Sin nota adicional.")}</p></details>
    <button class="detail-jump" data-jump="${pageOf(finding) || 1}">Ver cita en el PDF ↗</button>`;
}
function renderPageOverlays() {
  const data = state.pageData;
  if (!data) return;
  const fragments = [];
  for (const annotation of data.annotations) {
    const selected = annotation.id === state.selectedId ? "selected" : "";
    const finding = state.paper?.report?.claims?.find((item) => item.id === annotation.id);
    for (const rect of annotation.rects || []) {
      const left = rect[0] / data.width * 100;
      const top = rect[1] / data.height * 100;
      const width = Math.max((rect[2] - rect[0]) / data.width * 100, 1);
      const height = Math.max((rect[3] - rect[1]) / data.height * 100, 1);
      fragments.push(`<button class="pdf-hotspot ${selected}" style="left:${left}%;top:${top}%;width:${width}%;height:${height}%" data-finding="${escapeHtml(annotation.id)}" aria-label="Ver hallazgo ${escapeHtml(annotation.id)}: ${escapeHtml(finding?.claim || "cita")}" title="Ver hallazgo ${escapeHtml(annotation.id)}"></button>`);
    }
    const anchor = annotation.anchor;
    if (anchor) fragments.push(`<button class="pdf-pin ${selected}" style="left:${anchor[0] / data.width * 100}%;top:${anchor[1] / data.height * 100}%" data-finding="${escapeHtml(annotation.id)}" aria-label="Ver nota ${escapeHtml(annotation.id)}" title="Hallazgo ${escapeHtml(annotation.id)}">${escapeHtml(annotation.id)}</button>`);
  }
  $("pdf-overlays").innerHTML = fragments.join("");
}
function showPageError(message) {
  $("paper-loading-title").textContent = "No se pudo abrir esta página";
  $("paper-loading-detail").textContent = message;
  $("retry-page").hidden = false;
  $("paper-loading").classList.add("error");
  $("paper-loading").classList.remove("hidden");
}
async function loadPage(number) {
  if (!state.paper) return;
  const requestId = ++state.requestId;
  clearTimeout(state.pageTimer);
  const total = state.paper.page_count;
  state.page = Math.max(1, Math.min(Number(number) || 1, total));
  $("page-input").value = state.page;
  $("page-total").textContent = total;
  $("prev-page").disabled = state.page === 1;
  $("next-page").disabled = state.page === total;
  $("paper-loading").classList.remove("hidden");
  $("paper-loading").classList.remove("error");
  $("paper-loading-title").textContent = "Enfocando el paper…";
  $("paper-loading-detail").textContent = "Localizando la evidencia.";
  $("retry-page").hidden = true;
  $("paper-image-wrap").classList.remove("loaded");
  try {
    const data = await getJSON(`/api/papers/${encodeURIComponent(state.paper.id)}/pages/${state.page}`);
    if (requestId !== state.requestId) return;
    state.pageData = data;
    $("annotation-count").textContent = `${data.annotations.length} ${data.annotations.length === 1 ? "anotación" : "anotaciones"}`;
    const img = $("paper-image");
    img.alt = `Página ${state.page} de ${total} del paper original, con ${data.annotations.length} anotaciones`;
    let settled = false;
    img.onload = () => {
      if (requestId !== state.requestId || settled) return;
      settled = true;
      clearTimeout(state.pageTimer);
      renderPageOverlays();
      $("paper-image-wrap").classList.add("loaded");
      $("paper-loading").classList.add("hidden");
    };
    img.onerror = () => {
      if (requestId !== state.requestId || settled) return;
      settled = true;
      clearTimeout(state.pageTimer);
      showPageError("La imagen del PDF no se pudo cargar. Comprueba el archivo y reintenta.");
    };
    state.pageTimer = setTimeout(() => {
      if (requestId !== state.requestId || settled) return;
      settled = true;
      showPageError("El servidor tardó demasiado en generar la vista. Reintenta.");
    }, 30000);
    img.src = `${data.image_url}?selected=${encodeURIComponent(state.selectedId ?? "")}&v=${requestId}`;
    $("paper-stage").scrollTop = 0;
  } catch (error) {
    if (requestId === state.requestId) {
      showPageError(error.message);
    }
  }
}
async function selectFinding(id, jump = true) {
  const finding = state.paper?.report?.claims?.find((item) => item.id === Number(id));
  if (!finding) return;
  state.selectedId = finding.id;
  renderFindings();
  renderDetail();
  const target = pageOf(finding);
  await loadPage(jump && target ? target : state.page);
  if (window.innerWidth < 1080) $("workspace").scrollIntoView({ behavior: "smooth", block: "start" });
}
async function selectPaper(id) {
  const selected = state.papers.find((paper) => paper.id === id);
  if (!selected) return;
  const paperRequestId = ++state.paperRequestId;
  ++state.requestId;
  closeMobileMenu();
  state.paper = { ...selected, report: null, page_count: 0 };
  state.selectedId = null;
  state.pageData = null;
  renderPaperNav();
  $("paper-title").textContent = "Cargando paper…";
  try {
    const paper = await getJSON(`/api/papers/${encodeURIComponent(id)}`);
    if (paperRequestId !== state.paperRequestId) return;
    state.paper = paper;
    $("run-review").disabled = false;
    $("paper-heading").hidden = false;
    $("workspace").hidden = false;
    state.selectedId = state.paper.report?.claims[0]?.id ?? null;
    state.page = pageOf(state.paper.report?.claims[0]) || 1;
    renderPaperNav(); renderHeading(); renderStats(); renderVerdict(); renderFindings(); renderDetail();
    await loadPage(state.page);
  } catch (error) {
    if (paperRequestId !== state.paperRequestId) return;
    renderHeading(); renderStats(); renderVerdict(); renderFindings(); renderDetail();
    toast(error.message);
  }
}
async function refreshPapers(selectedId) {
  const data = await getJSON("/api/papers");
  state.papers = data.papers;
  renderPaperNav();
  if (selectedId && state.papers.some((paper) => paper.id === selectedId)) await selectPaper(selectedId);
}
function setJobStatus(message, tone = "") {
  const element = $("job-status");
  element.textContent = message;
  $("job-feedback").dataset.tone = tone;
  $("progress-track").setAttribute("aria-valuetext", message);
}
function showProgress(stage, done = 0, total = 0) {
  const track = $("progress-track");
  const fill = $("progress-fill");
  track.hidden = stage === "idle" || stage === "failed";
  fill.className = `progress-fill ${stage === "checking" && total ? "determinate" : stage === "completed" ? "completed" : "indeterminate"}`;
  fill.style.width = stage === "checking" && total ? `${Math.max(5, Math.round(done / total * 100))}%` : stage === "completed" ? "100%" : "";
  if (stage === "checking" && total) track.setAttribute("aria-valuenow", String(Math.round(done / total * 100)));
  else if (stage === "completed") track.setAttribute("aria-valuenow", "100");
  else track.removeAttribute("aria-valuenow");
  $("progress-count").textContent = stage === "checking" && total ? `${done} de ${total} afirmaciones` : "";
}
async function pollJob(id, paperId) {
  try {
    const job = await getJSON(`/api/jobs/${encodeURIComponent(id)}`);
    if (job.status === "completed") {
      $("run-review").disabled = false;
      setJobStatus("Revisión terminada.", "completed");
      showProgress("completed");
      await refreshPapers(paperId);
    } else if (job.status === "failed") {
      $("run-review").disabled = false;
      setJobStatus(`La revisión falló: ${job.error}`, "failed");
      showProgress("failed");
    } else {
      const steps = { queued: "Preparando revisión…", reading: "Leyendo el PDF y los datos…", planning: "La IA está identificando afirmaciones…", checking: "Comprobando citas y cálculos…", saving: "Guardando el informe…" };
      setJobStatus(steps[job.stage] || "Analizando…", "running");
      showProgress(job.stage, job.done, job.total);
      state.jobTimer = setTimeout(() => pollJob(id, paperId), 1000);
    }
  } catch (error) {
    $("run-review").disabled = false;
    setJobStatus(error.message, "failed");
    showProgress("failed");
  }
}
async function uploadFiles(files) {
  if (!files.length) return;
  const form = new FormData();
  files.forEach((file) => form.append("files", file));
  $("paper-files").disabled = true;
  $("run-review").disabled = true;
  $("drop-title").textContent = files.map((file) => file.name).join(" · ");
  setJobStatus("Cargando y validando el documento…", "running");
  showProgress("uploading");
  try {
    const response = await fetch("/api/uploads", { method: "POST", body: form });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || `Error HTTP ${response.status}`);
    await refreshPapers(data.id);
    setJobStatus("Documento listo. Introduce tu clave y pulsa Analizar.", "completed");
    showProgress("idle");
    $("paper-files").value = "";
    $("drop-title").textContent = "Elegir PDF o arrastrar aquí";
  } catch (error) {
    setJobStatus(error.message, "failed");
    showProgress("failed");
    $("run-review").disabled = !state.paper;
  } finally {
    $("paper-files").disabled = false;
  }
}
function connectEvents() {
  $("paper-files").addEventListener("change", (event) => uploadFiles([...event.target.files]));
  const drop = $("drop-zone");
  for (const name of ["dragenter", "dragover"]) drop.addEventListener(name, (event) => { event.preventDefault(); drop.classList.add("dragging"); });
  for (const name of ["dragleave", "drop"]) drop.addEventListener(name, (event) => { event.preventDefault(); drop.classList.remove("dragging"); });
  drop.addEventListener("drop", (event) => { if (!$("paper-files").disabled) uploadFiles([...event.dataTransfer.files]); });
  $("run-review").addEventListener("click", async () => {
    if (!state.paper) return setJobStatus("Selecciona un paper primero.", "failed");
    const paperId = state.paper.id;
    $("run-review").disabled = true;
    setJobStatus("Iniciando revisión…", "running");
    showProgress("queued");
    try {
      const apiKey = $("api-key-input").value.trim();
      const response = await fetch(`/api/papers/${encodeURIComponent(paperId)}/reviews`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ provider: $("provider-select").value, max_claims: 12, api_key: apiKey || null }) });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || `Error HTTP ${response.status}`);
      $("api-key-input").value = "";
      await pollJob(data.id, paperId);
    } catch (error) { $("run-review").disabled = false; setJobStatus(error.message, "failed"); showProgress("failed"); }
  });
  $("paper-nav").addEventListener("click", (event) => {
    const button = event.target.closest("[data-paper]");
    if (button) selectPaper(button.dataset.paper);
  });
  for (const id of ["finding-list", "pdf-overlays"]) {
    $(id).addEventListener("click", (event) => {
      const button = event.target.closest("[data-finding]");
      if (button) selectFinding(button.dataset.finding, id !== "pdf-overlays");
    });
  }
  $("insight-detail").addEventListener("click", (event) => {
    const button = event.target.closest("[data-jump]");
    if (button) { loadPage(Number(button.dataset.jump)); $("workspace").scrollIntoView({ behavior: "smooth" }); }
  });
  $("prev-page").addEventListener("click", () => loadPage(state.page - 1));
  $("next-page").addEventListener("click", () => loadPage(state.page + 1));
  $("page-input").addEventListener("change", (event) => loadPage(event.target.value));
  $("retry-page").addEventListener("click", () => loadPage(state.page));
  $("focus-toggle").addEventListener("click", () => {
    state.focused = !state.focused;
    $("workspace").classList.toggle("focused", state.focused);
    $("focus-toggle").textContent = state.focused ? "⤡" : "⤢";
    $("focus-toggle").setAttribute("aria-label", state.focused ? "Cerrar visor ampliado" : "Ampliar visor");
  });
  $("menu-toggle").addEventListener("click", () => {
    const open = $("sidebar").classList.toggle("open");
    $("mobile-backdrop").classList.toggle("show", open);
    $("menu-toggle").setAttribute("aria-expanded", String(open));
  });
  $("mobile-backdrop").addEventListener("click", closeMobileMenu);
  for (const id of ["download-pdf", "download-json"]) {
    $(id).addEventListener("click", (event) => { if (event.currentTarget.getAttribute("aria-disabled") === "true") event.preventDefault(); });
  }
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") closeMobileMenu();
    if (event.target.matches("input,textarea,select")) return;
    if (event.key === "ArrowLeft") loadPage(state.page - 1);
    if (event.key === "ArrowRight") loadPage(state.page + 1);
  });
}
async function boot() {
  try {
    connectEvents();
    const data = await getJSON("/api/papers");
    state.papers = data.papers;
    renderPaperNav();
    if (state.papers.length) await selectPaper(state.papers[0].id);
    else { setJobStatus("Sube un PDF para comenzar."); $("paper-loading").classList.add("hidden"); }
  } catch (error) {
    setJobStatus(error.message, "failed");
    $("paper-loading").classList.add("hidden");
    toast(error.message);
  } finally {
    window.paperlensReady = true;
  }
}
boot();
