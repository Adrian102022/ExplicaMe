# Inventario de dependencias

Investigado el 2026-12-10. Motor: `content-studio-pro` (commit `1d158d1`) y skill `videos-explicativos-claude` (copia local en `~/.codex/skills/`).

## Hallazgo clave sobre las fuentes
- `Adrian102022/content-studio-pro` **no contiene** `videos-explicativos-claude` (0 coincidencias). Es una skill de Codex para guiones/títulos/SEO de YouTube (Python stdlib; Pillow opcional). No renderiza vídeo ni genera voz.
- `videos-explicativos-claude` (kit de Viegas Estudio) está instalada solo en local (`C:\Users\adria\.codex\skills\videos-explicativos-claude`). No hay repo público con ese nombre en la cuenta. **Es el motor de vídeo real.**
- Por tanto: ExplicaMe usa `videos-explicativos-claude` como motor de render y toma de content-studio-pro solo ideas aprovechables (ganchos, ritmo), sin dependencia en tiempo de ejecución.

## Motor `videos-explicativos-claude`
| Requisito | Para qué | Estado en este equipo | Coste |
|---|---|---|---|
| Node.js (v24.21) | `scripts/render.mjs` | ✓ | libre |
| ffmpeg/ffprobe (9.0.2) | frames → MP4, mezcla | ✓ | libre |
| Google Chrome | dibuja cada fotograma | ✓ | libre |
| Playwright (npm) | controla Chrome | instalado en `jobs/node_modules` (`npm i playwright`) | libre |
| Python 3.14 + numpy + scipy | música sintetizada y mezcla −14 LUFS | ✓ | libre |
| Whisper (opcional) | tiempos de voces sin alignment | no instalado; no hace falta con voz SAPI ni ElevenLabs con alignment | libre |
| Voz ElevenLabs (MCP/API/archivo) | voz publicable | **no disponible** | plan gratis: no comercial + atribución; Starter+ para comercial |
| Fuentes OFL, música y SFX sintetizados | incluidas en el kit | ✓ | libre |

Entradas del motor: carpeta de proyecto con `voz.txt`, `escena.html`, `estilo.json`, `voz/timeline.json|js` (palabras con inicio/fin). Salidas: `resultados/video-final.mp4` (1080×1920, 60 fps, −14 LUFS), `video-previa.mp4` (540×960, 30 fps), `hoja.jpg`, `gancho.jpg`.
Sin intervención: `render.mjs <proyecto> video --calidad final` corre sin interacción y se detiene con código 3 si falta un ancla. La voz y la aprobación del guion son el único punto manual del flujo original.

## Problemas reales encontrados al ejecutarlo en Windows
1. `render.mjs hoja` no produce `hoja.jpg` (el filtro `drawtext` de ffmpeg falla en silencio sin fuente) pero imprime ✓. ExplicaMe la sustituye con `render.contact_sheet` (modo `frame` + mosaico).
2. Render final a 1080×1920 inestable: con 6 hilos falló (`Page.captureScreenshot`), con 3 hilos y `--mb 3` se colgó (trozos de 0 bytes), con 2 hilos se truncó (701 de 2606 fotogramas; el motor lo detectó y rechazó). **Funciona con `--hilos 1 --mb 1`** (≈106 s de render, 2251 fotogramas). Causa no diagnosticada (sospecha: sesiones NVENC concurrentes; sin confirmar). Sin desenfoque de movimiento real (`--mb 1`).
3. `voz.py --prueba` exige Whisper para los tiempos. ExplicaMe sintetiza con SAPI por frases y reparte el tiempo por sílabas (el evento `SpeakProgress` de SAPI se desviaba ~25 %: descartado). Tiempos aproximados, solo ensayo.
4. El motor prohíbe publicar con la voz del sistema; el MP4 de esta entrega es **de ensayo**.

## ExplicaMe (propio)
Python ≥3.10 (stdlib, sin paquetes) y Node ≥20 (solo `node:test`). El panel no tiene dependencias ni build.

## Panel Deska
Sin dependencias: HTML/CSS/JS y `/__deska/sdk.js` que provee Deska. Prohibidos CDN y Google Fonts (CSP).
