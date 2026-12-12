import shutil
import subprocess
import warnings
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException
from PIL import Image
from starlette.datastructures import UploadFile

from backend.services.openrouter import media_environment

VIDEO = {".mp4", ".mov"}
IMAGES = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".webp": "WEBP"}
DOCUMENTS = {".pdf", ".txt"}
MIB = 1024 * 1024
VIDEO_LIMIT = 50 * MIB
MATERIAL_LIMIT = 10 * MIB
REQUEST_LIMIT = VIDEO_LIMIT + 3 * MATERIAL_LIMIT + MIB


def valid_content(path, ext):
    try:
        if ext in IMAGES:
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                with Image.open(path, formats=[IMAGES[ext]]) as image:
                    image.verify()
            return True
        if ext == ".pdf":
            with path.open("rb") as pdf:
                if not pdf.read(8).startswith(b"%PDF-"):
                    return False
                pdf.seek(max(0, path.stat().st_size - 2048))
                return pdf.read().rstrip().endswith(b"%%EOF")
        if ext == ".txt":
            value = path.read_text("utf-8-sig")
            return bool(value.strip()) and "\0" not in value
        with path.open("rb") as video:
            if video.read(12)[4:8] != b"ftyp":
                return False
        if not shutil.which("ffprobe"):
            raise HTTPException(503, "Por ahora solo puedes adjuntar imágenes, PDF o texto.")
        probe = subprocess.run(
            ["ffprobe", "-v", "error", "-protocol_whitelist", "file",
             "-f", "mov", "-select_streams", "v:0", "-show_entries", "stream=codec_type",
             "-of", "csv=p=0", str(path)], capture_output=True, timeout=15, env=media_environment(),
        )
        return probe.returncode == 0 and probe.stdout.strip() == b"video"
    except (ValueError, SyntaxError, OSError, Image.DecompressionBombError,
            Image.DecompressionBombWarning, subprocess.SubprocessError):
        return False


def save_attachments(folder: Path, videos: list, materials: list):
    if len(videos) > 1 or len(materials) > 3:
        raise HTTPException(422, "Adjunta hasta un video y tres imágenes o documentos.")
    if not videos and not materials:
        return []
    inbox = folder / "references"
    inbox.mkdir()
    references = []
    for items, extensions, limit, kind in (
        (videos, VIDEO, VIDEO_LIMIT, "video"),
        (materials, set(IMAGES) | DOCUMENTS, MATERIAL_LIMIT, "material"),
    ):
        for item in items:
            if not isinstance(item, UploadFile):
                raise HTTPException(422, "El archivo adjunto no es válido.")
            raw = (item.filename or "").replace(chr(92), "/").split("/")[-1]
            name = "".join(c for c in raw if c.isprintable()).strip()
            ext = Path(name).suffix.lower()
            if len(name) > 180 or ext not in extensions:
                raise HTTPException(422, "Usa MP4 o MOV para el video y PNG, JPG, WEBP, PDF o TXT para los demás archivos.")
            if item.size and item.size > limit:
                raise HTTPException(413, f"Cada archivo de este tipo puede pesar hasta {limit // MIB} MB.")
            target = inbox / (uuid4().hex + ext)
            with target.open("xb") as output:
                amount = 0
                while chunk := item.file.read(MIB):
                    amount += len(chunk)
                    if amount > limit:
                        raise HTTPException(413, f"Cada archivo de este tipo puede pesar hasta {limit // MIB} MB.")
                    output.write(chunk)
            if amount == 0 or not valid_content(target, ext):
                raise HTTPException(422, f"Revisa «{name}». El contenido no coincide con el tipo de archivo indicado.")
            references.append({"name": name, "kind": kind, "size": amount, "stored": target.name})
    return references
