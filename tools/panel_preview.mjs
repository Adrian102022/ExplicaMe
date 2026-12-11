// Captura de la maqueta móvil del panel FUERA de Deska (sin SDK: usa memoria). Uso: node tools/panel_preview.mjs <salida.png>
import http from "node:http"; import fs from "node:fs"; import path from "node:path"; import { createRequire } from "node:module";
const { chromium } = createRequire(new URL("../jobs/package.json", import.meta.url))("playwright");
const root = new URL("../panel/", import.meta.url).pathname.replace(/^\/([A-Z]:)/, "$1");
const types = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css" };
const srv = http.createServer((q, r) => { const f = path.join(root, q.url === "/" ? "index.html" : decodeURIComponent(q.url.split("?")[0]));
  if (!fs.existsSync(f)) { r.writeHead(404); return r.end(); } r.writeHead(200, { "Content-Type": types[path.extname(f)] }); fs.createReadStream(f).pipe(r); }).listen(0);
const chrome = ["C:/Program Files/Google/Chrome/Application/chrome.exe"].find(fs.existsSync);
const b = await chromium.launch({ executablePath: chrome }); const p = await b.newPage({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2 });
const errs = []; p.on("pageerror", (e) => errs.push(e.message));
await p.goto(`http://127.0.0.1:${srv.address().port}/`); await p.click("#demo"); await p.waitForTimeout(300);
const shots = []; for (const v of ["solucion", "guion", "video"]) { await p.click(`#tabs [data-v=${v}]`); await p.screenshot({ path: process.argv[2].replace(".png", `-${v}.png`) }); shots.push(v); }
console.log("capturas:", shots.join(","), "errores:", errs.length ? errs : "ninguno"); await b.close(); srv.close();
