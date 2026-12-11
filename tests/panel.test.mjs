import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createService, MemoryStore, writeError, countWords } from "../panel/core.js";

const manifest = JSON.parse(readFileSync(new URL("../panel/panel.json", import.meta.url)));
const script = readFileSync(new URL("../jobs/proyectil-demo/voz.txt", import.meta.url), "utf8");

test("panel.json cumple las reglas documentadas de deska.dev", () => {
  assert.equal(manifest.schema, 1);
  assert.match(manifest.id, /^[a-z0-9][a-z0-9-]{1,38}[a-z0-9]$/);
  assert.ok(!/^(dev-|deska-)/.test(manifest.id)); assert.ok(manifest.name.length <= 40 && !/dex|^deska/i.test(manifest.name));
  assert.match(manifest.version, /^\d+\.\d+\.\d+$/); assert.ok(manifest.description.length <= 140 && manifest.author.length <= 40);
  assert.deepEqual(manifest.permissions, ["agent"]); assert.ok(manifest.sdk >= 8);
  assert.equal(manifest.network, undefined); assert.equal(manifest.embeds, undefined);          // agent excluye network/embeds
  const a = manifest.agent.actions; assert.ok(a.length >= 1 && a.length <= 16);
  const names = new Set();
  for (const x of a) {
    assert.match(x.name, /^[a-z][a-z0-9_]{0,39}$/); assert.ok(!names.has(x.name)); names.add(x.name);
    assert.ok(x.description.length >= 1 && x.description.length <= 300); assert.ok(["read", "write"].includes(x.kind));
    assert.equal(x.input.type, "object"); assert.equal(x.input.additionalProperties, false);
    assert.equal("output" in x, x.kind === "read", `${x.name}: output obligatorio en read, prohibido en write`);
  }
  const walk = (s, depth = 1) => {
    assert.ok(depth <= 4, "profundidad máxima 4");
    for (const bad of ["$ref", "oneOf", "minLength", "pattern"]) assert.ok(!(bad in s), bad);
    if (s.type === "string") assert.ok(s.maxLength >= 1 && s.maxLength <= 4000);
    if (s.type === "array") { assert.ok(s.maxItems >= 1 && s.maxItems <= 100); walk(s.items, depth + 1); }
    if (s.type === "object") for (const p of Object.values(s.properties || {})) walk(p, depth + 1);
  };
  a.forEach((x) => { walk(x.input); if (x.output) walk(x.output); });
});

const svc = () => createService(new MemoryStore());
const sol = { job_id: "j1", results: { vx: 15.32, vy0: 12.86, t_apex: 1.31, h_max: 8.43, t_flight: 2.62, range: 40.2 },
  steps: [{ id: "vx", title: "Horizontal", formula: "vx=v0cos", substitution: "20cos40", value: 15.32, unit: "m/s" }] };

test("flujo completo problema → solución → guion → estado", async () => {
  const s = svc();
  assert.deepEqual(await s.run("submit_problem", { job_id: "j1", problem_text: "Un balón…" }), { ok: true, revision: "1" });
  assert.deepEqual(await s.run("get_pending_job", {}), { found: true, job_id: "j1", status: "received", problem_text: "Un balón…" });
  assert.equal((await s.run("save_solution", sol)).ok, true);
  assert.equal((await s.run("get_pending_job", {})).found, false);
  assert.equal(countWords(script) >= 90 && countWords(script) <= 120, true);
  assert.equal((await s.run("save_script", { job_id: "j1", script_text: script })).ok, true);
  await s.run("set_video_status", { job_id: "j1", status: "voice_pending", detail: "Falta ElevenLabs" });
  const g = await s.run("get_job", { job_id: "j1" });
  assert.equal(g.status, "voice_pending"); assert.equal(g.step_count, 1); assert.ok(g.script_words >= 90);
});

test("validación: rechaza entradas inválidas y guion fuera de rango", async () => {
  const s = svc(); await s.run("submit_problem", { job_id: "j1", problem_text: "x" });
  for (const [a, i] of [["submit_problem", { job_id: "", problem_text: "x" }], ["submit_problem", { job_id: "a", problem_text: "x", extra: 1 }],
    ["save_script", { job_id: "j1", script_text: "demasiado corto" }], ["set_video_status", { job_id: "j1", status: "magia" }],
    ["save_solution", { ...sol, results: { ...sol.results, vx: -1 } }], ["nope", {}]])
    await assert.rejects(s.run(a, i), { code: "invalid" });
  await assert.rejects(s.run("save_script", { job_id: "zz", script_text: script }), { code: "not_found" });
  assert.deepEqual(writeError(Object.assign(new Error(), { code: "not_found" })), { ok: false, error: "not_found" });
});

test("submit_problem es idempotente", async () => {
  const s = svc(); await s.run("submit_problem", { job_id: "j1", problem_text: "a" }); await s.run("submit_problem", { job_id: "j1", problem_text: "b" });
  assert.equal((await s.jobs()).length, 1);
});
