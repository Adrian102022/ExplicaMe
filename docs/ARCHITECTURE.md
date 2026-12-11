# Arquitectura técnica

Esta página documenta el prototipo anterior de Deska. La arquitectura y el arranque de la aplicación web se describen en el [README](../README.md).

```
 Usuario ──► Panel Deska (móvil oscuro) ──deska.storage──► estado de trabajos
                │  ▲ acciones MCP (submit_problem, get_pending_job, save_solution, save_script, set_video_status, get_job)
                ▼  │
            Agente (Claude/Codex en Deska)  ──shell──►  CLI ExplicaMe (Python stdlib)
                                                         1 problem.py   texto → ProjectileProblem
                                                         2 solver.py    solución calculada (pasos, fórmulas, trayectoria)
                                                         3 script.py    guion 90–120 palabras (números del solver)
                                                         4 video_input  carpeta del motor (voz.txt, escena.html, estilo.json…)
                                                         5 voz          ElevenLabs (humano) | SAPI (ensayo)
                                                         6 render.py    node render.mjs (Chrome+ffmpeg) → MP4 1080×1920
```

## Principios
1. **Los números nunca los escribe un LLM**: `solver.py` es la única fuente; el guion, la escena y el panel los reciben de `solution.json`.
2. **El panel no calcula ni renderiza**: es UI + estado + superficie MCP. Es independiente de ExpedIA (sin código, almacenamiento ni backend compartidos).
3. **El motor se invoca, no se copia**: `EXPLICAME_ENGINE` apunta a la skill; ExplicaMe solo aporta una plantilla de escena (`explicame/templates/`) y adaptadores.
4. **Anclado a palabras**: cada animación cuelga de una palabra de `voz.txt` (`X.en('gravedad')`), así cambiar la voz resincroniza todo.
5. **Sin pagos**: sin OpenRouter ni APIs de pago; la voz publicable es una decisión humana.

## Módulos
| Módulo | Responsabilidad | Pruebas |
|---|---|---|
| `explicame/solver.py` | tiro parabólico con `h0`, `g`; pasos y muestreo | `tests/test_engine.py` |
| `explicame/problem.py` | extracción por reglas (m/s, °, altura, g, objeto); errores claros | idem |
| `explicame/spanish.py` | números → palabras para la voz | idem |
| `explicame/script.py` | guion + validación 90–120 palabras y anclas | idem |
| `explicame/video_input.py` | carpeta de entrada, `plan-de-planos.md`, `fuentes.md`, `job.json` | idem |
| `explicame/voice_rehearsal.py` | voz SAPI con tiempos por palabra (solo ensayo) | manual |
| `explicame/render.py` | llama al motor; hoja de contacto sin `drawtext` | manual |
| `panel/core.js` | validación y persistencia de las acciones MCP | `tests/panel.test.mjs` |
| `panel/app.js`, `index.html`, `styles.css` | UI móvil oscura (4 pestañas) | manual |

## Límites actuales
Solo tiro parabólico en 2D sin rozamiento; el extractor es por reglas (no entiende enunciados libres complejos); una sola plantilla de escena; guion con una única estructura.
