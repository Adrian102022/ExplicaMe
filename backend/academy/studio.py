"""Local skill adapters. No prompt can choose a path, process or command."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from explicame.config import ENGINE_DIR
from explicame.script import count_words, validated_script
from explicame.spanish import numero
from backend.services.openrouter import media_environment

STUDIO = Path(os.environ.get("EXPLICAME_STUDIO", Path.home() / ".agents/skills/content-studio-pro"))
HUMANIZER = Path(os.environ.get("EXPLICAME_HUMANIZER", Path.home() / ".agents/skills/humanizer"))
EDITORIAL = ("Escribe para una persona concreta. Empieza por la pregunta y explica la causa. "
             "Evita saludos, elogios, frases de relleno y cierres que repitan el título. "
             "Conserva hechos, condiciones, unidades y términos científicos.")


def humanize(text):
    """Deterministic Spanish edits based on Humanizer. Only remove framing."""
    text = " ".join(text.split())
    text = re.sub(r"^(?:(?:¡?claro!?|por supuesto|en conclusión|en resumen|como puedes ver|"
                  r"es importante (?:destacar|señalar) que|cabe destacar que)[,!.: ]+)+", "", text, flags=re.I)
    text = re.sub(r"\s*¡?Espero que (?:esto )?te (?:ayude|sirva)[.!]*$", "", text, flags=re.I)
    return text[:1].upper() + text[1:]


def skill_status():
    return {"videos-explicativos-claude": (ENGINE_DIR / "scripts/render.mjs").is_file(),
            "humanizer": (HUMANIZER / "SKILL.md").is_file(),
            "content-studio-pro": (STUDIO / "third-party/redes/herramientas/ritmo.py").is_file()}


def editorial_report(module, text, args):
    base = STUDIO / "third-party/redes"
    if not (base / "herramientas" / (module + ".py")).is_file():
        return {}
    try:
        result = subprocess.run([sys.executable, "-B", "-X", "utf8", "-m", f"herramientas.{module}",
                                 "--json", *args], cwd=base, env=media_environment(), input=text,
                                capture_output=True, encoding="utf8", timeout=5, check=True)
        report = json.loads(result.stdout)
        return report if isinstance(report, dict) else {}
    except (OSError, subprocess.SubprocessError, ValueError):
        return {}


def studio_report(script, shots, title, level):
    text = script["text"]
    lines = re.sub(r"(?<=[.?!])\s+", "\n", text)
    pacing = editorial_report("ritmo", lines, ["--objetivo", "40"])
    edits = editorial_report("humanizar", text, ["--informe"])
    # The scripts are advisory only. Never run a blind rewrite over verified figures or anchors.
    hooks = [script["hook"], "¿Cómo compruebas este resultado?", "¿Qué cambia si modificas los datos?"]
    if not shots[0]["variables"]:
        hooks = [script["hook"], "¿Dónde se observa esta idea?", "¿Cómo la explicarías con un ejemplo?"]
    voice_mode = (os.getenv("EXPLICAME_VOICE_PROVIDER") or "elevenlabs").strip().lower()
    voice_model = (os.getenv("ELEVENLABS_MODEL_ID") or os.getenv("ELEVENLABS_MODEL") or "eleven_multilingual_v2").strip()
    return {"title": title, "audience": level, "hooks": hooks, "words": count_words(text),
            "estimated_seconds": pacing.get("total_s", script["est_seconds"]),
            "beats": [{"start": b["inicio"], "line": b["texto"]} for b in pacing.get("beats", [])
                      if isinstance(b, dict) and isinstance(b.get("inicio"), (float, int)) and isinstance(b.get("texto"), str)],
            "editorial_suggestions": edits.get("total_cambios"), "anchors": [s["anchor"] for s in shots],
            "skills": skill_status(), "rhythm_source": "content-studio-pro" if pacing else "local",
            "voice": f"ElevenLabs · {voice_model}" if voice_mode == "elevenlabs" else "Windows SAPI · Helena"}


def fall_script(spec, solution, copy):
    def say(value):
        if 0.01 <= value < 999.99 and round(value, 2) == value:
            return numero(value, 0 if value.is_integer() else 1 if round(value,1) == value else 2)
        return str(value).replace(".", ",")

    height = say(spec.inputs["height"].value)
    gravity = say(spec.inputs["gravity"].value)
    t = solution.answers["answer"]
    duration = say(round(t,2) if t >= .01 else t)
    parts = [
        copy["hook"],
        f"Soltamos el objeto desde una altura de {height} metros.",
        "Parte del reposo y despreciamos la resistencia del aire.",
        copy["concept"].rstrip(".") + ".",
        "Mira el descenso. En intervalos iguales, el objeto recorre distancias cada vez mayores.",
        f"Usamos una aceleración de {gravity} metros por segundo al cuadrado.",
        "Para despejar el tiempo, duplicamos la altura y dividimos entre esa aceleración.",
        "Tomamos la raíz positiva porque medimos el tiempo transcurrido.",
        f"El objeto toca el suelo en aproximadamente {duration} segundos.",
    ]
    if count_words(" ".join(parts)) > 120:
        parts[4] = "Mira el descenso."
    if count_words(" ".join(parts)) > 120:
        parts[7] = "Tomamos la raíz positiva."
    if count_words(" ".join(parts)) > 120:
        first_sentence = re.split(r"(?<=[.?!])\s+", copy["concept"].strip(), maxsplit=1)[0]
        parts[3] = first_sentence.rstrip(".") + "."
    if count_words(" ".join(parts)) > 120:
        parts[3] = "Desde el reposo, el descenso crece con el cuadrado del tiempo."
    if count_words(" ".join(parts)) < 90:
        parts.insert(5, "Observa cómo aumenta la separación entre las marcas de posición.")
    if count_words(" ".join(parts)) < 90:
        parts.insert(5, "Cada marca representa el mismo intervalo de tiempo que la anterior.")
    return validated_script(" ".join(parts), ["soltamos el objeto", "mira el descenso", "para despejar",
                                                "tomamos la raíz", "el objeto toca"])


def lesson_script(spec, tool, solution, copy):
    # The anchors are part of the script, shared with the renderer.
    intro = {"primary": "Piensa en un dibujo y sigue los datos con el dedo.",
             "secondary": "Separa lo que conoces de lo que tienes que encontrar.",
             "high": "Antes de hacer operaciones, identifica qué cantidad buscas y qué datos tienes.",
             "university": "Identifica las hipótesis del modelo y el dominio de la operación."}[spec.level]
    if tool.key == "fall" and spec.inputs["target"].value == "impact_time":
        return fall_script(spec, solution, copy)
    if tool.key.startswith("horizontal"):
        vals = {s.id: s.display.replace("m/s", "metros por segundo").replace(".", ",") for s in solution.steps}
        moment = tool.key == "horizontal_time"
        time = spec.inputs["time"].value if moment else solution.answers["flight"]
        duration = f"{time:.9g}".replace(".", ",")
        start = (f"Observa la pelota a los {duration} segundos de salir."
                 if moment else f"El tiempo de caída es de {duration} segundos.")
        end = (f"Avanza {vals['x'][:-1]}metros y desciende {vals['drop'][:-1]}metros desde el punto de salida."
               if moment else f"El alcance es de {vals['x'][:-1]}metros y la rapidez final es de {vals['speed']}.")
        caveat = ("Suponemos que todavía no toca el suelo." if moment and "height" not in spec.inputs
                  else "El descenso se mide desde el punto de salida.")
        text = (f"{copy['hook']} {start} {caveat} "
                f"Observa el avance horizontal. La pelota sale a {vals['vx']} y conserva esa velocidad. "
                "Multiplica esa rapidez por el tiempo transcurrido. "
                "Ahora mira la caída vertical. Al salir, la pelota no se mueve hacia abajo. "
                "La gravedad cambia esa componente de la velocidad. "
                "Para hallar el descenso, multiplica la gravedad por el tiempo al cuadrado y divide entre dos. "
                f"Compara las distancias. {end}")
        anchors = ["avance horizontal", "multiplica esa", "caída vertical", "gravedad cambia", "compara las"]
    else:
        finals = solution.final()
        # Speak all final answers concisely (especially crucial for 2+ targets like Fx and Fy!)
        answer_phrases = []
        for s in finals[:3]:
            val_s = (
                f"{s.value:.4g} {s.unit}".strip()
                if isinstance(s.value, float) and abs(s.value) > 0.001
                else s.display
            )
            spoken_v = spoken(val_s)
            if len(spoken_v.split()) > 10 or len(val_s) > 40:
                spoken_v = "la expresión exacta en pantalla"
            short_name = s.id if len(s.id) <= 4 else s.title.split()[0].lower()
            answer_phrases.append(f"{short_name} vale {spoken_v}" if len(finals) > 1 else spoken_v)
        if len(finals) > 1:
            readout = " y ".join(answer_phrases)
        else:
            readout = answer_phrases[0]

        # Include concrete given measurements (preserving degrees, never raw radians!)
        dato_bits = []
        for k, d in list(spec.inputs.items())[:3]:
            if k == "target":
                continue
            if isinstance(d.value, (int, float)):
                u = "grados" if d.unit in ("°", "º", "deg", "grados", "grado") else spoken("0 " + d.unit).replace("0 ", "")
                v_txt = f"{d.value:g}".replace(".", ",")
                dato_bits.append(f"{d.label.lower()} de {v_txt} {u}".strip())
        datos_phrase = ("Observa los datos: " + " y ".join(dato_bits) + ".") if dato_bits else "Observa los datos en la escena."

        step_formula = solution.steps[0].formula if solution.steps else tool.principle
        if len(step_formula) <= 42 and re.search(r"[cosintan√=/+\-]", step_formula, re.I):
            formula_phrase = f"Sustituye los valores conocidos en la relación {step_formula}."
        else:
            formula_phrase = "Sustituye los valores conocidos en la fórmula del modelo."

        pieces = [
            copy["hook"],
            intro,
            datos_phrase,
            tool.principle,
            formula_phrase,
            "Calcula cada operación intermedia siguiendo el orden paso a paso en pantalla.",
            tool.mistake,
            f"Comprueba el resultado: {solution.checks[0].rstrip('.')}.",
            f"El resultado es {readout}.",
            "Relaciona cada cifra con la escena y practica con un ejemplo nuevo.",
        ]
        # Safely trim or pad to remain strictly inside 90..120 words while keeping every anchor intact
        if count_words(" ".join(pieces)) > 120:
            pieces[3] = " ".join(tool.principle.split()[:14]).rstrip(",;:") + "."
        if count_words(" ".join(pieces)) > 120:
            pieces[6] = " ".join(tool.mistake.split()[:12]).rstrip(",;:") + "."
        if count_words(" ".join(pieces)) > 120:
            pieces[1] = "Identifica qué magnitud buscas antes de operar."
        if count_words(" ".join(pieces)) > 120:
            pieces[9] = "Practica con un ejercicio similar."
        if count_words(" ".join(pieces)) > 120:
            pieces[7] = "Comprueba cada paso en Python."
        if count_words(" ".join(pieces)) > 120:
            pieces[4] = "Sustituye los valores en la fórmula."
        pads = [
            "Puedes pausar el video para seguir la sustitución en tu cuaderno.",
            "Observa cómo cada unidad se mantiene coherente antes de operar.",
            "Compara tus operaciones intermedias con el desarrollo completo en pantalla.",
        ]
        for pad in pads:
            if count_words(" ".join(p for p in pieces if p)) >= 90:
                break
            pieces.insert(5, pad)
        text = " ".join(p for p in pieces if p)
        anchors = ["observa", "sustituye", "calcula", "comprueba", "resultado"]
    return validated_script(text, anchors)


def spoken(text):
    for unit, words in {
        "m/s²": "metros por segundo al cuadrado", "m/s": "metros por segundo",
        "m³": "metros cúbicos", "m²": "metros cuadrados",
        "Pa": "pascales", "Hz": "hercios", "mol": "moles", "rad": "radianes",
        "m": "metros", "V": "voltios", "J": "julios", "N": "newtons", "A": "amperios",
        "Ω": "ohmios", "s": "segundos", "W": "vatios", "K": "kelvin", "C": "coulombs",
        "F": "faradios", "°": "grados",
    }.items():
        if text.endswith(" " + unit):
            text = text[:-len(unit)] + words
            break
    return (text.replace("; ", " y ").replace(".", ",").replace("^", " elevado a ").replace("/", " entre ")
            .replace("x", " equis ").replace("+", " más ").replace("-", " menos ").replace(" C", " la constante"))
