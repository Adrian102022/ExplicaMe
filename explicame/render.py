"""Invoca el motor externo (node render.mjs). No se pagan servicios: Chrome local + ffmpeg."""
from __future__ import annotations

import subprocess
from pathlib import Path

from .config import ENGINE_DIR


def engine_cmd(job: Path, *args: str) -> list[str]:
    return ["node", str(ENGINE_DIR / "scripts" / "render.mjs"), str(Path(job).resolve()), *args]


def run(job: Path, *args: str) -> int:
    return subprocess.run(engine_cmd(job, *args)).returncode


def contact_sheet(job: Path, times: list[float], out_name: str = "hoja.jpg") -> Path:
    """Sustituto de `render.mjs hoja`: en Windows su drawtext falla en silencio (sin fuente) y no deja hoja.jpg.
    Usa el modo `frame` del motor y mosaico con ffmpeg, sin drawtext."""
    import tempfile
    job = Path(job).resolve()
    res = job / "resultados"
    res.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as d:
        for i, t in enumerate(times):
            if run(job, "frame", f"{t:.2f}", str(Path(d) / f"{i:02d}.png")) != 0:
                raise RuntimeError(f"falló el fotograma t={t}")
        out = res / out_name
        cols = 6
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(Path(d) / "%02d.png"), "-vf",
                        f"scale=270:480,tile={cols}x{-(-len(times) // cols)}", "-frames:v", "1", str(out)], check=True)
    return out
