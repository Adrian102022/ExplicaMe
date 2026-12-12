# ExplicaMe · Fase 2 Intelligence

## Arquitectura auditada

La Fase 1 registra cada proyecto en SQLite y usa FastAPI para preparar el guion, generar la voz de ensayo con Windows SAPI y renderizar con el kit local `videos-explicativos-claude`. El navegador sigue el estado del mismo proyecto y muestra el MP4 cuando existe. La escena HTML sincroniza sus cambios con palabras pronunciadas.

Antes de esta fase, el servicio llamaba al extractor por reglas, al solver y al guion dentro de la misma etapa. Los resultados se redondeaban en el solver antes de llegar a la escena. La configuración traía un marcador de clave para OpenRouter, sin adaptador ni modelo configurado. El rediseño conversacional ya estaba en el árbol de trabajo.

## Flujo implementado

| Etapa | Entrada y salida |
|---|---|
| Interpretación | OpenRouter identifica el fenómeno, los datos, las incógnitas y las condiciones de lanzamiento. Su respuesta contiene citas textuales con número y unidad. Python comprueba que estén en el enunciado, convierte a unidades SI y construye el `ProblemSpec` con el origen de cada dato. El modo local usa reglas. |
| Aclaración | SQLite guarda la interpretación parcial. `GET /status` indica una pregunta. `POST /clarification` acepta el valor de ese campo y continúa en el mismo proyecto. Si faltan varios datos, se preguntan de uno en uno. Una respuesta válida se aplica una vez y se procesa localmente. |
| Cálculo | El coordinador permite el solver de tiro parabólico. Python calcula con precisión completa y devuelve los datos, las ecuaciones, las sustituciones y la trayectoria. La salida redondeada del CLI anterior sigue disponible. |
| Verificación | Se comprueban unidades y dimensiones, rangos, posición y velocidad en el vértice, aterrizaje, alcance, energía de impacto, simetría cuando corresponde y cada punto de la trayectoria. Un fallo detiene la preparación antes de aprobar un guion. |
| Pedagogía | Las plantillas para estudiantes, público general y público avanzado usan los valores verificados. Siguen el enfoque de `content-studio-pro`: un gancho que plantea la pregunta, una demostración y una respuesta. |
| Producción | El constructor existente escribe `solution.json`, `voz.txt`, `escena.html` y el plan de escenas. `intelligence.json` añade el ProblemSpec, las comprobaciones, las variables de cada plano, la fuente de narración y los parámetros de render. El guion y la voz conservan sus aprobaciones. El kit verifica las palabras ancla antes de FFmpeg. |

`Store.setup()` añade la columna `interpretation` si abre una base de Fase 1. Los resultados y archivos previos siguen asociados a sus proyectos. Los nuevos proyectos conservan el `ProblemSpec`, las comprobaciones y el cálculo en el detalle del proyecto. El resultado que ve el usuario se redondea para lectura.

El modelo físico cubre lanzamientos hacia arriba en dos dimensiones, con gravedad constante, sin arrastre y aterrizaje al nivel del suelo. Si el enunciado omite la altura inicial y no menciona una posición elevada, se registra el supuesto de 0 m. En condiciones terrestres, la gravedad predeterminada es 9.8 m/s². Los archivos adjuntos quedan como referencias del proyecto. La voz de Windows solo produce un video de ensayo. El formato horizontal conserva la escena vertical dentro de un lienzo de 1280 × 720.

## Configurar OpenRouter

1. Copia `.env.example` a `.env` en la raíz y rellena `OPENROUTER_API_KEY` y `OPENROUTER_MODEL` en ese archivo local. Para el modelo usa un identificador que indique compatibilidad con salidas estructuradas en el catálogo de OpenRouter.
2. Usa `EXPLICAME_INTERPRETER=auto` para elegir OpenRouter cuando están las dos variables, o `local` para hacer todo en el equipo. `openrouter` requiere las dos variables. Una configuración incompleta en modo remoto aparece como error.
3. Ejecuta `.\start.ps1` y abre [ExplicaMe](http://127.0.0.1:8000). Cambiar el archivo `.env` requiere reiniciar el servidor.

El backend usa una petición de Chat Completions por interpretación inicial, con JSON Schema estricto, un modelo explícito, hasta 500 tokens de salida, un tiempo de espera de conexión y lectura de 18 s y dos consultas en paralelo como máximo. El formulario limita el enunciado a 4,000 caracteres. No hay reintentos automáticos. Se validan tanto la estructura de la respuesta como los datos que aporta, y se muestran errores de conexión, crédito, límite o respuesta inválida sin copiar el mensaje del proveedor a los registros. Los adjuntos y las aclaraciones se quedan en el equipo. [Chat Completions](https://openrouter.ai/docs/api/api-reference/chat/create-a-chat-completion) · [Salidas estructuradas](https://openrouter.ai/docs/guides/features/structured-outputs) · [Errores de OpenRouter](https://openrouter.ai/docs/api_reference/errors-and-debugging)

## Evidencia de ejecución

Los dos casos usan altura inicial de 0 m y gravedad de 9.8 m/s².

| Caso | Tiempo de vuelo | Altura máxima | Alcance horizontal | MP4 de ensayo comprobado |
|---|---:|---:|---:|---|
| 20 m/s a 40° | 2.62 s | 8.43 m | 40.20 m | 540 × 960, 30 fps, 31.60 s, video y audio |
| 15 m/s a 55° | 2.51 s | 7.70 m | 21.57 m | 1280 × 720, 30 fps, 33.03 s, video y audio |

- La suite Python ejecutó 29 pruebas. Incluye los dos casos con sus resultados, el guion, los valores exactos inyectados en HTML, la migración y la persistencia tras reiniciar SQLite. Las pruebas de OpenRouter simularon la conexión HTTPS y comprobaron que una cita inventada o un resultado numérico añadido por el modelo se rechazan. También se modificaron salidas del solver deliberadamente para confirmar que el verificador detecta alteraciones.
- Las cuatro pruebas de Node del prototipo anterior pasaron. En Chrome se comprobó el flujo web vigente, incluidos adjuntos, historial, temas, navegación por teclado y los dos formatos. El caso de 15 m/s se inició sin ángulo y continuó en el mismo proyecto tras responder 55°.
- Chrome reprodujo y descargó ambos MP4. FFprobe confirmó dos pistas y las dimensiones anteriores. Las hojas de fotogramas se revisaron durante la validación. El render horizontal conserva los márgenes laterales de la Fase 1.
- Se utilizó la voz de Windows para las pruebas de extremo a extremo. OpenRouter se probó con respuestas simuladas, sin contacto con el proveedor ni consumo de créditos. Falta la primera ejecución con un modelo remoto configurado.

Reproduce las pruebas en PowerShell:

~~~powershell
.\.venv\Scripts\python -m unittest discover -s tests -v
node --test tests/panel.test.mjs
~~~

Para probar el render y la descarga, inicia otro servidor con una base temporal en modo local y ejecuta la prueba del navegador. [Comandos para la prueba de Chrome](../README.md#pruebas)

## Archivos de esta fase

| Área | Archivos |
|---|---|
| API y estado | `backend/api/projects.py`, `backend/schemas/projects.py`, `backend/schemas/intelligence.py`, `backend/services/store.py` |
| Coordinación e interpretación | `backend/services/workflow.py`, `backend/services/intelligence.py`, `backend/services/openrouter.py` |
| Física, guion y escenas | `explicame/solver.py`, `explicame/verification.py`, `explicame/script.py`, `explicame/video_input.py`, `explicame/templates/escena-proyectil.html` |
| Interfaz existente | `frontend/index.html`, `frontend/app.js`, `frontend/styles.css` |
| Pruebas | `tests/test_intelligence.py`, `tests/test_web.py`, `tests/web-ui.mjs` |
| Configuración e informe | `.env.example`, `README.md`, `docs/PHASE-2-INTELLIGENCE.md` |

La implementación usa las dependencias existentes. Los cambios quedan en el árbol local y no se ha enviado un push a GitHub.
