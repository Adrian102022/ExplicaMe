"""CLI: python -m explicame prepare|voice|check|render ..."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .config import ENGINE_DIR, TEMPLATE
from .problem import parse_problem, ProblemParseError
from .script import build_script
from .solver import solve
from .video_input import build_job

DEMO_PROBLEM = ("Un balón se lanza desde el suelo con una velocidad de 20 m/s y un ángulo de 40° sobre la horizontal. "
                "Calcula el tiempo de vuelo, la altura máxima y el alcance. Usa g = 9,8 m/s².")


def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    ap = argparse.ArgumentParser(prog="explicame")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prepare", help="problema -> solución -> guion -> carpeta de entrada del vídeo")
    p.add_argument("--problem", default=DEMO_PROBLEM)
    p.add_argument("--out", required=True)
    for name in ("voice", "check", "sheet", "render"):
        q = sub.add_parser(name)
        q.add_argument("job")
        if name == "render":
            q.add_argument("--final", action="store_true")
            q.add_argument("--hilos", default="1", help="páginas de Chrome en paralelo; a 1080x1920 con NVENC, 2+ hilos o --mb 3 colgaron o truncaron el render")
    a = ap.parse_args(argv)

    if a.cmd == "prepare":
        try:
            prob = parse_problem(a.problem)
            sol = solve(prob)
            scr = build_script(sol)
        except (ProblemParseError, ValueError) as e:
            print(f"✗ {e}", file=sys.stderr)
            return 2
        job = build_job(Path(a.out), a.problem, sol, scr, TEMPLATE)
        print(json.dumps({"inputs": sol["inputs"], "results": sol["results"], "script_words": scr["words"],
                          "est_seconds": scr["est_seconds"], "status": job["status"]}, ensure_ascii=False, indent=2))
        return 0
    from . import render, voice_rehearsal
    if not ENGINE_DIR.exists():
        print(f"✗ No existe el motor en {ENGINE_DIR} (define EXPLICAME_ENGINE).", file=sys.stderr)
        return 2
    if a.cmd == "voice":
        print(json.dumps(voice_rehearsal.synthesize(Path(a.job)), indent=2))
        return 0
    if a.cmd == "check":
        return render.run(Path(a.job), "comprobar")
    if a.cmd == "sheet":
        dur = json.loads((Path(a.job) / "voz" / "timeline.json").read_text("utf-8"))["dur"]
        print(render.contact_sheet(Path(a.job), [0.0, 0.4, 1.0, 2.0] + [round(dur * (i + 0.5) / 14, 2) for i in range(14)]))
        return 0
    return render.run(Path(a.job), "video", "--hilos", a.hilos, *(["--calidad", "final", "--mb", "1"] if a.final else []))


if __name__ == "__main__":
    sys.exit(main())
