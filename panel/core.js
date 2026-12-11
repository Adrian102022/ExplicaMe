// Servicio puro del panel (sin DOM): valida entradas MCP y guarda trabajos en deska.storage (o en memoria en pruebas).
export const KEY = "explicame.jobs.v1";
export const STATUSES = ["received", "solved", "scripted", "voice_pending", "voice_ready", "rendering", "rendered", "failed"];
export const MIN_WORDS = 90, MAX_WORDS = 120;

export class MemoryStore {
  constructor() { this.m = new Map(); }
  async get(k) { return this.m.get(k); }
  async set(k, v) { this.m.set(k, structuredClone(v)); }
}

export const countWords = (t) => (t.match(/[\p{L}\p{N}]+/gu) || []).length;
const isStr = (v, max) => typeof v === "string" && v.trim().length > 0 && v.length <= max;
const isNum = (v) => typeof v === "number" && Number.isFinite(v) && v >= 0;
const bad = (e) => Object.assign(new Error(e), { code: e });
const exact = (o, keys, optional = []) => o && typeof o === "object" && !Array.isArray(o)
  && Object.keys(o).every((k) => keys.includes(k) || optional.includes(k)) && keys.every((k) => k in o);

export function createService(storage) {
  const read = async () => (await storage.get(KEY)) || [];
  const find = (all, id) => { const j = all.find((x) => x.id === id); if (!j) throw bad("not_found"); return j; };
  const stamp = (j, msg) => { j.history.push(msg); j.history = j.history.slice(-30); };
  return {
    async jobs() { return read(); },
    async put(job) { const all = await read(); const i = all.findIndex((x) => x.id === job.id); if (i >= 0) all[i] = job; else all.push(job); await storage.set(KEY, all); },
    async run(action, input) {
      if (!input || typeof input !== "object" || Array.isArray(input)) throw bad("invalid");
      const all = await read();
      switch (action) {
        case "submit_problem": {
          if (!exact(input, ["job_id", "problem_text"]) || !isStr(input.job_id, 80) || !isStr(input.problem_text, 2000)) throw bad("invalid");
          if (!all.some((j) => j.id === input.job_id)) {
            all.push({ id: input.job_id, problem: input.problem_text.trim(), status: "received", detail: "", results: null, steps: [], script: "", history: ["Problema recibido"] });
            await storage.set(KEY, all);
          }
          return { ok: true, revision: String(all.length) };
        }
        case "get_pending_job": {
          if (!exact(input, [], ["include_all"])) throw bad("invalid");
          const j = all.find((x) => x.status === "received");
          return j ? { found: true, job_id: j.id, status: j.status, problem_text: j.problem } : { found: false };
        }
        case "save_solution": {
          if (!exact(input, ["job_id", "results", "steps"]) || !isStr(input.job_id, 80)) throw bad("invalid");
          const r = input.results, keys = ["vx", "vy0", "t_apex", "h_max", "t_flight", "range"];
          if (!exact(r, keys) || !keys.every((k) => isNum(r[k]))) throw bad("invalid");
          if (!Array.isArray(input.steps) || input.steps.length > 12) throw bad("invalid");
          const sk = ["id", "title", "formula", "substitution", "value", "unit"];
          for (const s of input.steps) if (!exact(s, sk) || !isNum(s.value) || !["id", "title", "formula", "substitution", "unit"].every((k) => isStr(s[k], 160))) throw bad("invalid");
          const j = find(all, input.job_id);
          j.results = r; j.steps = input.steps; if (j.status === "received") j.status = "solved";
          stamp(j, "Solución guardada"); await storage.set(KEY, all);
          return { ok: true, revision: String(j.history.length) };
        }
        case "save_script": {
          if (!exact(input, ["job_id", "script_text"]) || !isStr(input.job_id, 80) || !isStr(input.script_text, 1500)) throw bad("invalid");
          const n = countWords(input.script_text);
          if (n < MIN_WORDS || n > MAX_WORDS) throw bad("invalid");   // regla pedagógica: 90–120 palabras
          const j = find(all, input.job_id);
          j.script = input.script_text.trim(); if (["received", "solved"].includes(j.status)) j.status = "scripted";
          stamp(j, `Guion guardado (${n} palabras)`); await storage.set(KEY, all);
          return { ok: true, revision: String(j.history.length) };
        }
        case "set_video_status": {
          if (!exact(input, ["job_id", "status"], ["detail"]) || !STATUSES.includes(input.status) || !isStr(input.job_id, 80)) throw bad("invalid");
          if ("detail" in input && (typeof input.detail !== "string" || input.detail.length > 300)) throw bad("invalid");
          const j = find(all, input.job_id);
          j.status = input.status; j.detail = input.detail || ""; stamp(j, `Estado: ${input.status}`); await storage.set(KEY, all);
          return { ok: true, revision: String(j.history.length) };
        }
        case "get_job": {
          if (!exact(input, ["job_id"]) || !isStr(input.job_id, 80)) throw bad("invalid");
          const j = all.find((x) => x.id === input.job_id);
          if (!j) return { found: false };
          return { found: true, job_id: j.id, status: j.status, detail: j.detail, script_words: countWords(j.script), script_text: j.script, step_count: j.steps.length };
        }
        default: throw bad("invalid");
      }
    },
  };
}
// Forma exigida para respuestas de acciones write: solo { ok, revision?, error? }
export const writeError = (e) => ({ ok: false, error: e.code === "not_found" ? "not_found" : e.code === "invalid" ? "invalid" : "failed" });
export const WRITE_ACTIONS = ["submit_problem", "save_solution", "save_script", "set_video_status"];
