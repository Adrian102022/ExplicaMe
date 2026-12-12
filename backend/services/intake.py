"""Extract problem text locally from project attachments before planning."""
import base64
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from PIL import Image, ImageOps
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from backend.services.openrouter import InterpretationError, media_environment
from backend.services.uploads import IMAGES

REQUESTS_ATTACHMENT = re.compile(
    r"\b(?:en|de|del|la|el|esta|este)\s+(?:la |el )?(?:foto(?:grafía)?|imagen|archivo|documento|pdf|captura|adjunto)\b",re.I)


def pdf_text(path):
    reader = PdfReader(path,strict=False)
    if reader.is_encrypted:
        raise InterpretationError("El PDF está protegido. Sube una copia que permita leer el texto.")
    return "\n".join(page.extract_text() or "" for page in reader.pages[:3])


def normalized_jpeg(path):
    with Image.open(path) as image:
        result = ImageOps.exif_transpose(image).convert("RGB")
        result.thumbnail((1900,1900))
        blob=io.BytesIO()
        result.save(blob,"JPEG",quality=90)
    return blob.getvalue()


def ocr(blob):
    if sys.platform != "win32":
        return ""
    script=Path(__file__).with_name("read-image.ps1")
    with tempfile.TemporaryDirectory(prefix="explicame-ocr-") as folder:
        photo=Path(folder)/"image.jpg"
        photo.write_bytes(blob)
        try:
            result=subprocess.run(
                ["powershell.exe","-NoProfile","-ExecutionPolicy","Bypass","-File",str(script),str(photo)],
                capture_output=True,check=True,timeout=15,encoding="utf8",env=media_environment())
            return json.loads(result.stdout)
        except (subprocess.SubprocessError,OSError,ValueError):
            return ""


def _clean_ocr_angles(text: str) -> str:
    """Fix common Windows OCR glyph confusion where trailing '°' is read as '0' (> 360°)."""
    def _fix_match(m: re.Match[str]) -> str:
        prefix, num_str = m.group(1), m.group(2)
        if num_str.endswith("0") and len(num_str) >= 3 and int(num_str) > 360:
            candidate = int(num_str[:-1])
            if 1 <= candidate <= 180:
                return f"{prefix}{candidate}°"
        return m.group(0)

    pattern = re.compile(
        r"(\b(?:[áa]ngulo(?:\s+\w+){0,3}\s+(?:de\s+)?|(?:con|respecto\s+a)\s+(?:el\s+suelo|la\s+horizontal|la\s+vertical)\s*(?:de\s+)?|(?:cos|sen|sin|tan|tg)\s*\(?\s*))(\d{3,4})\b",
        re.I,
    )
    return pattern.sub(_fix_match, text)


OPTICS_IMAGE_CONTEXT = re.compile(
    r"\b(?:lente|espejo|distancia\s+focal|óptic[ao]|aumento|refracción|imagen\s+(?:real|virtual)|distancia\s+de\s+la\s+imagen)\b",
    re.I,
)


def problem_input(prompt, attachments, folder, *, allow_vision=False):
    if prompt and not attachments and OPTICS_IMAGE_CONTEXT.search(prompt):
        return prompt, [], []
    if prompt and not REQUESTS_ATTACHMENT.search(prompt):
        return prompt, [], []
    text, images, sources = [], [], []
    inbox=folder/"references"
    for attachment in attachments:
        stored=attachment.get("stored","")
        if not re.fullmatch(r"[a-f0-9]{32}\.[a-z]+",stored):
            continue
        file=inbox/stored
        if not file.resolve().is_relative_to(inbox.resolve()) or not file.is_file():
            continue
        extension=file.suffix
        try:
            if extension==".txt":
                with file.open(encoding="utf-8-sig") as source:
                    content=source.read(4000)
                kind="text"
            elif extension==".pdf":
                content=pdf_text(file)
                kind="pdf_text"
            elif extension in IMAGES:
                blob=normalized_jpeg(file)
                content=_clean_ocr_angles(ocr(blob))
                kind="windows_ocr"
                if allow_vision and not images and len(blob)<=700_000:
                    images.append("data:image/jpeg;base64,"+base64.b64encode(blob).decode("ascii"))
            else:
                continue
        except (OSError,ValueError,RuntimeError,PdfReadError) as error:
            if isinstance(error,InterpretationError):
                raise
            raise InterpretationError("No se pudo leer el adjunto. Prueba con una fotografía más nítida o pega el texto.") from None
        value=" ".join(content.split())[:4000]
        if value:
            text.append(value)
            sources.append({"name":attachment["name"],"kind":kind})
    if not text:
        if not prompt or REQUESTS_ATTACHMENT.search(prompt):
            raise InterpretationError("No pude obtener datos comprobables del adjunto. Sube una imagen nítida, un PDF con texto o escribe el dato que muestra el diagrama.")
        return prompt,[],[]
    prefix=prompt if prompt else ""
    context="\n".join([prefix,*text]).strip()
    if len(context)>5000:
        raise InterpretationError("El enunciado y los adjuntos son largos. Selecciona un solo ejercicio.")
    return context,images,sources

