# Contrato Deska (Community Panels + MCP)

Fuente: documentación oficial en deska.dev, leída el 2026-12-10: [community-panels](https://deska.dev/docs/community-panels), [panel-manifest](https://deska.dev/docs/panel-manifest), [panel-sdk](https://deska.dev/docs/panel-sdk), [panel-mcp](https://deska.dev/docs/panel-mcp), [panel-sandbox](https://deska.dev/docs/panel-sandbox), [panel-errors](https://deska.dev/docs/panel-errors), [panel-debugging](https://deska.dev/docs/panel-debugging), [panel-publishing](https://deska.dev/docs/panel-publishing).
La página del SDK llegó truncada (~40 de 52 k caracteres) a mi lectura; lo que dependa de esa parte va marcado **[no verificado]**.

## panel.json (reglas aplicadas)
- Campos de primer nivel desconocidos rechazan el paquete. Obligatorios: `schema`(=1), `id` (3–40, `[a-z0-9-]`, sin prefijo `dev-`/`deska-`), `name` (≤40, sin «Dex» ni «Deska…»), `version` (semver), `description` (≤140), `author` (≤40), `contributes.panel.entry` (.html).
- `permissions` válidos documentados: `notify`, `open-url`, `clipboard-write`, `account`, `agent` (la doc también nombra `rooms` y `sync`; inconsistencia de la propia doc).
- `agent` exige `"sdk"` ≥ 4 (`agent.summary` requiere 8), 1–16 acciones y **excluye** `network`, `embeds`, `signedInEmbeds`, `account` y `open-url`.
- Acción: `name` `[a-z][a-z0-9_]{0,39}`, `description` ≤300, `kind` read|write, `input` objeto; `output` obligatorio en read y **prohibido** en write.
- Schemas: `object` (≤32 props, `additionalProperties:false`), `string` con `maxLength` obligatorio (≤4000), `number`/`integer` con `minimum`/`maximum`, `boolean`, `array` con `maxItems` (≤100), profundidad ≤4. Prohibidos `$ref`, `oneOf`, `minLength`, `pattern`.
- Archivos permitidos: html js mjs css json svg png jpg webp gif woff2 md txt mp3 ogg wav m4a mp4 webm (no `ttf`, no `wasm`).

## SDK `window.deska` (`<script src="/__deska/sdk.js">`)
`ready()` (init: `panel`, `place` = `panel|extras|connector`, `theme`, `permissions`, `agent.tasks`…), `storage` (get/set/remove/keys/usage; 50 MB; valor ≤32 MB con sdk 7+), `files` (put/get/list/remove/save; sin permiso), `on(evento, fn)`, `setTitle`, y con permiso `notify`, `openUrl`, `clipboard`. Límite 20 llamadas/s. **`deska.agent.respond(callId, result)`** (documentado en panel-mcp, literal), evento **`agent.action {callId, action, input}`**: registrar el listener *antes* de `ready()`.

## Acciones MCP
- Se exponen al agente como `<paquete>__<acción>` y mediante `panels_connected` (lista) y `panel_action {panel, action, input}`.
- Habilitación: interruptor por panel «Your agents can use this panel's MCP» (activo al instalar), **Settings → Agents → Panel MCPs**, y global **Agents use panel MCPs** en *Agent tools*.
- Panel cerrado: Deska lo arranca oculto (`place === 'connector'`), 15 s para `ready`, se cierra a los 60 s sin acciones, máx. 2 a la vez. 30 s por llamada.
- Respuestas: **write** → solo `{ok, revision?, error?}` con `error ∈ {invalid, conflict, not_found, failed}`; **read** → lo que permita `output`, envuelto como `<panel_content trust="untrusted">` (≤65 536 caracteres). Los datos devueltos son no confiables para el agente.

## Sandbox
iframe `allow-scripts allow-forms` sin same-origin; CSP `default-src 'none'`; sin `localStorage`/cookies/IndexedDB (usar `deska.storage`), sin CDN, sin `eval`, sin WebAssembly, sin descargas directas (usar `deska.files.save`), **sin acceso a archivos del equipo, procesos ni cámara/micro**. Un panel con `agent` no puede declarar `network`.

## Separación panel / infraestructura (decisión de ExplicaMe)
| Capa | Qué hace | Dónde |
|---|---|---|
| Panel (`panel/`) | UI móvil oscura, estado de trabajos en `deska.storage`, 6 acciones MCP | Sandbox Deska |
| Agente (Claude/Codex en Deska) | Llama las acciones del panel y ejecuta el CLI local | Fuera del panel, con sus permisos |
| Motor local (`explicame/` + `videos-explicativos-claude`) | Solver, guion, voz, Chrome+ffmpeg | Equipo del usuario |
Como el panel no puede ejecutar nada ni salir a la red, **no puede disparar el render**: el agente lee `get_pending_job`, corre el CLI y devuelve el resultado con `save_solution`/`save_script`/`set_video_status`. El MP4 no entra en el panel (los datos binarios grandes no se envían por MCP); el panel muestra estado y la ruta como nota.

## Validación
Documentada: cargar la carpeta en Deska (*Marketplace → Yours → My panels → Create a panel → Load a folder*) y `npm run validate|check|preview` **solo** en el repo `0xPasho/deska-panels-examples` [no se aplicaron aquí]. En este repo, `tests/panel.test.mjs` verifica las reglas anteriores del manifiesto y la lógica de acciones **contra una copia de las reglas, no contra Deska**. **La carga real en Deska no se ha probado.**
