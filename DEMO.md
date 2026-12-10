# Guía para grabar la demo (PaperLens)

Esta guía te lleva paso a paso para grabar el video de demostración. Duración sugerida: **3–5 minutos**.

## 1. Antes de grabar (preparación)

1. Abre una terminal en la carpeta del repositorio.
2. Crea y activa el entorno, e instala las dependencias (una sola vez):
   ```bash
   python -m venv .venv
   # Windows: .venv\Scripts\activate   (o usa el lanzador py)
   python -m pip install -r requirements.txt
   ```
3. Define tu clave de API **solo en esa terminal**. No la escribas en un archivo ni la dejes visible:
   ```powershell
   $env:GEMINI_API_KEY="***"
   ```
   > Consejo: usa una ventana de terminal limpia y sin historial visible para que no se capture ninguna clave.
4. Ten a mano un PDF de prueba (cualquier paper). Si quieres mostrar "fuentes adicionales", prepara una carpeta con un CSV/Excel o un ZIP que incluya `paper.pdf` + materiales.

## 2. Opción A — Demo por consola (rápida y fiable)

1. Muestra la estructura del repo (`ls` o `dir`).
2. Corre la revisión de un paper:
   ```bash
   python review_agent.py --provider gemini --input "AI_Robotix_Hackathon_Papers/01_Meigs_2008_Type_2_Diabetes" --output outputs
   ```
3. Abre `outputs/<paper>/dossier.md` y ensenña la sección **Final verdict** y las tablas de evidencia.
4. Ensenna `outputs/collection_summary.md` (estado de cada paper).

> Para un arranque sin coste ni clave, usa el plan local:
> ```bash
> python review_agent.py --input "AI_Robotix_Hackathon_Papers/01_Meigs_2008_Type_2_Diabetes" --output outputs --plan "audits/01_Meigs_2008_Type_2_Diabetes.json"
> ```

## 3. Opción B — Demo web (más visual)

1. Levanta el servidor:
   ```bash
   python paperlens_server.py
   ```
2. Abre `http://localhost:8502`.
3. Sube un PDF (y opcionalmente CSV/Excel/texto/código, o un ZIP con `paper.pdf` + materiales).
4. Elige proveedor (Gemini / OpenAI / Anthropic), pega la clave si hace falta, pulsa **Analizar**.
5. Ensenna la barra de progreso real, el PDF con resaltados clicables, los valores *reportado vs recalculado*, la traza de ejecución, y descarga **PDF comentado**.

## 4. Guion sugerido (lo que dices)

- «PaperLens revisa un paper científico y muestra cada afirmación con su cita exacta, la página del PDF y el cálculo que ejecutó.»
- «Verifica la cita contra la página real y solo recalcula lo que puede reproducir con los archivos adjuntos.»
- «Un número que coincide verifica ese cálculo concreto; no reproduce todo el estudio.»
- «Funciona con cualquier paper y puedes adjuntar fuentes adicionales.»

## 5. Checklist final

- [ ] Dependencias instaladas y entorno activado.
- [ ] Clave definida solo en la terminal (no visible en el video).
- [ ] PDF de prueba listo.
- [ ] `outputs/` se genera sin errores.
- [ ] La sección **Final verdict** aparece en el dossier.
- [ ] El banner del veredicto aparece en la interfaz web (si haces la demo web).