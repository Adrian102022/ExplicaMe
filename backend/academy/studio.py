"""Local skill adapters. No prompt can choose a path, process or command."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from explicame.config import ENGINE_DIR
from explicame.script import count_words, validated_script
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
    return {"title": title, "audience": level, "hooks": hooks, "words": count_words(text),
            "estimated_seconds": pacing.get("total_s", script["est_seconds"]),
            "beats": [{"start": b["inicio"], "line": b["texto"]} for b in pacing.get("beats", [])
                      if isinstance(b, dict) and isinstance(b.get("inicio"), (float, int)) and isinstance(b.get("texto"), str)],
            "editorial_suggestions": edits.get("total_cambios"), "anchors": [s["anchor"] for s in shots],
            "skills": skill_status(), "rhythm_source": "content-studio-pro" if pacing else "local",
            "voice": "Windows SAPI · ensayo local"}


def lesson_script(spec, tool, solution, copy):
    # The anchors are part of the script, shared with the renderer.
    intro = {"primary": "Piensa en un dibujo y sigue los datos con el dedo.",
             "secondary": "Separa lo que conoces de lo que tienes que encontrar.",
             "high": "Antes de hacer operaciones, identifica qué cantidad buscas y qué datos tienes.",
             "university": "Identifica las hipótesis del modelo y el dominio de la operación."}[spec.level]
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
        result = solution.final()[-1].display
        readout = spoken(result)
        if len(readout.split()) > 17 or len(result) > 55:
            readout = "la expresión exacta que ves en pantalla"
        pieces = [copy["hook"], intro, "Observa los datos del problema.", tool.principle,
                  "Sigue la operación que aparece en pantalla.",
                  "Cada línea conserva los datos del paso anterior.",
                  "Fíjate en este detalle.", tool.mistake,
                  "Comprueba el cálculo.", solution.checks[-1] + ".",
                  f"El resultado es {readout}.",
                  "Intenta resolver un ejercicio parecido antes de mirar la respuesta."]
        if count_words(" ".join(pieces)) < 90:
            pieces.insert(5, "Puedes pausar el video y resolver este paso en tu cuaderno.")
        if count_words(" ".join(pieces)) > 120:
            pieces.remove("Cada línea conserva los datos del paso anterior.")
        text = " ".join(pieces)
        anchors = ["observa los", "sigue la operación", "fíjate en", "comprueba el", "el resultado es"]
    return validated_script(text, anchors)


def spoken(text):
    for unit, words in {"m": "metros", "V": "voltios", "J": "julios", "N": "newtons"}.items():
        if text.endswith(" " + unit):
            text = text[:-1] + words
    return (text.replace(".", ",").replace("^", " elevado a ").replace("/", " entre ")
            .replace("x", " equis ").replace("+", " más ").replace("-", " menos ").replace(" C", " la constante"))
