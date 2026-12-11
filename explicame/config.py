"""Rutas del motor externo. El motor NO se copia ni se modifica: se invoca por ruta."""
import os
from pathlib import Path

ENGINE_DIR = Path(os.environ.get("EXPLICAME_ENGINE", Path.home() / ".codex" / "skills" / "videos-explicativos-claude"))
ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = Path(__file__).resolve().parent / "templates" / "escena-proyectil.html"
