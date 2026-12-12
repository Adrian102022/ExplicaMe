"""Optional ElevenLabs narration for the existing Videos Explicativos Claude job."""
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


class VoiceError(ValueError):
    pass


def provider():
    value = os.getenv("EXPLICAME_VOICE_PROVIDER", "sapi").strip().lower()
    if value not in {"sapi", "elevenlabs"}:
        raise VoiceError("Selecciona sapi o elevenlabs en EXPLICAME_VOICE_PROVIDER.")
    return value


def timestamps(payload, script):
    # The non-normalized alignment preserves the written anchor phrases.
    alignment = payload.get("alignment")
    if not isinstance(alignment, dict):
        raise VoiceError("ElevenLabs no devolvió la alineación del guion.")
    keys = "characters", "character_start_times_seconds", "character_end_times_seconds"
    chars, starts, ends = (alignment.get(key) for key in keys)
    if any(not isinstance(value, list) for value in (chars,starts,ends)) or not (
            len(chars)==len(starts)==len(ends) and 1 <= len(chars) <= 4000
            and all(isinstance(c,str) and len(c)==1 for c in chars)):
        raise VoiceError("La alineación de ElevenLabs está incompleta.")
    if " ".join("".join(chars).split()) != " ".join(script.split()):
        raise VoiceError("La alineación de ElevenLabs no corresponde al guion aprobado.")
    last = 0.0
    for start,end in zip(starts,ends,strict=True):
        if any(type(x) not in (int,float) or not math.isfinite(x) for x in (start,end)) or not last<=start<=end<=240:
            raise VoiceError("La narración tiene tiempos de alineación inválidos.")
        last=start
    return alignment


def synthesize(job, log):
    voice = os.getenv("ELEVENLABS_VOICE_ID", "").strip()
    key = os.getenv("ELEVENLABS_API_KEY", "").strip()
    model = os.getenv("ELEVENLABS_MODEL", "eleven_multilingual_v2").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{5,80}",voice) or not key:
        raise VoiceError("Configura ELEVENLABS_API_KEY y ELEVENLABS_VOICE_ID en el backend.")
    if not re.fullmatch(r"[A-Za-z0-9_-]{2,80}",model) or not re.fullmatch(r"[!-~]{1,512}",key):
        raise VoiceError("Revisa la configuración privada de ElevenLabs.")
    renderer = ENGINE_DIR/"scripts"/"voz.py"
    if not renderer.is_file():
        raise VoiceError("Falta el adaptador voz.py de Videos Explicativos Claude.")
    script = (job/"voz.txt").read_text("utf8")
    if not 1 <= len(script) <= 4000:
        raise VoiceError("El guion supera el tamaño admitido por la aplicación.")
    connection = http.client.HTTPSConnection("api.elevenlabs.io",timeout=50)
    try:
        connection.request("POST",f"/v1/text-to-speech/{voice}/with-timestamps?output_format=mp3_44100_128",
                           json.dumps({"text":script,"model_id":model}).encode("utf8"),
                           {"xi-api-key":key,"Content-Type":"application/json"})
        response=connection.getresponse()
        if response.status != 200:
            raise VoiceError(f"ElevenLabs devolvió HTTP {response.status} al preparar la voz.")
        raw=response.read(8*1024*1024+1)
        if len(raw)>8*1024*1024:
            raise VoiceError("La respuesta de voz supera el tamaño permitido.")
        body=json.loads(raw)
        alignment=timestamps(body,script)
        audio=base64.b64decode(body["audio_base64"],validate=True)
        if not audio:
            raise VoiceError("ElevenLabs no devolvió audio.")
    except VoiceError:
        raise
    except (OSError,http.client.HTTPException,ValueError,KeyError,TypeError,AttributeError):
        raise VoiceError("No se pudo obtener una narración válida de ElevenLabs.") from None
    finally:
        connection.close()

    with tempfile.TemporaryDirectory(prefix="voice-",dir=job) as directory:
        temp=Path(directory)
        clip=temp/"aligned.mp3"
        clip.write_bytes(audio)
        clip.with_suffix(".json").write_text(json.dumps(alignment,ensure_ascii=False),"utf8")
        # Work on a staging job and use the skill's official audio+alignment import.
        subprocess.run([sys.executable,str(renderer),str(temp),"--elevenlabs",str(clip)],check=True,
                       stdout=log,stderr=subprocess.STDOUT,env=media_environment(),timeout=30)
        timeline=json.loads((temp/"voz/timeline.json").read_text("utf8"))
        if not .1 < timeline["dur"] < 240 or alignment["character_end_times_seconds"][-1]>timeline["dur"]+.2:
            raise VoiceError("El audio y sus marcas de tiempo no coinciden.")
        output=job/"voz"
        output.mkdir(exist_ok=True)
        for name in ("voz.wav","timeline.json","timeline.js"):
            (temp/"voz"/name).replace(output/name)
    return {"provider":"elevenlabs","model":model}

