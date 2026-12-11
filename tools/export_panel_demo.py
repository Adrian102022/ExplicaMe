"""Genera panel/demo-job.js desde la salida REAL del motor (jobs/<job>), para que la demo no invente números."""
import json, sys, pathlib
job = pathlib.Path(sys.argv[1]); out = pathlib.Path(__file__).resolve().parent.parent / "panel" / "demo-job.js"
sol = json.loads((job / "solution.json").read_text("utf-8")); prob = json.loads((job / "problem.json").read_text("utf-8"))
status = "rendered" if (job / "resultados" / "video-final.mp4").exists() else "voice_pending"
r = sol["results"]
demo = {"id": "demo-proyectil", "problem": prob["text"], "status": status,
        "detail": "Demo con datos del motor local. MP4 de ENSAYO (voz SAPI): falta voz ElevenLabs para publicar.",
        "results": {k: r[k] for k in ("vx", "vy0", "t_apex", "h_max", "t_flight", "range")},
        "steps": [{k: s[k] for k in ("id", "title", "formula", "substitution", "value", "unit")} for s in sol["steps"]],
        "script": (job / "voz.txt").read_text("utf-8"), "history": ["Demo cargada"]}
out.write_text("export const DEMO = " + json.dumps(demo, ensure_ascii=False, indent=1) + ";\n", "utf-8")
print("ok", out)
