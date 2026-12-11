"""Guion pedagógico (90–120 palabras) generado a partir de la solución calculada. Todos los números salen del solver."""
from __future__ import annotations

import re

from .spanish import numero

MIN_WORDS, MAX_WORDS = 90, 120
ANCHORS = ["descompón", "horizontal", "vertical", "gravedad", "arriba", "máxima", "vuelo", "alcance"]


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
    words = count_words(text)
    if not MIN_WORDS <= words <= MAX_WORDS:
        raise ValueError(f"El guion tiene {words} palabras; debe tener {MIN_WORDS}–{MAX_WORDS}.")
    low = text.lower()
    missing = [a for a in ANCHORS if a not in low]
    if missing:
        raise ValueError(f"Faltan palabras ancla en el guion: {missing}")
    return {
        "text": text,
        "words": words,
        "est_seconds": round(words / 2.7, 1),   # 2,4–3,0 palabras/s según el motor
        "hook": text.split("?")[0] + "?",
        "anchors": ANCHORS,
        "numbers_from": "solution.results (calculados, no escritos a mano)",
    }
