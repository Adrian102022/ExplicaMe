# Fase 3 · Paquete educativo

## Uso

Inicia ExplicaMe con `.\start.ps1`. Si hay una instancia de la versión anterior abierta, detenla con Ctrl+C en su terminal antes de volver a iniciarla. Escribe un problema de tiro parabólico y selecciona el público. Si falta un dato, la preparación continúa en el mismo proyecto cuando lo respondes.

Al llegar a la revisión del guion, abre **Solución paso a paso** para ver los resultados pedidos y el desarrollo con unidades. **Resumen** incluye la teoría, las ecuaciones y el significado de los símbolos. En **Ejercicios similares** puedes consultar cada solución por separado. **Cuestionario** corrige cinco respuestas y permite otro intento. **Tarjetas de estudio** revela las respuestas a petición. Las selecciones del intento son temporales. El historial conserva los materiales y las claves.

## Flujo y persistencia

1. La preparación conserva el intérprete de Fase 2, las aclaraciones y el `ProblemSpec` en unidades SI. La solución incluye resultados de precisión completa, ecuaciones y trayectoria. El verificador físico debe aceptar el cálculo antes de producir materiales.
2. El redactor prepara texto cualitativo. Python combina ese texto con fórmulas, sustituciones y valores del solver. Las respuestas finales se extraen por identificador de incógnita. El redondeo es solo de presentación.
3. Python varía rapidez y ángulo en cinco lanzamientos distintos. Conserva altura inicial, gravedad e incógnitas. Cada lanzamiento pasa por el mismo solver y verificador físico independiente. Cada solución contiene los ocho pasos y una clave para las magnitudes solicitadas. Los valores de `given` usan `input_units` y cada paso lleva su unidad.
4. Las tres preguntas conceptuales usan claves y distractores del dominio. En las dos numéricas se comprueba el tiempo como suma de la subida y la caída desde el vértice y se contrasta el alcance con ese tiempo. El esquema exige cuatro opciones distintas, una clave válida y coherencia entre clave y valor mostrado. Las tarjetas reutilizan los conceptos de los pasos.
5. SQLite añade la columna opcional `projects.educational_package`. El guion y el paquete se escriben en el mismo UPDATE. Si falla la validación matemática, la fase queda en error y se puede reintentar. La voz y el render conservan los materiales. Los proyectos previos mantienen sus archivos, sin generar contenido retroactivo.
6. `GET /api/projects/{id}` incluye `educational_package` (versión 1 o null). `GET /api/projects` indica disponibilidad con `has_package`. Ni el listado ni el sondeo de estado envían todas las soluciones. La navegación solo habilita los materiales disponibles.

## Redacción y privacidad

Para trabajar sin conexión a OpenRouter usa estos valores en `.env` y reinicia el servidor.

```dotenv
EXPLICAME_INTERPRETER=local
EXPLICAME_EDUCATOR=local
```

El intérprete conserva el valor predeterminado `auto` de Fase 2. El redactor usa `local` por defecto aunque ya exista una clave. Si decides consumir créditos, configura `OPENROUTER_API_KEY`, `OPENROUTER_MODEL` y `EXPLICAME_EDUCATOR=openrouter`. El modelo debe admitir JSON Schema estricto. Deja el intérprete en `local` si solo quieres habilitar la redacción.

El redactor remoto solicita una respuesta por preparación con un máximo de 2200 tokens de salida, sin reintento automático y con el tiempo de espera de 18 segundos del adaptador. Solo envía público, indicador de salida elevada, tipo de objeto e identificadores de incógnitas. El intérprete remoto, si se activa aparte, sí envía el enunciado y tiene su propio límite de 500 tokens de salida.

El proveedor redacta el resumen, las notas de los pasos, los contextos de práctica y las preguntas conceptuales y de repaso. No recibe campos donde fijar cálculos, unidades o claves. El validador rechaza cifras, fórmulas, expresiones numéricas comunes, temas desordenados y respuestas incompletas. Estos filtros no certifican la exactitud semántica de toda la prosa. **Verificación** identifica la procedencia del texto. Un fallo de redacción produce una guía local identificada como `local_fallback`. Un fallo del intérprete remoto se sigue notificando como error.

## Archivos de la Fase 3

| Área | Archivos nuevos o modificados en esta fase |
|---|---|
| Esquemas y API | `backend/schemas/education.py` (nuevo), `backend/schemas/projects.py`, `backend/api/projects.py` |
| Servicios | `backend/services/education.py` y `backend/services/pedagogy.py` (nuevos), `backend/services/intelligence.py`, `backend/services/openrouter.py`, `backend/services/store.py`, `backend/services/workflow.py` |
| Interfaz | `frontend/study.js` (nuevo), `frontend/app.js`, `frontend/index.html`, `frontend/styles.css` |
| Pruebas | `tests/test_education.py` (nuevo), `tests/test_intelligence.py`, `tests/test_web.py`, `tests/web-ui.mjs` |
| Configuración y guía | `.env.example`, `README.md`, `docs/PHASE-3-EDUCATION.md` (nuevo) |

## Pruebas

Los comandos y el servidor de prueba aislado están en [README](../README.md#pruebas). En Windows se ejecutaron 36 pruebas de Python y 4 de Node. La prueba de Chrome con `--render` produjo y reprodujo ambos MP4, comprobó sus descargas con FFprobe y revisó el diseño en 320, 375, 768, 1024 y 1440 px. Se usó voz de ensayo de Windows. Las respuestas HTTP de OpenRouter se simularon en las pruebas automatizadas.

| Entrada desde el suelo con g de 9.8 m/s² | Tiempo | Altura | Alcance | MP4 con audio |
|---|---:|---:|---:|---|
| 20 m/s a 40° | 2.62 s | 8.43 m | 40.20 m | 540 × 960, 31.60 s |
| 15 m/s a 55° | 2.51 s | 7.70 m | 21.57 m | 1280 × 720, 33.03 s |

También se comprobaron las diez soluciones de práctica, la persistencia tras reiniciar, una altura aclarada en centímetros, gravedad de 3.7 m/s², ángulos próximos a los límites, respuestas remotas inválidas y el rechazo de datos corruptos.
