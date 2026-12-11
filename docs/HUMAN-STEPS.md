# Pasos humanos restantes (exactos)

Esta guía corresponde a la demo original y al flujo manual para obtener una voz publicable. La [aplicación web](../README.md) produce un MP4 de ensayo y permite aprobar el guion y la narración desde el navegador.

Para pasar del MP4 de ensayo al **primer MP4 publicable**:

1. **Confirmar el problema.** No recibí el enunciado concreto del proyectil. La demo usa un problema canónico: *balón desde el suelo, 20 m/s, 40°, g = 9,8 m/s²*. Si tu enunciado es otro, ejecuta  
   `python -m explicame prepare --out jobs/mi-problema --problem "<tu enunciado>"`  
   (necesita velocidad en m/s y ángulo en °; opcional altura y g).
2. **Aprobar el guion** (`jobs/<id>/voz.txt`, 90–120 palabras). El motor original exige tu OK antes de gastar créditos de voz.
3. **Conseguir la voz publicable (ElevenLabs).** Elige una:
   - Conector MCP de ElevenLabs en tu agente: pídele texto→voz *with-timestamps* con `voz.txt`, guarda la respuesta en `jobs/<id>/voz/eleven.json` y ejecuta `python ~/.codex/skills/videos-explicativos-claude/scripts/voz.py jobs/<id> --elevenlabs voz/eleven.json`.
   - API: define `ELEVENLABS_API_KEY` en tu entorno (nunca en el chat ni en el proyecto) y ejecuta `voz.py jobs/<id> --api --voz <voice_id>`.
   - Tu propia voz: `voz.py jobs/<id> --alinear <audio>` (requiere `pip install openai-whisper`).
   Coste/licencia: el plan gratis de ElevenLabs es no comercial con atribución; para monetizar, Starter o superior. Esto es una decisión tuya y no lo he ejecutado.
4. **Escuchar la voz y revisar** `resultados/hoja.jpg` (la escena sigue las anclas; no hace falta rehacerla).
5. **Render final:** `python -m explicame render jobs/<id> --final` → `resultados/video-final.mp4`.
6. **Cargar el panel en Deska** (*Marketplace → Yours → My panels → Create a panel → Load a folder* → `D:\ExplicaMe\panel`), aceptar el permiso `agent` y activar *Settings → Agents → Panel MCPs* y *Agents use panel MCPs*. Nunca lo he cargado en Deska: verifica ahí `get_pending_job`.
7. **Revisión editorial** del vídeo (rótulos, ritmo en móvil) antes de publicar.
