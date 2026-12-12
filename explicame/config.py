"""Rutas del motor audiovisual y almacenamiento persistente."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = Path(__file__).resolve().parent / "templates" / "escena-proyectil.html"


def _resolve_engine_dir() -> Path:
    if custom := os.getenv("EXPLICAME_ENGINE", "").strip():
        return Path(custom)
    bundled = ROOT / "engine"
    if (bundled / "scripts" / "render.mjs").is_file():
        return bundled
    return Path.home() / ".codex" / "skills" / "videos-explicativos-claude"


def default_data_dir() -> Path:
    if custom := os.getenv("EXPLICAME_DATA", "").strip():
        return Path(custom)
    render_disk = Path("/var/data")
    if os.getenv("RENDER") and render_disk.is_dir() and os.access(render_disk, os.W_OK):
        return render_disk / "explicame"
    return ROOT / ".data"


ENGINE_DIR = _resolve_engine_dir()
