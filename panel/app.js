import { createService, MemoryStore, writeError, WRITE_ACTIONS, countWords, MIN_WORDS, MAX_WORDS } from "./core.js";
import { DEMO } from "./demo-job.js";

const deska = window.deska || null;
const service = createService(deska?.storage || new MemoryStore());   // fuera de Deska: memoria (vista previa)
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmt = (n) => String(n).replace(".", ",");
let current = null;

const STATUS_TXT = { received: ["recibido", "warn"], solved: ["resuelto", "warn"], scripted: ["guion listo", "warn"], voice_pending: ["falta voz", "warn"],
  voice_ready: ["voz lista", "warn"], rendering: ["renderizando", "warn"], rendered: ["MP4 listo", "ok"], failed: ["error", "bad"] };
const FLOW = [["received", "Problema recibido"], ["solved", "Solución calculada"], ["scripted", "Guion de 90–120 palabras"],
  ["voice_ready", "Voz con tiempos por palabra"], ["rendered", "MP4 1080×1920"]];
const RANK = { received: 0, solved: 1, scripted: 2, voice_pending: 2, voice_ready: 3, rendering: 3, rendered: 4, failed: -1 };

async function render() {
  const jobs = await service.jobs();
  const j = jobs.find((x) => x.id === current) || jobs[jobs.length - 1];
  current = j?.id || null;
  const [txt, cls] = (j && STATUS_TXT[j.status]) || ["sin trabajo", ""];
  $("#chip").textContent = txt; $("#chip").className = "chip " + cls;
  if (!j) { for (const id of ["sol", "gui", "vid"]) $("#" + id).innerHTML = '<p class="empty">Aún no hay problema. Envía uno en la pestaña ①.</p>'; return; }
  const r = j.results;
  $("#sol").innerHTML = r ? `<div class="big"><div><strong>${fmt(r.t_flight)} s</strong><span>tiempo de vuelo</span></div><div><strong>${fmt(r.h_max)} m</strong><span>altura máxima</span></div><div><strong>${fmt(r.range)} m</strong><span>alcance</span></div></div>`
    + j.steps.map((s) => `<div class="card"><span class="val">${fmt(s.value)} ${esc(s.unit)}</span><b>${esc(s.title)}</b><code>${esc(s.formula)}</code><code>${esc(s.substitution)}</code></div>`).join("")
    : '<p class="empty">Esperando la solución del motor local.</p>';
  const n = countWords(j.script), okN = n >= MIN_WORDS && n <= MAX_WORDS;
  $("#gui").innerHTML = j.script ? `<div class="script">${esc(j.script)}</div><p class="meter"><b class="${okN ? "okc" : "badc"}">${n} palabras</b> · objetivo ${MIN_WORDS}–${MAX_WORDS} · ≈ ${(n / 2.7).toFixed(0)} s de voz</p>`
    : '<p class="empty">El guion aparece cuando el motor lo guarda.</p>';
  const rank = RANK[j.status];
  $("#vid").innerHTML = `<ul class="steps">${FLOW.map(([k, t]) => `<li class="${RANK[k] <= rank ? "done" : RANK[k] === rank + 1 ? "now" : ""}"><span class="dot"></span><div>${t}</div></li>`).join("")}</ul>`
    + (j.detail ? `<div class="card"><b>Nota</b>${esc(j.detail)}</div>` : "")
    + `<p class="hint">Voz y render ocurren fuera del panel (motor local). La voz publicable requiere ElevenLabs: paso humano.<span class="sim">demo</span></p>`;
}

function tab(v) {
  document.querySelectorAll(".view").forEach((e) => e.classList.toggle("on", e.id === "v-" + v));
  document.querySelectorAll("#tabs button").forEach((b) => b.classList.toggle("on", b.dataset.v === v));
}
document.querySelectorAll("#tabs button").forEach((b) => (b.onclick = () => tab(b.dataset.v)));
$("#send").onclick = async () => {
  const text = $("#ptxt").value.trim(); if (!text) return;
  current = "job-" + Date.now().toString(36);
  await service.run("submit_problem", { job_id: current, problem_text: text });
  $("#ptxt").value = ""; await render(); tab("solucion");
};
$("#demo").onclick = async () => {
  current = DEMO.id; await service.put(DEMO); await render(); tab("solucion");
};

if (deska) {
  // El listener va antes de ready(): las llamadas MCP traen 30 s de plazo.
  deska.on("agent.action", async ({ callId, action, input }) => {
    let result;
    try { result = await service.run(action, input); }
    catch (e) { result = WRITE_ACTIONS.includes(action) ? writeError(e) : { found: false }; }
    try { await deska.agent.respond(callId, result); } catch { /* invalid_args/timeout: Deska ya informó al agente */ }
    render();
  });
  deska.ready().then(() => { if (deska.place !== "connector") render(); });
} else { render(); }
