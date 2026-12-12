# ExplicaMe

ExplicaMe prepara lecciones de matemáticas y física. Elige un nivel desde primaria hasta universidad, escribe tu pregunta y revisa los pasos, la práctica y el guion. Después de escuchar la narración puedes producir, reproducir y descargar el video de ensayo.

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

## Coordinador de la Fase 6

Con `EXPLICAME_PLANNER=general` el intérprete remoto recibe el enunciado, selecciona un método registrado y declara el tema, la incógnita y las citas que sustentan su plan. El servidor valida las citas, las dimensiones y las entradas antes de ejecutar Python. Un plan rechazado se guarda en la etapa de interpretación y no llega al agente pedagógico. **Producción → Detalles técnicos** muestra el modelo solicitado, el modelo registrado en la respuesta y el uso que comunica OpenRouter.

Entre los métodos añadidos están las ecuaciones polinómicas reales de grado hasta cuatro, la integral definida de polinomios, la caída desde el reposo y la ley de Ohm despejada en cualquiera de sus tres variables. La probabilidad por conteo requiere casos favorables y posibles equiprobables. El registro se amplía con adaptadores que definen entradas, método y verificación. Las preguntas conceptuales pueden abrir otros temas. La cobertura numérica depende de que exista un método capaz de comprobar la respuesta.

Para resolver un adjunto, deja el enunciado vacío o indica que el ejercicio está en la foto o en el documento. La aplicación lee TXT y hasta tres páginas de PDF con texto. En Windows puede extraer texto de una imagen por OCR. La fuente queda en el proyecto. Un diagrama sin texto comprobable requiere que el usuario transcriba el dato o la relación. `EXPLICAME_VISION=1` permite adjuntar una imagen al intérprete remoto para ayudarle a interpretar el contexto. El servidor sigue exigiendo citas contrastables con el texto que extrajo localmente.

Para una prueba remota sin respaldo ni reintentos usa `OPENROUTER_RETRY=0` y `EXPLICAME_STRICT_REMOTE=1`. Configura la clave en el entorno privado. La bitácora conserva las llamadas desde cada etapa y la aplicación se detiene cuando la interpretación no pasa la validación.

### Narración opcional con ElevenLabs

Configura `EXPLICAME_VOICE_PROVIDER=elevenlabs`, `ELEVENLABS_VOICE_ID` y `ELEVENLABS_API_KEY` en el backend. El valor predeterminado de `ELEVENLABS_MODEL` es `eleven_multilingual_v2`. Una etapa de narración solicita audio con marcas de tiempo y comprueba que se correspondan con el guion. El script `voz.py` de Videos Explicativos Claude convierte el audio a WAV y crea la línea de tiempo que ya usa el renderizador. Si eliges este proveedor y se produce un error, el proyecto conserva el guion y muestra el fallo en la etapa de voz. La opción `sapi` mantiene el ensayo local.

En **Ver problemas disponibles** encontrarás los ejemplos del registro de herramientas. La web consulta `GET /api/projects/capabilities` sin enviar datos a OpenRouter. El selector de nivel adapta el texto y conserva las unidades y el cálculo.

| Área | Qué se puede resolver |
|---|---|
| Matemáticas | Aritmética con fracciones, porcentajes de una cantidad, ecuaciones lineales en x, derivadas e integrales indefinidas de polinomios |
| Física | Tiro parabólico, salida horizontal en un instante o hasta el impacto, distancia con rapidez constante, fuerza neta, energía cinética y voltaje |
| Preguntas conceptuales | Con ambos agentes en `openrouter`, preguntas de física o matemáticas sin cálculo. Por ejemplo, «¿Por qué se conserva la energía?» |

Prueba «Una pelota sale horizontalmente a 9 m/s desde un barranco. ¿Cuánto avanza y desciende a los 1.5 s?». Con gravedad de 9.8 m/s² avanza 13.5 m y desciende 11.025 m si sigue en el aire. Para hallar el instante del impacto sí se necesita la altura. Para álgebra prueba «Resuelve 3x + 7 = 22».

El coordinador de `backend/academy/coordinator.py` recupera el plan guardado o selecciona una herramienta. El tiro parabólico conserva su intérprete especializado. Las demás herramientas se registran en `maths.py` y `physics.py`. Cada una declara sus entradas, supuestos, resultados, cálculo, comprobaciones y variantes. El texto de un usuario o modelo nunca se ejecuta como código. Las operaciones simbólicas se limitan a expresiones cortas, potencias enteras de cero a diez y grado máximo doce.

Python valida las citas, hace el cálculo y comprueba los resultados y las claves de práctica. Una pregunta fuera del catálogo puede requerir otra herramienta. Las lecciones conceptuales usan un esquema aparte y se etiquetan como contenido de IA sin verificación matemática. La validación de su estructura no certifica los hechos ni las respuestas de teoría. El historial conserva los distintos formatos de proyecto en el mismo campo de SQLite.

Con ambos agentes remotos, un cálculo completo normalmente requiere dos solicitudes. La planificación admite hasta 500 tokens de salida y la redacción de cálculos hasta 2,048. El redactor devuelve la apertura, la explicación, una analogía y el cierre. Python prepara las ecuaciones, los ejercicios, las claves y las tarjetas. Si los proveedores no entregan un texto válido, el proyecto registra `local_fallback` y continúa. La ruta de preguntas conceptuales admite hasta 3,000 tokens y requiere una respuesta remota válida.

La web selecciona **Producir sin pausas** por defecto. El servidor aprueba el guion y la voz y termina el encargo aunque cierres la página. Si quieres escuchar la voz antes del render, elige **Revisar guion y voz**. Los proyectos nuevos ofrecen los dos MP4 desde **Lección en video** y **Producción**. El archivo horizontal encuadra la escena vertical sin recortarla.

### Estudio de contenido

Abre **Explicación → Estudio de contenido** para consultar la apertura, el ritmo y las escenas o guardar el guion. La web aplica reglas de redacción basadas en Humanizer y registra los campos corregidos en las lecciones de IA. Humanizer es una guía editorial. Content Studio Pro aporta los módulos locales de ritmo y revisión de estilo. Si faltan, se muestra la estimación local. El motor videos-explicativos-claude anima las escenas y las sincroniza con la voz. Las aprobaciones de guion y audio se mantienen.

Las rutas predeterminadas son `~/.agents/skills/humanizer`, `~/.agents/skills/content-studio-pro` y `~/.codex/skills/videos-explicativos-claude`. Para usar otras ubicaciones consulta `.env.example`. La integración editorial está en `backend/academy/studio.py`. Puedes ejecutar las pruebas aisladas con `.\.venv\Scripts\python.exe -m unittest tests.test_academy`.

## Flujo de tiro parabólico de la Fase 5

Un proyecto nuevo con los datos completos requiere dos solicitudes si ambos agentes son remotos. El intérprete selecciona el solver. El redactor recibe el enunciado original, las hipótesis y los resultados verificados. Escribe el resumen, la teoría, las notas de solución, situaciones de práctica, preguntas y frases para la narración. Python intercala esas frases con las cifras verificadas, conserva las señales de escena y guarda el guion en el proyecto y en `engine/voz.txt`. Revisa el guion antes de generar la voz y el video. Estas etapas no consumen solicitudes de OpenRouter.

Para limitar una prueba autorizada usa `OPENROUTER_RETRY=0` y `OPENROUTER_PEDAGOGY_REASONING=none`. Si falla la interpretación, no se llama al redactor. En **Producción** puedes ver qué modelo redactó la explicación y cuándo se usó la guía local.

Prueba completa sin créditos en Windows con las dependencias de video instaladas. Usa SQLite temporal, simula ambas respuestas y genera los dos formatos con voz local.

```powershell
$env:EXPLICAME_TEST_RENDER = '1'
try {
    .\.venv\Scripts\python.exe -m unittest discover -s tests -p test_education.py -k test_two_agent_pipeline
} finally {
    Remove-Item Env:EXPLICAME_TEST_RENDER
}
```

### Normalización automática y prueba con la respuesta guardada

El redactor valida el JSON completo antes de acortar las frases. ExplicaMe conserva las frases de narración compatibles con las señales del video y usa textos locales para los campos que no encajan con la física, la altura de salida o las claves de estudio. Después valida el material completo. La normalización no llama al modelo. El paquete guarda los campos modificados en `normalized_fields` y la vista **Verificación** muestra las secciones ajustadas. Los proyectos anteriores sin esa lista siguen siendo legibles.

Si el borrador contiene resultados numéricos, marcado, campos inesperados o no supera la validación final, la guía local queda identificada como `local_fallback`. Las comprobaciones lingüísticas cubren errores conocidos y no certifican cada afirmación posible. Los resultados y las claves numéricas proceden de Python.

La prueba siguiente usa el contenido original de Qwen4 para el lanzamiento a 23 m/s y 37° guardado en `tests/fixtures/qwen4_projectile_23_37.json`. El intérprete es local y el transporte HTTPS está simulado. La prueba comprueba el paquete y su persistencia en SQLite temporal. Con `EXPLICAME_TEST_RENDER=1` también ejecuta la voz de Windows y el renderizador, compara las palabras de la línea de tiempo de SAPI con el guion y decodifica el MP4 descargado.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_education.py -k test_recorded_qwen_lesson_pipeline
```

## Configuración de OpenRouter

Ambos agentes arrancan en modo local por defecto. Si todavía no existe `.env`, copia `.env.example` a `.env` en la raíz del proyecto. El modelo principal es `qwen/qwen4-35b-a3b`. El respaldo se configura con `OPENROUTER_FALLBACK_MODEL=openai/gpt-4.1-mini`. Un valor vacío desactiva el respaldo. Puedes cambiar `OPENROUTER_MODEL` a otro identificador con [salidas estructuradas](https://openrouter.ai/docs/guides/features/structured-outputs). La disponibilidad se confirma con una llamada real.

En PowerShell 7, desde la carpeta del proyecto, introduce la clave en la terminal privada del backend. El texto queda oculto mientras escribes. La comprobación solo valida la configuración local.

```powershell
$env:OPENROUTER_API_KEY = Read-Host 'Clave de OpenRouter' -MaskInput
.\.venv\Scripts\python.exe -m backend.services.openrouter
```

Mantén ambos agentes en `local` hasta autorizar el gasto. Para activar el flujo remoto completo, configura `EXPLICAME_INTERPRETER=openrouter` y `EXPLICAME_EDUCATOR=openrouter` en `.env` e inicia `.\start.ps1` en esa misma terminal. El intérprete admite también el modo anterior `auto`, que activa el servicio si tiene clave y modelo. Para quitar la clave de la sesión al terminar, usa `Remove-Item Env:OPENROUTER_API_KEY`.

Para el tiro parabólico el intérprete elige `solve_projectile` o `none`. Las demás rutas usan el catálogo de la Fase 6. Python comprueba citas, unidades y herramienta, calcula y verifica los resultados. El redactor recibe el público, objeto, incógnitas, magnitudes y resultados verificados con sus unidades. Los adjuntos quedan en el equipo. Python incorpora los números al material, las claves y el guion. Los proyectos ya preparados se consultan desde SQLite.

Qwen y GPT usan JSON Schema para interpretar y redactar. Con `OPENROUTER_QWEN_EXTRACTION=json_schema` (predeterminado), Qwen devuelve `solve_projectile` o `none` en el campo `tool` sin llamar a funciones. Para probar el formato anterior con la función `select_solver`, configura `OPENROUTER_QWEN_EXTRACTION=tools`. Python valida la selección y calcula todos los valores. Los campos `problem_spec.interpreter_model` y `educational_package.educator_model` guardan el identificador recibido en cada etapa. El contenido local carece de modelo remoto.

Para redactar cálculos, Qwen usa `OPENROUTER_PEDAGOGY_REASONING=none`. Si la petición es incompatible con el proveedor, prueba una vez con `low`. Una respuesta truncada o inválida activa un único intento con `OPENROUTER_FALLBACK_MODEL`, cuyo valor predeterminado es `openai/gpt-4.1-mini`. `OPENROUTER_RETRY=0` deja un solo intento remoto. En una prueba controlada de desarrollo, `EXPLICAME_INFERENCE_LIMIT` limita las llamadas del proceso y `EXPLICAME_INFERENCE_LOG` guarda el estado HTTP, el motivo de cierre y el uso que comunica OpenRouter. El registro excluye las credenciales y la respuesta textual.

Solo después de autorizar el consumo, `.\.venv\Scripts\python.exe -m backend.check_openrouter` envía una petición de JSON a Qwen sin respaldo ni reintentos y muestra modelo, validez, latencia y métricas disponibles. Esta prueba no ejecuta el flujo educativo.

Si falla el intérprete remoto, el proyecto muestra el error. Si falla el redactor, el proyecto indica que usó la guía local (`local_fallback`). Consulta **Verificación** para ver el origen de cada etapa. Los filtros de formato y contenido no garantizan la exactitud conceptual de toda la prosa.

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
