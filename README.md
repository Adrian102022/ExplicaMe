# ExplicaMe

ExplicaMe prepara explicaciones visuales de tiro parabólico. Escribe un problema con la velocidad inicial y el ángulo de lanzamiento, revisa el guion y escucha la narración. Después puedes producir, reproducir y descargar el video de ensayo.

## Iniciar en Windows 11

Instala Python 3.11 o posterior. Para producir los videos también necesitas Node.js 20 o posterior, Google Chrome, FFmpeg y FFprobe en el `PATH`, la voz de Windows **Microsoft Helena Desktop** en español y el kit local `videos-explicativos-claude`.

Desde PowerShell:

```powershell
Set-Location D:\ExplicaMe
.\start.ps1
```

Abre [ExplicaMe en el navegador](http://127.0.0.1:8000) y prueba **El tiro de una pelota**. El script crea o reutiliza `.venv`, instala las dependencias que falten y arranca FastAPI. Para salir, presiona **Ctrl+C**. Ejecuta el mismo comando para volver a abrirlo. El historial, los archivos y los videos se conservan en `.data/`.

El motor de render se busca en `~/.codex/skills/videos-explicativos-claude`. Si está en otro lugar, copia `.env.example` a `.env` y ajusta `EXPLICAME_ENGINE`. Puedes usar `EXPLICAME_DATA` para guardar los proyectos en otra carpeta y `CHROME_PATH` para seleccionar otra instalación de Chrome. La web se ejecuta en un solo proceso y su servidor solo acepta conexiones locales.

## Flujo disponible

1. Completa el enunciado o edita uno de los ejemplos. Puedes adjuntar un video MP4 o MOV de hasta 50 MB y hasta tres imágenes, PDF o archivos de texto de 10 MB cada uno.
2. Si falta un dato indispensable, responde la pregunta en el mismo proyecto. Consulta los resultados verificados y revisa el guion y el plan de escenas. Aprueba el guion para preparar la narración.
3. Escucha y aprueba la voz de Windows antes de producir el video.
4. Reproduce y descarga el MP4 desde el proyecto. El historial guarda la fecha, el tema, el estado y los archivos disponibles. Si se interrumpe un proceso, puedes reintentar el paso. Cuando ya hay un video disponible, un reintento fallido conserva ese archivo.

La app usa el solver, el guion, la plantilla de escena, la voz de ensayo y el renderizador de FFmpeg que ya existían. El video de ensayo se genera a 30 fps. El formato vertical es de 540 × 960 y el horizontal de 1280 × 720 enmarca la escena vertical con márgenes laterales.

Los archivos adjuntos quedan asociados al proyecto como referencia. El guion se adapta al público y la plantilla actual usa una demostración visual. La voz de Windows se usa para revisar el resultado. Para publicar un video, el flujo manual permite aprobar el guion e importar una narración con marcas de tiempo de ElevenLabs. Consulta [el flujo de voz y render del motor](docs/ENGINE-INTEGRATION.md).

## Intérprete de la Fase 2

ExplicaMe funciona con un intérprete local cuando faltan ambas variables de OpenRouter. Para activar el intérprete remoto, copia `.env.example` a `.env`, configura `OPENROUTER_API_KEY` y `OPENROUTER_MODEL` con un modelo que admita salidas estructuradas y reinicia `start.ps1`. Con `EXPLICAME_INTERPRETER=local` puedes usar solo el intérprete local. Cada interpretación remota envía el enunciado a OpenRouter. Python calcula y verifica los resultados. [Configuración, arquitectura y evidencia](docs/PHASE-2-INTELLIGENCE.md)

## Paquete educativo de la Fase 3

Cada nuevo proyecto de tiro parabólico incluye una solución explicada, un resumen teórico, cinco ejercicios con solución, un cuestionario de cinco preguntas y cinco tarjetas. Los materiales se guardan al preparar el guion. Puedes estudiarlos antes de producir el video y volver a abrirlos desde **Mis proyectos**.

La redacción usa plantillas locales por defecto. `EXPLICAME_EDUCATOR=openrouter` habilita una solicitud adicional de redacción con el modelo configurado. Es independiente de `EXPLICAME_INTERPRETER`. Para trabajar sin llamadas externas, configura ambos en `local`. [Configuración y pruebas de la Fase 3](docs/PHASE-3-EDUCATION.md)

## Estructura

| Carpeta | Contenido |
|---|---|
| `frontend/` | Interfaz en HTML, CSS y JavaScript |
| `backend/` | FastAPI, validaciones, SQLite, procesamiento y entrega de archivos |
| `explicame/` | Solver, guion, preparación de escenas, voz y adaptador de render |
| `jobs/` | Configuración de Playwright y ejemplo de entrada del motor |
| `tests/` | Pruebas de Python, del prototipo y del flujo en Chrome |
| `panel/` | Prototipo archivado de Deska, conservado en el árbol del proyecto |
| `docs/` | Documentación técnica del motor y del prototipo |
| `.data/` | Datos locales excluidos de Git |

La API tiene `GET /api/health`, `GET/POST /api/projects`, `GET /api/projects/{id}` y `POST /api/projects/{id}/generate`. El proyecto recibe el dato faltante mediante `POST /api/projects/{id}/clarification`. Los estados y medios se consultan con `GET` en `/status`, `/narration`, `/video` y `/download` bajo el mismo proyecto. Los archivos de referencia quedan fuera del directorio público.

## Pruebas

```powershell
.\.venv\Scripts\python -m pip install -r requirements-dev.txt
.\.venv\Scripts\python -m unittest discover -s tests -v
node --test tests/panel.test.mjs
```

La prueba en Chrome crea dos proyectos. Para aislarlos, arranca la app en otra terminal con una carpeta temporal:

```powershell
$env:EXPLICAME_DATA = Join-Path $env:TEMP ('explicame-test-' + [guid]::NewGuid())
$env:EXPLICAME_INTERPRETER = 'local'
$env:EXPLICAME_EDUCATOR = 'local'
.\.venv\Scripts\python -m uvicorn backend.main:app --host 127.0.0.1 --port 8001
```

```powershell
$env:EXPLICAME_TEST_URL = 'http://127.0.0.1:8001'
node tests/web-ui.mjs
node tests/web-ui.mjs --render
```

La opción `--render` prueba la narración, el render y la descarga de los dos formatos con el motor real. La prueba en Chrome revisa navegación por teclado, adjuntos, historial, recarga y diseño adaptable de 320 a 1440 píxeles.
