# Plan de integración del motor

| Fase | Objetivo | Estado |
|---|---|---|
| 0 | Auditar motor y dependencias | ✓ (`DEPENDENCIES.md`) |
| 1 | Entrada al motor generada por ExplicaMe (`prepare`) | ✓ |
| 2 | Voz con tiempos: ensayo SAPI | ✓ (no publicable) |
| 2b | Voz ElevenLabs vía conector MCP/API → `voz.py --elevenlabs` | pendiente (paso humano: conectar/clave) |
| 3 | Comprobar anclas + hoja de contacto + MP4 previa/final | ✓ |
| 4 | Panel ↔ CLI mediante el agente (acciones MCP) | contrato y pruebas ✓; **no probado dentro de Deska** |
| 5 | Verificación visual automática (frames clave, sin solapes de subtítulos) | pendiente |
| 6 | Más plantillas (caída libre, plano inclinado…) y parser más robusto | pendiente |

## Cómo se invoca
```
python -m explicame prepare --out jobs/<id> [--problem "…"]   # solución + guion + carpeta del motor
python -m explicame voice   jobs/<id>                          # ensayo SAPI (o: voz.py --elevenlabs … del motor)
python -m explicame check   jobs/<id>                          # 0 anclas perdidas
python -m explicame sheet   jobs/<id>                          # resultados/hoja.jpg
python -m explicame render  jobs/<id> [--final] [--hilos 3]    # video-previa.mp4 | video-final.mp4
```
Para publicar: sustituir la fase de voz por `python <motor>/scripts/voz.py jobs/<id> --elevenlabs voz/eleven.json` (o `--api --voz <id>`, con `ELEVENLABS_API_KEY` en el entorno) y volver a `render --final`. La escena no cambia: se resincroniza sola por las anclas.

## Riesgos conocidos
- El motor se actualiza fuera de este repo: fijar versión (copiar `SKILL.md` + hash) antes de producción.
- `render.mjs hoja` falla en silencio en Windows (ver `DEPENDENCIES.md`).
- Licencia del kit: uso libre para proyectos propios y de clientes; ejemplos solo como referencia.
