# ExplicaMe

[Probar ExplicaMe en Render](https://explicame.onrender.com) · [Instalación local](#instalación-local) · [Limitaciones](#limitaciones)

ExplicaMe transforma un problema de matemáticas o ciencias en una guía de estudio interactiva. El estudiante puede seguir el procedimiento, comprobar las respuestas, practicar con otros datos y ver una explicación animada. El enunciado, los materiales y los videos quedan reunidos en un proyecto.

## Qué puedes hacer

- Escribir un problema o adjuntar imágenes, texto y archivos PDF con texto extraíble.
- Elegir el nivel educativo y dejar que el coordinador identifique el tema y el método.
- Consultar los datos, las fórmulas, las sustituciones y los resultados de los cálculos compatibles.
- Practicar con cinco ejercicios resueltos, cinco preguntas de evaluación y cinco tarjetas de estudio.
- Seguir la interpretación, el cálculo, la verificación, la redacción y la producción audiovisual desde el panel de progreso.
- Revisar el guion y la narración por etapas o activar la producción continua. Reproducir y descargar el video en formato vertical u horizontal.
- Volver a los proyectos guardados en el historial de la instancia.

### Un ejemplo

> Se deja caer una pelota desde el reposo a 50 m del suelo. ¿Qué rapidez alcanza justo antes de tocar el suelo? ¿Cuánto tarda en llegar?

En caída libre ideal, con gravedad constante de 9,8 m/s² y sin resistencia del aire, Python obtiene una rapidez de **31,305 m/s** y un tiempo de **3,194 s**. Comprueba ambas magnitudes por sustitución y verifica que la rapidez sea igual a la gravedad multiplicada por el tiempo.

## Cómo funciona

1. **Interpretación.** En modo remoto, Qwen4 35B A3B recibe el enunciado a través de OpenRouter y propone un plan en JSON. El coordinador contrasta las citas con el texto, distingue datos de supuestos y comprueba que las incógnitas correspondan al método. Cuando detecta un dato indispensable que admite aclaración, lo solicita al estudiante.
2. **Cálculo y verificación.** Python ejecuta herramientas registradas y operaciones matemáticas admitidas. SymPy realiza cálculos simbólicos. NumPy y SciPy intervienen en métodos numéricos. Según el problema, el motor comprueba unidades, sustituye soluciones en la igualdad original o contrasta resultados mediante otra relación.
3. **Explicación.** El redactor adapta el contenido al público a partir del problema y los resultados verificados. Python valida los materiales, calcula las variantes y comprueba las claves de evaluación. Las explicaciones puramente conceptuales se distinguen de los cálculos verificados.
4. **Producción audiovisual.** ElevenLabs sintetiza la narración con marcas de tiempo. El motor Videos Explicativos Claude utiliza escenas HTML y SVG, Playwright y un navegador basado en Chromium. FFmpeg mezcla el audio y codifica los MP4. El formato horizontal adapta la composición vertical con márgenes laterales.
5. **Historial.** FastAPI guarda los proyectos y las etapas en SQLite. Los archivos audiovisuales se guardan en el sistema de archivos. El panel muestra el proveedor y los datos de consumo disponibles para las llamadas registradas.

La interfaz está construida con HTML, CSS y JavaScript. El servidor utiliza FastAPI, Pydantic y Uvicorn. El repositorio incluye el motor audiovisual en [engine](engine/), la configuración de [Docker](Dockerfile) y el [servicio de Render](render.yaml).

## Instalación local

### Requisitos

- Python 3.11 o posterior, Node.js con npm y Git.
- Para producir videos, FFmpeg y FFprobe disponibles en el PATH, además de Chrome o Chromium.
- Para la voz de ensayo en Windows, Microsoft Helena en español. Para la narración remota, una cuenta de ElevenLabs con una voz habilitada.

### Inicio en Windows con PowerShell

```powershell
git clone https://github.com/Adrian102022/ExplicaMe.git
Set-Location ExplicaMe
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
.\start.ps1
```

El script prepara el entorno virtual, instala las dependencias y arranca el servidor en [http://127.0.0.1:8000](http://127.0.0.1:8000). Para comprobar el servicio abre [el diagnóstico de salud](http://127.0.0.1:8000/api/health). Este diagnóstico comprueba el acceso al historial y no realiza inferencias.

### Configuración de los agentes y la voz

Para explorar las herramientas locales sin consumir créditos, configura estos valores en tu archivo privado `.env` antes de iniciar el servidor. La voz SAPI requiere Windows.

```dotenv
EXPLICAME_INTERPRETER=local
EXPLICAME_EDUCATOR=local
EXPLICAME_NARRATION_OPTIMIZER=local
EXPLICAME_VOICE_PROVIDER=sapi
```

Para usar Qwen4 y ElevenLabs, inyecta `OPENROUTER_API_KEY`, `ELEVENLABS_API_KEY` y `ELEVENLABS_VOICE_ID` en el entorno del servidor. Utiliza el gestor de secretos del alojamiento para un despliegue remoto. Reinicia el servidor después de cambiar su configuración.

```dotenv
EXPLICAME_INTERPRETER=openrouter
EXPLICAME_EDUCATOR=openrouter
EXPLICAME_PLANNER=general
OPENROUTER_MODEL=qwen/qwen4-35b-a3b
OPENROUTER_FALLBACK_MODEL=openai/gpt-4.1-mini
EXPLICAME_VOICE_PROVIDER=elevenlabs
ELEVENLABS_MODEL_ID=eleven_multilingual_v2
EXPLICAME_VOICE_FALLBACK=none
EXPLICAME_NARRATION_OPTIMIZER=auto
```

Las solicitudes remotas pueden consumir créditos y enviar contenido a los proveedores. El optimizador de narración en modo automático puede realizar una solicitud adicional. Para desactivar los reintentos configura `OPENROUTER_RETRY=0`. Consulta [.env.example](.env.example) para conocer las demás opciones. Mantén las credenciales fuera del navegador, los registros y Git.

### Ejecución manual

Desde la raíz del repositorio, con el entorno virtual activado y el archivo de configuración preparado, ejecuta lo siguiente.

```sh
python -m pip install -r requirements.txt
npm ci --prefix jobs
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --workers 1 --env-file .env
```

La carpeta local predeterminada es `.data/`. Para aislar las pruebas, define `EXPLICAME_DATA` con otra ruta antes de arrancar la instancia. Un respaldo completo requiere tanto una copia consistente de SQLite como las carpetas de archivos de los proyectos.

## Pruebas

Con el entorno virtual activado, ejecuta las pruebas automatizadas del servidor y del panel desde la raíz.

```sh
python -m pip install -r requirements-dev.txt
python -m unittest discover -s tests
node --test tests/panel.test.mjs
```

Las pruebas de integración sin conexión usan datos de prueba y respuestas controladas. Las pruebas audiovisuales pueden requerir el navegador y FFmpeg. La suite no certifica la disponibilidad, el saldo ni la calidad de los proveedores remotos.

## Limitaciones

- La cobertura depende de las operaciones admitidas. Una ecuación con parámetros necesita datos suficientes para determinar la incógnita. Los sistemas, las restricciones de dominio y las unidades requieren métodos compatibles.
- El reconocimiento de imágenes depende del entorno. El OCR local usa Windows. Los PDF escaneados y los diagramas complejos pueden requerir transcripción manual. La visión remota es opcional y depende del modelo.
- **Video en Render Free.** Chromium y FFmpeg comparten recursos limitados. El renderizado puede tardar, agotar memoria o interrumpirse. Para una demostración con video conviene producirlo antes, descargarlo o ejecutar ExplicaMe en un equipo local.
- **Persistencia en Render Free.** El servicio puede suspenderse tras 15 minutos sin tráfico. SQLite y los archivos locales se pierden al suspender, reiniciar o volver a desplegar la instancia gratuita. Descarga los materiales importantes. Consulta las [limitaciones oficiales de Render Free](https://render.com/docs/free).
- El historial pertenece a la instancia. Evita subir información privada a una demostración compartida.

## Autor

[Adrian102022](https://github.com/Adrian102022) · [Repositorio de ExplicaMe](https://github.com/Adrian102022/ExplicaMe)
