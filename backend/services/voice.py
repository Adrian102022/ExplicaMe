"""ElevenLabs narration (primary) with optional Windows SAPI fallback for Videos Explicativos Claude."""
import base64
import http.client
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from explicame.config import ENGINE_DIR
from backend.services.openrouter import media_environment

DEFAULT_MODEL_ID = "eleven_multilingual_v2"
DEFAULT_VOICE_SETTINGS = {
    "stability": 0.55,
    "similarity_boost": 0.80,
    "style": 0.15,
    "use_speaker_boost": True,
    "speed": 0.95,
}


class VoiceError(ValueError):
    pass


def provider():
    value = (os.getenv("EXPLICAME_VOICE_PROVIDER") or "elevenlabs").strip().lower()
    if value not in {"sapi", "elevenlabs"}:
        raise VoiceError("Selecciona elevenlabs o sapi en EXPLICAME_VOICE_PROVIDER.")
    return value


def fallback_provider():
    value = (os.getenv("EXPLICAME_VOICE_FALLBACK") or "none").strip().lower()
    if value in {"none", "off", "false", "0", ""}:
        return None
    if value == "sapi":
        return "sapi"
    raise VoiceError("Selecciona none o sapi en EXPLICAME_VOICE_FALLBACK.")


def model_id():
    return (os.getenv("ELEVENLABS_MODEL_ID") or os.getenv("ELEVENLABS_MODEL") or DEFAULT_MODEL_ID).strip()


def configuration_status():
    key = os.getenv("ELEVENLABS_API_KEY", "").strip()
    voice = os.getenv("ELEVENLABS_VOICE_ID", "").strip()
    missing = []
    if not key:
        missing.append("ELEVENLABS_API_KEY")
    if not voice:
        missing.append("ELEVENLABS_VOICE_ID")
    return {"configured": not missing, "missing": missing, "model_id": model_id()}


def _validate_alignment_block(alignment, script, *, require_exact_text=True):
    if not isinstance(alignment, dict):
        return None
    keys = ("characters", "character_start_times_seconds", "character_end_times_seconds")
    chars, starts, ends = (alignment.get(key) for key in keys)
    if any(not isinstance(value, list) for value in (chars, starts, ends)) or not (
        len(chars) == len(starts) == len(ends)
        and 1 <= len(chars) <= 8000
        and all(isinstance(c, str) and len(c) == 1 for c in chars)
    ):
        raise VoiceError("La alineación de ElevenLabs está incompleta.")
    if require_exact_text and " ".join("".join(chars).split()) != " ".join(script.split()):
        raise VoiceError("La alineación de ElevenLabs no corresponde al guion aprobado.")
    last = 0.0
    for start, end in zip(starts, ends, strict=True):
        if any(type(x) not in (int, float) or not math.isfinite(x) for x in (start, end)) or not last <= start <= end <= 360:
            raise VoiceError("La narración tiene tiempos de alineación inválidos.")
        last = start
    return alignment


def timestamps(payload, script):
    """Validate and select ElevenLabs timestamp alignment (preferring exact alignment, fallback normalized_alignment)."""
    raw_align = payload.get("alignment")
    norm_align = payload.get("normalized_alignment")
    if raw_align is not None:
        return _validate_alignment_block(raw_align, script, require_exact_text=True)
    if norm_align is not None:
        return _validate_alignment_block(norm_align, script, require_exact_text=False)
    raise VoiceError("ElevenLabs no devolvió la alineación del guion.")


def synthesize(job, log, *, script_override=None):
    voice = os.getenv("ELEVENLABS_VOICE_ID", "").strip()
    key = os.getenv("ELEVENLABS_API_KEY", "").strip()
    model = model_id()
    missing = [name for name, val in (("ELEVENLABS_API_KEY", key), ("ELEVENLABS_VOICE_ID", voice)) if not val]
    if missing:
        raise VoiceError(f"Falta configurar {' y '.join(missing)} en el entorno del backend.")
    if not re.fullmatch(r"[A-Za-z0-9_-]{5,80}", voice):
        raise VoiceError("ELEVENLABS_VOICE_ID tiene un formato inválido.")
    if not re.fullmatch(r"[A-Za-z0-9_.-]{2,80}", model) or not re.fullmatch(r"[!-~]{1,512}", key):
        raise VoiceError("Revisa la configuración privada de ElevenLabs.")
    renderer = ENGINE_DIR / "scripts" / "voz.py"
    if not renderer.is_file():
        raise VoiceError("Falta el adaptador voz.py de Videos Explicativos Claude.")
    if script_override is not None:
        script = script_override.strip()
    elif (job / "voz-narracion.txt").is_file():
        script = (job / "voz-narracion.txt").read_text("utf8").strip()
    else:
        script = (job / "voz.txt").read_text("utf8").strip()
    if not 1 <= len(script) <= 5000:
        raise VoiceError("El guion supera el tamaño admitido por ElevenLabs.")

    request_body = {
        "text": script,
        "model_id": model,
        "voice_settings": DEFAULT_VOICE_SETTINGS,
    }
    connection = http.client.HTTPSConnection("api.elevenlabs.io", timeout=60)
    try:
        connection.request(
            "POST",
            f"/v1/text-to-speech/{voice}/with-timestamps?output_format=mp3_44100_128",
            json.dumps(request_body, ensure_ascii=False).encode("utf8"),
            {"xi-api-key": key, "Content-Type": "application/json", "Accept": "application/json"},
        )
        response = connection.getresponse()
        if response.status != 200:
            raise VoiceError(f"ElevenLabs devolvió HTTP {response.status} al generar la narración.")
        raw = response.read(12 * 1024 * 1024 + 1)
        if len(raw) > 12 * 1024 * 1024:
            raise VoiceError("La respuesta de voz supera el tamaño permitido.")
        body = json.loads(raw)
        alignment = timestamps(body, script)
        has_raw_alignment = isinstance(body.get("alignment"), dict)
        has_norm_alignment = isinstance(body.get("normalized_alignment"), dict)
        audio = base64.b64decode(body["audio_base64"], validate=True)
        if not audio:
            raise VoiceError("ElevenLabs no devolvió audio.")
    except VoiceError:
        raise
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError, AttributeError):
        raise VoiceError("No se pudo obtener una narración válida de ElevenLabs.") from None
    finally:
        connection.close()

    with tempfile.TemporaryDirectory(prefix="voice-", dir=job) as directory:
        temp = Path(directory)
        (temp / "voz.txt").write_text(script, "utf8")
        clip = temp / "aligned.mp3"
        clip.write_bytes(audio)
        clip.with_suffix(".json").write_text(json.dumps(alignment, ensure_ascii=False), "utf8")
        # Work on a staging job and use the skill's official audio+alignment import.
        subprocess.run(
            [sys.executable, str(renderer), str(temp), "--elevenlabs", str(clip)],
            check=True, stdout=log, stderr=subprocess.STDOUT, env=media_environment(), timeout=45,
        )
        timeline = json.loads((temp / "voz/timeline.json").read_text("utf8"))
        if not 0.1 < timeline["dur"] < 360 or alignment["character_end_times_seconds"][-1] > timeline["dur"] + 0.5:
            raise VoiceError("El audio y sus marcas de tiempo no coinciden.")
        output = job / "voz"
        output.mkdir(exist_ok=True)
        for name in ("voz.wav", "timeline.json", "timeline.js"):
            (temp / "voz" / name).replace(output / name)
    return {
        "provider": "elevenlabs",
        "model": model,
        "voice_id": voice,
        "duration": timeline["dur"],
        "words": len(timeline.get("palabras", [])),
        "sync": "alignment" if has_raw_alignment else "normalized_alignment",
        "has_alignment": has_raw_alignment,
        "has_normalized_alignment": has_norm_alignment,
    }

