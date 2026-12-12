"""Guion pedagógico (90–120 palabras) generado a partir de la solución calculada. Todos los números salen del solver."""
from __future__ import annotations

import re

from .spanish import numero

MIN_WORDS, MAX_WORDS = 90, 120
ANCHORS = ["descompón", "horizontal", "vertical", "gravedad", "arriba", "máxima", "vuelo", "alcance"]
TEACHING_ANCHORS = [*ANCHORS[:-1], "multiplica", ANCHORS[-1]]


def count_words(text: str) -> int:
    return len(re.findall(r"[\wáéíóúüñÁÉÍÓÚÜÑ]+", text))


def build_script(solution: dict) -> dict:
    i, r = solution["inputs"], solution["results"]
    obj = i["object_name"]
    feminine = obj in ("pelota", "piedra", "flecha", "bala")
    art, launched = ("una", "lanzada") if feminine else ("un", "lanzado")
    n = numero
    if i["h0"] > 0:
        descent = "Después cae hasta el suelo, y el vuelo dura"
    else:
        descent = "Bajar lleva el mismo tiempo, así que el vuelo dura"
    text = (
        f"¿Hasta dónde llega {art} {obj} {launched} a {n(i['v0'], 0 if i['v0'] % 1 == 0 else 1)} metros por segundo, "
        f"con {n(i['angle_deg'], 0 if i['angle_deg'] % 1 == 0 else 1)} grados? "
        f"Primero, descompón la velocidad. "
        f"La horizontal vale {n(r['vx'])} metros por segundo y no cambia. "
        f"La vertical empieza en {n(r['vy0'])}, pero la gravedad le quita {n(i['g'])} cada segundo. "
        f"Llega arriba cuando la vertical se anula: al cabo de {n(r['t_apex'])} segundos. "
        f"Ahí está la altura máxima: {n(r['h_max'])} metros. "
        f"{descent} {n(r['t_flight'])} segundos. "
        f"Multiplica ese tiempo por la velocidad horizontal y obtienes el alcance: {n(r['range'])} metros. "
        f"Dos movimientos independientes, una sola trayectoria."
    )
    return validated_script(text, ANCHORS)


def validated_script(text, anchors):
    words = count_words(text)
    if not MIN_WORDS <= words <= MAX_WORDS:
        raise ValueError(f"El guion tiene {words} palabras; debe tener {MIN_WORDS}–{MAX_WORDS}.")
    low = text.lower()
    missing = [a for a in anchors if not re.search(fr"\b{a}\b", low)]
    if missing:
        raise ValueError(f"Faltan palabras ancla en el guion: {missing}")
    return {
        "text": text,
        "words": words,
        "est_seconds": round(words / 2.7, 1),   # 2,4–3,0 palabras/s según el motor
        "hook": text.split("?")[0] + "?",
        "anchors": anchors,
        "numbers_from": "solution.results (calculados, no escritos a mano)",
    }


def teaching_script(solution, audience, narration=None):
    """Locución corta. El público cambia el lenguaje, las cifras salen de Python."""
    i, r = solution["inputs"], solution["results"]
    obj = i["object_name"]
    feminine = obj in ("pelota", "piedra", "flecha", "bala")
    article = "una" if feminine else "un"
    context = {
        "students": "Imagina que lanzas",
        "general": "Sigamos a",
        "advanced": "Modelamos el lanzamiento de",
    }[audience]
    transition = {
        "students": "Primero, descompón la velocidad en dos direcciones.",
        "general": "Para entender la curva, descompón la velocidad.",
        "advanced": "Sin arrastre, descompón la velocidad inicial en componentes.",
    }[audience]

    def say(value, digits):
        rounded = round(value, 2)
        if digits or rounded >= 1000 or (not rounded and value):
            return f"{rounded:g}" if rounded else f"{value:.3g}"
        return numero(rounded, 0 if rounded % 1 == 0 else 2 if round(rounded, 1) != rounded else 1)

    def draft(digits):
        def n(value):
            return say(value, digits)

        descent = ("La subida y la bajada duran lo mismo. El vuelo dura"
                   if i["h0"] == 0 else "Desde ahí cae hasta el suelo. El vuelo dura")
        apex = ("Llega arriba cuando la componente vertical se hace cero."
                if audience == "advanced" else "Llega arriba cuando deja de subir.")
        hook = narration.hook if narration else "¿Hasta dónde llega?"
        split = narration.split if narration else transition
        if narration:
            apex = narration.apex
        return (
            f"{hook} {context} {article} {obj} a {n(i['v0'])} metros por segundo y {n(i['angle_deg'])} grados. "
            f"{split} La horizontal es de {n(r['vx'])} metros por segundo y se mantiene. "
            f"La vertical empieza en {n(r['vy0'])} metros por segundo. La gravedad la reduce. "
            f"{apex} Ahí alcanza la altura máxima de {n(r['h_max'])} metros. "
            f"{descent} {n(r['t_flight'])} segundos. "
            f"Multiplica ese tiempo por la velocidad horizontal. El alcance es de {n(r['range'])} metros."
        )

    text = draft(False)
    if count_words(text) > MAX_WORDS:
        text = draft(True)
    if narration and count_words(text) < MIN_WORDS:
        text += " Ambas componentes describen el mismo movimiento."
    return validated_script(text, TEACHING_ANCHORS)
