"""AI + deterministic ElevenLabs narration optimizer for natural Mexican Spanish speech."""
from __future__ import annotations

import logging
import math
import os
import re
import unicodedata
from typing import Any

from pydantic import Field

from backend.schemas.education import Material
from backend.services import openrouter
from backend.services.openrouter import InterpretationError
from backend.services.teaching import SPANISH_NUMBER_CORE, parse_spanish_number
from explicame.spanish import entero

logger = logging.getLogger(__name__)


class NarrationOptimization(Material):
    spoken_text: str = Field(min_length=1, max_length=4800)


_UNIT_SPOKEN: tuple[tuple[str, str], ...] = (
    (r"m/s²|m/s\^2", "metros por segundo al cuadrado"),
    (r"m/s", "metros por segundo"),
    (r"km/h", "kilómetros por hora"),
    (r"cm/s", "centímetros por segundo"),
    (r"m³", "metros cúbicos"),
    (r"m²", "metros cuadrados"),
    (r"cm²", "centímetros cuadrados"),
    (r"kΩ", "kilohmios"),
    (r"Ω", "ohmios"),
    (r"μC", "microcoulombs"),
    (r"μF", "microfaradios"),
    (r"kPa", "kilopascales"),
    (r"Pa", "pascales"),
    (r"MHz", "megahercios"),
    (r"kHz", "kilohercios"),
    (r"Hz", "hercios"),
    (r"°C|ºC", "grados Celsius"),
    (r"°|º", "grados"),
    (r"(?<![a-zA-Záéíóúüñ])N(?![a-zA-Záéíóúüñ])", "newtons"),
    (r"(?<![a-zA-Záéíóúüñ])J(?![a-zA-Záéíóúüñ])", "julios"),
    (r"(?<![a-zA-Záéíóúüñ])V(?![a-zA-Záéíóúüñ])", "voltios"),
    (r"(?<![a-zA-Záéíóúüñ])A(?![a-zA-Záéíóúüñ])", "amperios"),
    (r"(?<![a-zA-Záéíóúüñ])W(?![a-zA-Záéíóúüñ])", "vatios"),
    (r"(?<![a-zA-Záéíóúüñ])C(?![a-zA-Záéíóúüñ])", "coulombs"),
    (r"(?<![a-zA-Záéíóúüñ])K(?![a-zA-Záéíóúüñ])", "kelvin"),
    (r"(?<![a-zA-Záéíóúüñ])m(?![a-zA-Záéíóúüñ])", "metros"),
    (r"(?<![a-zA-Záéíóúüñ])kg(?![a-zA-Záéíóúüñ])", "kilogramos"),
    (r"(?<![a-zA-Záéíóúüñ])s(?![a-zA-Záéíóúüñ])", "segundos"),
)


def _strip_accents(text: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", text.lower())
        if unicodedata.category(c) != "Mn"
    )


def _anchor_present(anchor: str, text: str) -> bool:
    """Match the exact anchor lookup used by Videos Explicativos Claude (`explica.js`)."""
    words = [re.sub(r"[^a-z0-9ñ]", "", _strip_accents(w)) for w in text.split()]
    words = [w for w in words if w]
    keys = [re.sub(r"[^a-z0-9ñ]", "", _strip_accents(w)) for w in anchor.split()]
    keys = [k for k in keys if k]
    if not keys:
        return True
    for i in range(len(words) - len(keys) + 1):
        if all(
            words[i + j] == keys[j] or (len(keys[j]) >= 4 and words[i + j].startswith(keys[j]))
            for j in range(len(keys))
        ):
            return True
    return False


def _int_to_spanish(n: int) -> str:
    if n < 0:
        return "menos " + _int_to_spanish(-n)
    if n <= 999:
        return entero(n)
    if n < 1_000_000:
        miles, resto = divmod(n, 1000)
        pref = "mil" if miles == 1 else f"{entero(miles)} mil"
        return pref if resto == 0 else f"{pref} {entero(resto)}"
    return str(n)


def _number_to_mexican_spanish(raw_num: str) -> str:
    cleaned = raw_num.strip().replace("−", "-").replace(",", ".")
    sign = ""
    if cleaned.startswith("-"):
        sign = "menos "
        cleaned = cleaned[1:]
    if "." not in cleaned:
        try:
            return sign + _int_to_spanish(int(cleaned))
        except ValueError:
            return raw_num
    int_part, frac_part = cleaned.split(".", 1)
    frac_trimmed = frac_part.rstrip("0")
    if not frac_trimmed:
        try:
            return sign + _int_to_spanish(int(int_part or "0"))
        except ValueError:
            return raw_num
    try:
        head = _int_to_spanish(int(int_part or "0"))
        if frac_part.startswith("0") or len(frac_trimmed) > 3:
            tail = " ".join(_int_to_spanish(int(ch)) for ch in frac_trimmed)
        else:
            tail = _int_to_spanish(int(frac_part if len(frac_part) <= 3 else frac_trimmed))
        return f"{sign}{head} punto {tail}"
    except ValueError:
        return raw_num


def deterministic_spoken_rewrite(script_text: str) -> str:
    """Convert mathematical symbols, units, decimals, and long clauses into natural Mexican Spanish speech."""
    text = " ".join(script_text.split())

    # Convert Spain-style written decimal 'coma' from spanish.numero() to Mexican 'punto'
    text = re.sub(rf"\b({SPANISH_NUMBER_CORE})\s+coma\s+({SPANISH_NUMBER_CORE})\b", r"\1 punto \2", text, flags=re.I)

    # Known compact physics formulas often appearing in scripts -> fluent spoken phrasing
    text = re.sub(r"\bF\s*=\s*m\s*[×·*]\s*a\b", "la fuerza es igual a la masa multiplicada por la aceleración", text)
    text = re.sub(r"\bFx\s*=\s*F\s*[×·*]\s*cos\s*\(\s*[θtheta]+\s*\)", "la componente horizontal es igual a la fuerza por el coseno del ángulo", text)
    text = re.sub(r"\bFy\s*=\s*F\s*[×·*]\s*s(?:in|en)\s*\(\s*[θtheta]+\s*\)", "la componente vertical es igual a la fuerza por el seno del ángulo", text)
    text = re.sub(r"\bV\s*=\s*I\s*[×·*]\s*R\b", "el voltaje es igual a la corriente por la resistencia", text)
    text = re.sub(r"\bI\s*=\s*V\s*/\s*R\b", "la corriente es igual al voltaje entre la resistencia", text)

    # Trigonometric & calculus tokens
    text = re.sub(r"\bcos\s*\(", "coseno de (", text)
    text = re.sub(r"\b(?:sin|sen)\s*\(", "seno de (", text)
    text = re.sub(r"\btan\s*\(", "tangente de (", text)
    text = re.sub(r"√\s*\(([^)]+)\)", r"raíz cuadrada de \1", text)
    text = re.sub(r"√\s*([a-zA-Z0-9]+)", r"raíz cuadrada de \1", text)
    text = re.sub(r"\b([xyzt])²", lambda m: ("equis" if m.group(1) == "x" else m.group(1)) + " al cuadrado", text, flags=re.I)
    text = re.sub(r"\b([xyzt])³", lambda m: ("equis" if m.group(1) == "x" else m.group(1)) + " al cubo", text, flags=re.I)
    text = re.sub(r"(?<![a-zA-Z])x(?![a-zA-Z0-9_])", "equis", text)

    # Units attached to numbers or standalone
    for pat, words in _UNIT_SPOKEN:
        text = re.sub(pat, f" {words} ", text)

    # Operators remaining between expressions
    text = text.replace("×", " por ").replace("·", " por ").replace("=", " igual a ").replace("+", " más ")

    # Convert explicit numbers (decimals & integers up to 999,999) into fluent Mexican Spanish words
    text = re.sub(
        r"(?<![a-zA-Z0-9_])(-?\d+(?:[.,]\d+)?)(?![a-zA-Z0-9_])",
        lambda m: _number_to_mexican_spanish(m.group(1)),
        text,
    )

    # Clean spacing/parentheses and add natural pauses on long clauses
    text = text.replace("(", "").replace(")", "")
    text = re.sub(r"\s+([,.;:?!])", r"\1", text)
    text = re.sub(r"\s{2,}", " ", text).strip()

    # Split overly long sentences (> 22 words) gently at natural connectors so ElevenLabs breathes naturally
    sentences = re.split(r"(?<=[.?!])\s+", text)
    paced: list[str] = []
    for sent in sentences:
        words = sent.split()
        if len(words) > 22:
            sent = re.sub(r"\s+(y\s+(?:luego|después|así|por lo tanto)|mientras que|cuando)\s+", r". \1 ", sent, count=1, flags=re.I)
            sent = re.sub(r"\b(\w+)\s*:\s+", r"\1. ", sent, count=1)
        paced.append(sent[:1].upper() + sent[1:] if sent else sent)
    return " ".join(s for s in paced if s)


def _extract_spoken_numbers(text: str) -> list[float]:
    vals: list[float] = []
    # Digit literals
    for m in re.finditer(r"(?<![a-zA-Z0-9_])(-?\d+(?:[.,]\d+)?)(?![a-zA-Z0-9_])", text):
        try:
            v = float(m.group(1).replace(",", "."))
            if math.isfinite(v):
                vals.append(v)
        except ValueError:
            pass
    # Spanish decimal pairs: "<num> punto/coma <num>"
    occupied: list[tuple[int, int]] = []
    dec_re = re.compile(rf"\b({SPANISH_NUMBER_CORE})\s+(?:punto|coma)\s+({SPANISH_NUMBER_CORE})\b", re.I)
    for m in dec_re.finditer(text):
        hi = parse_spanish_number(m.group(1))
        lo_raw = m.group(2).strip().split()
        if hi is None:
            continue
        if len(lo_raw) == 1:
            lo = parse_spanish_number(lo_raw[0])
            if lo is not None and 0 <= lo < 1000:
                decimals = len(str(int(lo))) if int(lo) >= 10 else 1
                vals.append(float(hi) + float(lo) / (10 ** decimals))
                occupied.append(m.span())
        else:
            lo = parse_spanish_number(m.group(2))
            if lo is not None and 0 <= lo < 100:
                vals.append(float(hi) + float(lo) / 100.0)
                occupied.append(m.span())
    # Single Spanish written numbers not part of decimal spans
    for m in re.finditer(rf"\b({SPANISH_NUMBER_CORE})\b", text, re.I):
        if any(not (m.end() <= a or m.start() >= b) for a, b in occupied):
            continue
        v = parse_spanish_number(m.group(1))
        if v is not None:
            vals.append(float(v))
    return vals


def validate_narration_rewrite(
    original_script: str,
    candidate: str,
    anchors: list[str],
    verified_numbers: list[float] | None = None,
) -> str:
    """Validate that an optimized narration keeps every scene anchor and never alters/invents verified figures."""
    cleaned = " ".join(candidate.split())
    if not 1 <= len(cleaned) <= 4800:
        raise ValueError("La narración optimizada excede o está vacía.")
    if len(original_script.strip()) >= 80 and len(cleaned) < 40:
        raise ValueError("La narración optimizada quedó truncada.")
    if any(ch in cleaned for ch in ("<", ">", "{", "}", "`")):
        raise ValueError("La narración no debe contener código ni etiquetas.")

    missing_anchors = [a for a in anchors if not _anchor_present(a, cleaned)]
    if missing_anchors:
        raise ValueError(f"La optimización omitió anclas de sincronización: {missing_anchors}")

    allowed = set(_extract_spoken_numbers(original_script))
    if verified_numbers:
        allowed.update(float(v) for v in verified_numbers if isinstance(v, (int, float)) and math.isfinite(v))
    # Structural exponents/counting words legitimately introduced when reading powers or denominators in prose
    allowed.update({0.0, 1.0, 2.0, 3.0})

    for num in _extract_spoken_numbers(cleaned):
        if not any(math.isclose(num, ref, rel_tol=0.015, abs_tol=0.02) for ref in allowed):
            raise ValueError(f"La optimización introdujo una cifra no verificada: {num}")
    return cleaned


def optimize_narration(
    script_text: str,
    anchors: list[str],
    *,
    topic: str = "",
    verified_results: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Optimize an educational script for natural Mexican Spanish ElevenLabs speech without altering verified facts."""
    verified_nums = [
        float(v)
        for v in (verified_results or {}).values()
        if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
    ]
    mode = (os.getenv("EXPLICAME_NARRATION_OPTIMIZER") or "auto").strip().lower()
    config = None
    if mode != "local":
        try:
            config = openrouter.configuration()
        except InterpretationError:
            config = None
    if config is not None and mode in ("auto", "openrouter"):
        try:
            metadata: dict[str, Any] = {}
            anchor_list = ", ".join(f'"{a}"' for a in anchors)
            instructions = (
                "Eres un adaptador profesional de locución educativa para español natural de México (ElevenLabs). "
                "Reescribe ÚNICAMENTE para ser leído en voz alta el guion dado, sin inventar datos ni alterar números. "
                "Reglas obligatorias:\n"
                "1. Convierte cifras y decimales a lenguaje hablado natural de México (ej. '9.8 m/s²' -> 'nueve punto ocho metros por segundo al cuadrado', "
                "'45.96 N' -> 'cuarenta y cinco punto noventa y seis newtons', '40°' -> 'cuarenta grados').\n"
                "2. Convierte fórmulas y símbolos a palabras claras (ej. 'F = m × a' -> 'la fuerza es igual a la masa multiplicada por la aceleración', "
                "'x²' -> 'equis al cuadrado').\n"
                "3. Divide oraciones largas y usa comas y puntos para pausas educativas naturales, evitando que suene robótico.\n"
                "4. Conserva íntegramente todos los resultados verificados y el significado pedagógico.\n"
                f"5. OBLIGATORIO conservar literalmente estas palabras ancla dentro del texto para sincronizar el video: {anchor_list}."
            )
            prompt = f"Tema: {topic or 'Ciencias y matemáticas'}\nGuion original:\n{script_text}"
            draft = openrouter.request_structured(
                prompt,
                *config,
                instructions=instructions,
                schema=NarrationOptimization,
                name="narration_rewrite",
                tokens=900,
                retry=False,
                metadata=metadata,
                reasoning_effort="none",
            )
            validated = validate_narration_rewrite(
                script_text, draft.spoken_text, anchors, verified_numbers=verified_nums,
            )
            return {
                "original_script": script_text,
                "optimized_script": validated,
                "optimizer": "openrouter",
                "optimizer_model": metadata.get("model"),
            }
        except (InterpretationError, ValueError) as exc:
            logger.info("Optimizador IA de narración omitido o rechazado (%s); usando normalizador hablado local.", exc)

    spoken = deterministic_spoken_rewrite(script_text)
    validated = validate_narration_rewrite(script_text, spoken, anchors, verified_numbers=verified_nums)
    return {
        "original_script": script_text,
        "optimized_script": validated,
        "optimizer": "deterministic",
        "optimizer_model": None,
    }
