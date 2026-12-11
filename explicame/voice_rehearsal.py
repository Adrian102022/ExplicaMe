"""Voz de ENSAYO gratuita (Windows SAPI, Helena es-ES). El motor prohíbe publicar con la voz del sistema.

Tiempos por palabra: el evento SpeakProgress de SAPI se desvió ~25 % hacia el final del texto (comprobado: «Multiplica»
caía en 44,6 s en un audio de 42,6 s). Se sintetiza por FRASES, se mide cada audio real y dentro de cada frase se reparte
el tiempo por sílabas. Error esperado: décimas de segundo; con ElevenLabs (alignment) o Whisper los tiempos serían exactos."""
from __future__ import annotations

import json
import re
import subprocess
import tempfile
from pathlib import Path

PS = r'''
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$s.SelectVoice('Microsoft Helena Desktop'); $s.Rate = 0
$lines = [IO.File]::ReadAllLines($args[0], [Text.Encoding]::UTF8)
for ($i = 0; $i -lt $lines.Length; $i++) {
  $s.SetOutputToWaveFile((Join-Path $args[1] ('s{0:D2}.wav' -f $i)))
  $s.Speak($lines[$i])
}
$s.SetOutputToNull(); $s.Dispose()
'''
GAP = {"?": 0.40, ".": 0.30}


def split_sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.?!])\s+", text.strip()) if s.strip()]


def syllables(word: str) -> int:
    return max(1, len(re.findall(r"[aeiouáéíóúüAEIOUÁÉÍÓÚÜ]+", word)))


def _probe(path: Path) -> float:
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                                capture_output=True, text=True).stdout.strip())


def synthesize(job: Path) -> dict:
    job = Path(job)
    (job / "voz").mkdir(exist_ok=True)
    sentences = split_sentences((job / "voz.txt").read_text("utf-8"))
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        (d / "lines.txt").write_text("\n".join(sentences), "utf-8")
        (d / "tts.ps1").write_text(PS, "utf-8-sig")
        subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(d / "tts.ps1"),
                        str(d / "lines.txt"), str(d)], check=True)
        parts, words, t = [], [], 0.0
        for i, sent in enumerate(sentences):
            trimmed = d / f"t{i:02d}.wav"   # recorta silencios de los extremos para medir el habla real
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(d / f"s{i:02d}.wav"), "-ac", "1", "-ar", "48000", "-af",
                            "silenceremove=start_periods=1:start_threshold=-45dB,areverse,silenceremove=start_periods=1:start_threshold=-45dB,areverse",
                            str(trimmed)], check=True)
            dur = _probe(trimmed)
            toks = re.findall(r"\S+", sent)
            weights = [syllables(w) + 0.35 for w in toks]       # +0.35: consonantes/pausa mínima por palabra
            acc, tot = 0.0, sum(weights)
            for w, wt in zip(toks, weights):
                words.append({"w": w, "s": round(t + dur * acc / tot, 3), "e": round(t + dur * (acc + wt) / tot - 0.02, 3)})
                acc += wt
            parts.append(trimmed)
            t += dur
            gap = GAP.get(sent[-1], 0.3)
            if i < len(sentences) - 1:
                g = d / f"g{i:02d}.wav"
                subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono", "-t", str(gap), str(g)], check=True)
                parts.append(g)
                t += gap
        lst = d / "list.txt"
        lst.write_text("".join(f"file '{p.as_posix()}'\n" for p in parts), "utf-8")
        wav = job / "voz" / "voz.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(wav)], check=True)
    dur = _probe(wav)
    tl = {"palabras": words, "dur": round(dur, 3), "fuente": "SAPI Helena por frases (ENSAYO, no publicable; tiempos por sílabas)"}
    (job / "voz" / "timeline.json").write_text(json.dumps(tl, ensure_ascii=False, indent=1), "utf-8")
    (job / "voz" / "timeline.js").write_text("window.TIMELINE = " + json.dumps(tl, ensure_ascii=False) + ";\n", "utf-8")
    return {"words": len(words), "sentences": len(sentences), "dur": tl["dur"], "wps": round(len(words) / dur, 2)}
