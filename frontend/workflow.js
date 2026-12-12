// Workflow de producción: muestra las etapas reales del backend y quién las ejecuta.
// Cada estado sale de project.timeline (instrumentado en el servidor) o, en proyectos
// anteriores a esa instrumentación, del estado y la fase guardados. Nada se estima.

const PHASES = [
  { key: 'interpreta', label: 'Interpreta', nodes: ['receive', 'interpret', 'tool'] },
  { key: 'calcula', label: 'Calcula', nodes: ['solve'] },
  { key: 'verifica', label: 'Verifica', nodes: ['verify'] },
  { key: 'ensena', label: 'Enseña', nodes: ['teach', 'materials'] },
  { key: 'produce', label: 'Produce el video', nodes: ['script', 'review_script', 'voice', 'review_voice', 'render'] },
  { key: 'entrega', label: 'Entrega', nodes: ['package'] },
];
const ORDER = PHASES.flatMap((phase) => phase.nodes);
const PREPARE = ['interpret', 'solve', 'verify', 'teach', 'materials', 'script', 'save_package'];
const AFTER_SCRIPT = ['voice', 'narration', 'render', 'complete'];

const NODES = {
  receive: { title: 'Recepción del problema', icon: 'document' },
  interpret: { title: 'Interpretación', icon: 'text' },
  tool: { title: 'Selección de herramienta', icon: 'sliders' },
  solve: { title: 'Resolución con Python', icon: 'equation' },
  verify: { title: 'Verificación', icon: 'shield' },
  teach: { title: 'Lección', icon: 'pen' },
  materials: { title: 'Ejercicios, cuestionario y tarjetas', icon: 'cards' },
  script: { title: 'Guion y escenas', icon: 'summary' },
  review_script: { title: 'Tu revisión del guion', icon: 'check', gate: true },
  voice: { title: 'Narración', icon: 'audio' },
  review_voice: { title: 'Tu aprobación de la voz', icon: 'check', gate: true },
  render: { title: 'Producción del video', icon: 'video' },
  package: { title: 'Paquete guardado', icon: 'folder' },
};

const STATE_LABELS = {
  pending: 'Pendiente', running: 'En proceso', done: 'Completado', failed: 'Error',
  waiting: 'Espera tu revisión', skipped: 'No aplica',
};
const SOURCES = { enunciado: 'del enunciado', 'aclaración': 'tu respuesta', supuesto: 'supuesto', ejercicio: 'ejercicio' };
const SETTINGS = {
  subject: { auto: 'Materia detectada', physics: 'Física', math: 'Matemáticas' },
  audience: { students: 'Estudiantes', general: 'Público general', advanced: 'Nivel avanzado' },
  format: { vertical: 'Video vertical 9:16', landscape: 'Video horizontal 16:9' },
  style: { visual: 'Demostración visual', steps: 'Paso a paso', conceptual: 'Conceptual' },
};

const seconds = new Intl.NumberFormat('es-MX', { maximumFractionDigits: 1 });
const clock = new Intl.DateTimeFormat('es-MX', { timeStyle: 'medium' });

export function duration(ms) {
  if (!Number.isFinite(ms) || ms < 0) return '';
  if (ms < 100) return '< 0.1 s';
  if (ms < 1000) return seconds.format(ms / 1000) + ' s';
  const total = ms / 1000;
  if (total < 60) return seconds.format(total) + ' s';
  const min = Math.floor(total / 60);
  const rest = Math.round(total % 60);
  if (min < 60) return `${min} min ${rest} s`;
  return `${Math.floor(min / 60)} h ${min % 60} min`;
}

const span = (entry) => entry?.started && entry?.finished ? Date.parse(entry.finished) - Date.parse(entry.started) : NaN;

// ---------- Estados reales ----------
export function deriveStates(project, auto = false) {
  const T = project.timeline || {};
  const legacy = Object.keys(T).length === 0;
  const { status, phase } = project;
  const processing = status === 'processing';
  const failed = status === 'failed';
  const prepared = !!project.explanation;
  const conceptual = project.educational_package?.version === 3 || project.explanation?.verification?.status === 'conceptual';
  const s = {};

  const fromEntry = (key) => {
    const entry = T[key];
    if (!entry) return null;
    const interrupted = entry.state === 'running' && !processing;
    const state = interrupted ? 'failed' : entry.state in STATE_LABELS ? entry.state : 'pending';
    return { state, entry, interrupted };
  };

  s.receive = { state: 'done' };
  for (const key of PREPARE) {
    s[key] = fromEntry(key)
      || (prepared ? { state: conceptual && (key === 'solve' || key === 'verify') ? 'skipped' : 'done', legacy: true }
        : { state: 'pending' });
  }
  // Proyectos anteriores a la instrumentación: solo se conoce la etapa gruesa (0, 1 o 2).
  if (legacy && !prepared && phase === 'prepare' && (processing || failed)) {
    const here = ['interpret', 'solve', 'teach'][Math.min(project.stage, 2)];
    for (const key of PREPARE.slice(0, PREPARE.indexOf(here))) s[key] = { state: 'done', legacy: true };
    s[here] = { state: processing ? 'running' : 'failed', legacy: true };
  }
  if (phase === 'clarification') s.interpret = { ...s.interpret, state: 'waiting', clarification: true };
  // Un fallo fuera de una etapa medida se asigna a la primera que no terminó.
  if (failed && phase === 'prepare' && !PREPARE.some((key) => s[key].state === 'failed')) {
    const first = PREPARE.find((key) => !['done', 'skipped'].includes(s[key].state));
    if (first) s[first] = { ...s[first], state: 'failed' };
  }

  const interpret = s.interpret.state;
  s.tool = { state: interpret === 'waiting' ? 'done' : interpret, within: true };

  s.review_script = T.voice || AFTER_SCRIPT.includes(phase) ? { state: 'done', auto }
    : phase === 'script' && status === 'pending' ? { state: 'waiting' } : { state: 'pending' };

  s.voice = fromEntry('voice')
    || (project.narration_url ? { state: 'done', legacy: true }
      : phase === 'voice' && processing ? { state: 'running', legacy: true }
        : phase === 'voice' && failed ? { state: 'failed' } : { state: 'pending' });

  s.review_voice = T.render || ['render', 'complete'].includes(phase) ? { state: 'done', auto }
    : phase === 'narration' && status === 'pending' ? { state: 'waiting' } : { state: 'pending' };

  s.render = fromEntry('render')
    || (project.video_url && phase !== 'render' ? { state: 'done', legacy: true }
      : phase === 'render' && processing ? { state: 'running', legacy: true }
        : phase === 'render' && failed && !T.save_video ? { state: 'failed' } : { state: 'pending' });

  const saveVideo = fromEntry('save_video');
  const savePackage = fromEntry('save_package');
  if (status === 'completed') s.package = { state: 'done', entry: saveVideo?.entry };
  else if (saveVideo) s.package = saveVideo;
  else if (savePackage?.state === 'failed') s.package = savePackage;
  else s.package = { state: 'pending', partial: prepared };

  return s;
}

function callDetails(calls = []) {
  return calls.flatMap((call, index) => {
    const actual = call.reported_model || call.served_model || call.model || 'Sin respuesta';
    const requested = call.requested_model || call.sent_model || '—';
    const usage = [call.prompt_tokens, call.completion_tokens].filter(Number.isFinite);
    const report = [
      Number.isFinite(call.http_status) && 'HTTP ' + call.http_status,
      usage.length === 2 && usage.join(' entrada / ') + ' salida',
      Number.isFinite(call.cost) && '$' + call.cost.toFixed(8) + ' USD',
      Number.isFinite(call.latency_ms) && call.latency_ms + ' ms',
    ].filter(Boolean);
    return [['Llamada ' + (index + 1), (call.provider || 'OpenRouter') + ' · ' + requested + ' → ' + actual],
      ...(report.length ? [['Uso de la llamada', report.join(' · ')]] : [])];
  });
}

function current(states) {
  return ORDER.find((key) => ['running', 'waiting', 'failed'].includes(states[key].state)) || null;
}

// ---------- Componente ----------
export function createWorkflow({ root, panel, node, icon, link, animate, reduceMotion, easeOut, answersOf, onRetry }) {
  const canvas = root.querySelector('.wf-canvas');
  const wires = root.querySelector('.wf-wires');
  const summary = root.querySelector('#wf-summary');
  const panelBody = panel.querySelector('.wf-panel-body');
  const panelTitle = panel.querySelector('#wf-panel-title');
  const panelState = panel.querySelector('.wf-panel-state');
  let project = null;
  let states = {};
  let auto = false;
  let signature = '';
  let openKey = '';
  let ticker = 0;
  let previous = {};

  panel.querySelector('.wf-panel-close').addEventListener('click', () => panel.close());
  panel.addEventListener('click', (event) => { if (event.target === panel) panel.close(); });
  panel.addEventListener('close', () => {
    canvas.querySelector(`[data-key="${openKey}"] .wf-card`)?.focus();
    openKey = '';
  });
  new ResizeObserver(() => drawWires()).observe(canvas);

  function stateLine(key) {
    const st = states[key];
    if (st.clarification) return 'Falta un dato';
    if (key === 'review_script' || key === 'review_voice') {
      if (st.state === 'done') return st.auto ? 'Aprobado sin pausas' : 'Aprobado';
      if (st.state === 'waiting') return key === 'review_script' ? 'Espera tu revisión' : 'Espera tu aprobación';
    }
    if (key === 'package' && st.state === 'pending' && st.partial) return 'Materiales guardados';
    return STATE_LABELS[st.state];
  }

  function timeText(key) {
    const st = states[key];
    if (st.state === 'running' && st.entry?.started) return { since: st.entry.started };
    if (st.state !== 'done' && st.state !== 'failed') return null;
    if (st.within || st.entry?.inline) return null;
    const ms = span(st.entry);
    return Number.isFinite(ms) ? { text: duration(ms) } : null;
  }

  function actorShort(key) {
    const T = project.timeline || {};
    const interp = T.interpret?.info || project.explanation?.problem_spec;
    const pack = project.educational_package;
    switch (key) {
      case 'receive': return 'Servidor ExplicaMe';
      case 'interpret': return interp ? (interp.interpreter === 'openrouter' ? 'Agente intérprete · IA' : 'Lector local') : 'Agente intérprete';
      case 'tool': return 'Coordinador';
      case 'solve': return 'Python';
      case 'verify': return 'Verificador Python';
      case 'teach': {
        const provider = T.teach?.info?.provider || pack?.provider || (pack?.version === 3 ? 'openrouter' : null);
        return provider === 'openrouter' ? 'Agente redactor · IA' : provider ? 'Guía local' : 'Agente redactor';
      }
      case 'materials': return pack?.version === 3 ? 'Agente redactor · IA' : 'Python';
      case 'script': return 'Estudio y skills';
      case 'review_script': case 'review_voice': return 'Tú';
      case 'voice': {
        const voiceProv = project.timeline?.voice?.info?.provider ?? project.explanation?.narration?.mode;
        return voiceProv === 'elevenlabs' ? 'ElevenLabs' : 'Voz de Windows';
      }
      case 'render': return 'Chrome y FFmpeg';
      default: return 'SQLite local';
    }
  }

  function card(key) {
    const def = NODES[key];
    const st = states[key];
    const li = node('li', '', 'wf-node' + (def.gate ? ' wf-gate' : ''));
    li.dataset.key = key;
    li.dataset.state = st.state;
    const button = node('button', '', 'wf-card');
    button.type = 'button';
    button.setAttribute('aria-haspopup', 'dialog');
    const top = node('span', '', 'wf-top');
    const mark = node('span', '', 'wf-mark');
    mark.setAttribute('aria-hidden', 'true');
    if (st.state === 'done') mark.append(icon('check'));
    else if (st.state === 'failed') mark.textContent = '!';
    top.append(icon(def.icon), mark);
    const state = node('span', '', 'wf-state');
    if (st.state === 'running') state.append(workingArc());
    state.append(document.createTextNode(stateLine(key)));
    const time = timeText(key);
    if (time) {
      const t = node('span', time.text || '', 'wf-time');
      if (time.since) t.dataset.since = time.since;
      state.append(t);
    }
    if (def.gate) {
      button.append(top.firstChild, node('span', def.title, 'wf-title'), state);
    } else {
      button.append(top, node('span', def.title, 'wf-title'), node('span', actorShort(key), 'wf-actor'), state);
    }
    button.setAttribute('aria-label', `${def.title}: ${stateLine(key)}. Ver detalles`);
    if (key === current(states)) button.setAttribute('aria-current', 'step');
    button.addEventListener('click', () => open(key));
    li.append(button);
    return li;
  }

  function workingArc() {
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.setAttribute('viewBox', '0 0 26 14');
    svg.setAttribute('class', 'working-arc');
    svg.setAttribute('aria-hidden', 'true');
    const path = document.createElementNS(svg.namespaceURI, 'path');
    path.setAttribute('d', 'M1 13C7 -3 19 -3 25 13');
    const ball = document.createElementNS(svg.namespaceURI, 'circle');
    ball.setAttribute('r', '2.6');
    svg.append(path, ball);
    return svg;
  }

  // ---------- Conexiones ----------
  function wireState(from, to) {
    const a = states[from].state;
    const b = states[to].state;
    if (!['done', 'skipped'].includes(a)) return 'idle';
    if (['running', 'waiting'].includes(b)) return 'active';
    if (b === 'failed') return 'failed';
    return ['done', 'skipped'].includes(b) ? 'done' : 'idle';
  }

  function route(a, b, box, phaseTop) {
    const A = { l: a.left - box.left, r: a.right - box.left, t: a.top - box.top, b: a.bottom - box.top };
    const B = { l: b.left - box.left, r: b.right - box.left, t: b.top - box.top, b: b.bottom - box.top };
    const acx = (A.l + A.r) / 2;
    const bcx = (B.l + B.r) / 2;
    const r = 8;
    if (B.l >= A.r - 1) {
      // Siguiente fase a la derecha: codo horizontal por el canal entre columnas.
      const sy = (A.t + A.b) / 2;
      const ey = (B.t + B.b) / 2;
      const mx = (A.r + B.l) / 2;
      if (Math.abs(sy - ey) < 1) return { d: `M${A.r} ${sy}H${B.l}`, end: [B.l, ey], dir: 'right' };
      const dy = Math.sign(ey - sy) * Math.min(r, Math.abs(ey - sy) / 2);
      return {
        d: `M${A.r} ${sy}H${mx - r}Q${mx} ${sy} ${mx} ${sy + dy}V${ey - dy}Q${mx} ${ey} ${mx + r} ${ey}H${B.l}`,
        end: [B.l, ey], dir: 'right',
      };
    }
    if (B.t >= A.b - 1 && B.l < A.r && B.r > A.l) {
      // Misma columna: línea vertical.
      const x = Math.abs(acx - bcx) < 1 ? acx : Math.max(A.l, B.l) + 22;
      return { d: `M${x} ${A.b}V${B.t}`, end: [x, B.t], dir: 'down' };
    }
    // Nueva fila: baja, cruza por el canal entre filas y entra desde arriba.
    const gy = phaseTop - box.top - 10;
    const dx = Math.sign(bcx - acx) * r;
    return {
      d: `M${acx} ${A.b}V${gy - r}Q${acx} ${gy} ${acx + dx} ${gy}H${bcx - dx}Q${bcx} ${gy} ${bcx} ${gy + r}V${B.t}`,
      end: [bcx, B.t], dir: 'down',
    };
  }

  function drawWires(fresh = []) {
    if (!project || root.hidden || !canvas.offsetParent) return;
    const box = canvas.getBoundingClientRect();
    wires.setAttribute('viewBox', `0 0 ${box.width} ${box.height}`);
    wires.setAttribute('width', box.width);
    wires.setAttribute('height', box.height);
    const ns = wires.namespaceURI;
    const parts = [];
    for (let i = 0; i < ORDER.length - 1; i++) {
      const from = ORDER[i];
      const to = ORDER[i + 1];
      const a = canvas.querySelector(`[data-key="${from}"] .wf-card`);
      const b = canvas.querySelector(`[data-key="${to}"] .wf-card`);
      if (!a || !b) continue;
      const phaseTop = b.closest('.wf-phase').getBoundingClientRect().top;
      const { d, end, dir } = route(a.getBoundingClientRect(), b.getBoundingClientRect(), box, phaseTop);
      const g = document.createElementNS(ns, 'g');
      g.dataset.state = wireState(from, to);
      g.dataset.to = to;
      const path = document.createElementNS(ns, 'path');
      path.setAttribute('d', d);
      path.setAttribute('class', 'wf-wire');
      const head = document.createElementNS(ns, 'path');
      const [x, y] = end;
      head.setAttribute('d', dir === 'right' ? `M${x - 6} ${y - 4}L${x - 1} ${y}L${x - 6} ${y + 4}` : `M${x - 4} ${y - 6}L${x} ${y - 1}L${x + 4} ${y - 6}`);
      head.setAttribute('class', 'wf-head');
      g.append(path, head);
      parts.push(g);
    }
    wires.replaceChildren(...parts);
    if (!reduceMotion.matches) {
      for (const key of fresh) {
        const g = wires.querySelector(`g[data-to="${key}"]`);
        const path = g?.querySelector('.wf-wire');
        if (!path || g.dataset.state === 'idle') continue;
        // La conexión se traza hacia la etapa que acaba de empezar o terminar.
        const length = path.getTotalLength();
        path.style.strokeDasharray = `${length}`;
        animate(path, { strokeDashoffset: [length, 0] }, { duration: 0.34, ease: easeOut })
          .then(() => { path.style.strokeDasharray = ''; path.style.strokeDashoffset = ''; });
      }
    }
  }

  // ---------- Panel lateral ----------
  function section(title, ...content) {
    const box = node('section', '', 'wf-section');
    box.append(node('h3', title), ...content.filter(Boolean));
    return box;
  }

  function pairs(rows, data = false) {
    const dl = node('dl', '', 'wf-pairs' + (data ? ' wf-data' : ''));
    for (const [label, value, note] of rows) {
      const div = node('div');
      const dd = node('dd', String(value));
      if (note) dd.append(node('small', note));
      div.append(node('dt', label), dd);
      dl.append(div);
    }
    return dl;
  }

  function list(items, className = 'wf-list') {
    const ul = node('ul', '', className);
    ul.append(...items.map((item) => node('li', item)));
    return ul;
  }

  function given() {
    const spec = project.explanation?.problem_spec;
    const fmt = (value, unit) => (unit === '°' ? value + '°' : [value, unit].filter((x) => x !== null && x !== undefined && x !== '').join(' '));
    if (spec?.version === 2) {
      return Object.values(spec.inputs).map((d) => [d.label, fmt(d.value, d.unit), SOURCES[d.source] || d.source]);
    }
    if (spec) {
      const labels = { speed: 'Rapidez inicial', angle: 'Ángulo de lanzamiento', height: 'Altura inicial', gravity: 'Gravedad' };
      return Object.keys(labels).filter((k) => spec[k]).map((k) => [labels[k], fmt(spec[k].value, spec[k].unit), SOURCES[spec[k].source] || spec[k].source]);
    }
    const info = project.timeline?.interpret?.info;
    return (info?.inputs || []).map((d) => [d.label, fmt(d.value, d.unit), SOURCES[d.source] || d.source]);
  }

  function answers() {
    const steps = answersOf(project);
    if (steps.length) return steps.map((s) => `${s.title} = ${s.display}`);
    if (project.timeline?.solve?.info?.answers) return project.timeline.solve.info.answers;
    // Paquetes anteriores: los resultados pedidos están en el cálculo guardado.
    const unknowns = project.explanation?.problem_spec?.unknowns || [];
    return (project.explanation?.calculation?.steps || []).filter((s) => unknowns.includes(s.id))
      .map((s) => `${s.title} = ${seconds.format(s.value)}${s.unit === '°' ? '°' : ' ' + s.unit}`);
  }

  function interpreterInfo() {
    const info = project.timeline?.interpret?.info;
    const spec = project.explanation?.problem_spec;
    return { interpreter: info?.interpreter || spec?.interpreter, model: info?.model || spec?.interpreter_model,
      tool: info?.tool || spec?.tool, toolTitle: info?.tool_title || project.explanation?.topic || spec?.topic };
  }

  const here = (pane) => `#proyecto/${project.id}/${pane}`;

  function describe(key) {
    const T = project.timeline || {};
    const e = project.explanation;
    const pack = project.educational_package;
    const st = states[key];
    const d = { what: '', actor: '', inputs: [], results: [], links: [], warnings: [], tech: [] };
    const interp = interpreterInfo();
    switch (key) {
      case 'receive': {
        d.what = 'Guarda tu enunciado, tus preferencias y los archivos que adjuntaste como un proyecto nuevo de tu biblioteca.';
        d.actor = 'El servidor de ExplicaMe en tu computadora.';
        d.inputs = [['Enunciado', project.prompt.length > 220 ? project.prompt.slice(0, 220) + '…' : project.prompt],
          ...Object.entries(SETTINGS).map(([k, labels]) => [k === 'subject' ? 'Materia' : k === 'audience' ? 'Público' : k === 'format' ? 'Formato' : 'Estilo', labels[project.settings[k]] || project.settings[k]]),
          ['Archivos adjuntos', project.attachments.length ? project.attachments.map((f) => f.name).join(', ') : 'Ninguno']];
        d.results = ['Proyecto guardado en la base de datos local.'];
        d.time = { at: project.created_at };
        d.tech = [['Ruta', 'POST /api/projects'], ['Proyecto', project.id]];
        break;
      }
      case 'interpret': {
        d.what = 'Lee el enunciado y extrae los datos con sus unidades, lo que se pide y las suposiciones. No calcula nada.';
        d.actor = interp.interpreter === 'openrouter' ? `Agente intérprete con IA (OpenRouter${interp.model ? ', modelo ' + interp.model : ''}). Sus citas se comprueban contra el texto original.`
          : interp.interpreter === 'local' ? 'Lector local de ExplicaMe, sin IA. Reconoce los datos con reglas fijas.'
            : 'Agente intérprete con IA o lector local, según la configuración del servidor.';
        const statement = e?.source_text || project.prompt;
        d.inputs = [['Enunciado', statement.length > 220 ? statement.slice(0, 220) + '…' : statement]];
        const data = given();
        if (data.length) d.resultsPairs = data;
        if (st.clarification && project.clarification) d.warnings.push('Falta un dato: ' + project.clarification.question);
        d.tech = [['Intérprete', interp.interpreter || '—'], ['Modelo', interp.model || '—'],
          ...callDetails(T.interpret?.info?.calls)];
        break;
      }
      case 'tool': {
        d.what = 'Identifica qué método puede resolver el problema con los datos disponibles.';
        d.actor = 'El coordinador de ExplicaMe. ' + (interp.interpreter === 'openrouter' ? 'La IA propone la herramienta y el coordinador la acepta solo si coincide con el enunciado.' : 'La elección se hace con reglas locales.');
        d.inputs = [['Datos interpretados', given().length + ' magnitudes']];
        if (interp.toolTitle) d.results = [interp.toolTitle];
        const routing = T.interpret?.info;
        if (routing?.topic) d.results.push('Tema · ' + routing.topic);
        if (routing?.method) d.results.push('Método · ' + routing.method);
        d.within = 'Se decide dentro de la interpretación, en la misma llamada; no tiene un tiempo propio.';
        d.tech = [['Herramienta', interp.tool || '—']];
        break;
      }
      case 'solve': {
        d.what = 'Resuelve el problema con las fórmulas del modelo. Todas las cifras de tu paquete salen de este cálculo.';
        d.actor = 'Python, de forma determinista: la IA no hace operaciones.';
        d.inputsPairs = given();
        d.results = answers();
        if (st.state === 'skipped') d.within = T.solve?.info?.reason || 'Pregunta conceptual: no hay operaciones que calcular.';
        d.tech = [['Ecuaciones', T.solve?.info?.equations ?? e?.calculation?.steps?.length ?? '—'],
          ['Precisión', T.solve?.info?.exact ? 'exacta' : e?.verification?.precision || 'numérica']];
        break;
      }
      case 'verify': {
        d.what = 'Comprueba el resultado antes de usarlo: unidades, rangos y que las ecuaciones se cumplan.';
        d.actor = 'Verificador en Python.';
        const checks = e?.verification?.checks || [];
        d.results = checks.length ? checks.map((c) => c.charAt(0).toUpperCase() + c.slice(1))
          : T.verify?.info?.checks ? [T.verify.info.checks + ' comprobaciones superadas'] : [];
        if (T.verify?.inline) d.within = 'Estas comprobaciones se ejecutan dentro del mismo cálculo, así que no tienen un tiempo propio.';
        if (st.state === 'skipped') d.within = T.verify?.info?.reason || 'Pregunta conceptual: no hay resultado numérico que comprobar.';
        if (e) d.links.push(['Ver la verificación', here('verificacion')]);
        d.tech = [['Estado', T.verify?.info?.status || e?.verification?.status || '—']];
        break;
      }
      case 'teach': {
        const provider = T.teach?.info?.provider || pack?.provider || (pack?.version === 3 ? 'openrouter' : null);
        const model = T.teach?.info?.model || pack?.educator_model;
        d.what = 'Escribe la explicación en lenguaje claro para tu público, usando solo los resultados ya verificados.';
        d.actor = provider === 'openrouter' ? `Agente redactor con IA (OpenRouter${model ? ', modelo ' + model : ''}).`
          : provider === 'local' ? 'Guía local de ExplicaMe, sin IA.'
            : provider === 'local_fallback' ? 'Guía local de ExplicaMe, como respaldo.' : 'Agente redactor con IA o guía local, según la configuración.';
        if (provider === 'local_fallback') d.warnings.push('La redacción con IA no estuvo disponible o no pasó la validación; se usó la guía local.');
        if (pack?.normalized_fields?.length) d.warnings.push('ExplicaMe ajustó automáticamente algunos textos de la IA: ' + pack.normalized_fields.length + ' campos.');
        if (pack?.version === 3) d.warnings.push('Explicación conceptual: las respuestas son de la IA y no tienen verificación matemática.');
        d.inputs = [['Resultados verificados', answers().length ? answers().length + ' resultados' : 'Ninguno']];
        if (pack) d.results = [pack.summary || pack.theory?.overview].filter(Boolean);
        if (e) d.links.push(['Leer la explicación', here('explicacion')]);
        d.tech = [['Proveedor', provider || '—'], ['Modelo', model || '—'], ...callDetails(T.teach?.info?.calls)];
        break;
      }
      case 'materials': {
        d.what = 'Crea ejercicios parecidos, un cuestionario y tarjetas de estudio. Cada ejercicio se vuelve a resolver y verificar.';
        d.actor = pack?.version === 3 ? 'El agente redactor, en la misma respuesta de la lección.' : 'Python, con variaciones de tu problema.';
        const info = T.materials?.info;
        const counts = info?.exercises !== undefined ? info : pack ? { exercises: pack.exercises?.length, quiz: pack.quiz?.length, cards: pack.flashcards?.length } : null;
        if (counts) d.results = [`${counts.exercises ?? 0} ejercicios`, `${counts.quiz ?? 0} preguntas`, `${counts.cards ?? 0} tarjetas`];
        if (T.materials?.inline) d.within = 'Llegaron en la misma respuesta de la lección; no tienen un tiempo propio.';
        if (pack) d.links.push(['Ejercicios', here('ejercicios')], ['Cuestionario', here('cuestionario')], ['Tarjetas', here('tarjetas')]);
        break;
      }
      case 'script': {
        const studio = e?.studio;
        d.what = 'Escribe el guion de la narración y planifica las escenas del video.';
        const skills = studio?.skills ? Object.entries(studio.skills).filter(([, on]) => on).map(([name]) => name) : [];
        d.actor = 'Estudio de ExplicaMe' + (skills.length ? ', con las skills ' + skills.join(', ') + '.' : '.');
        if (e) d.results = [`${e.scenes?.length ?? T.script?.info?.scenes} escenas`, studio ? `${studio.words} palabras · ${studio.estimated_seconds} s estimados` : ''].filter(Boolean);
        else if (T.script?.info) d.results = [`${T.script.info.scenes} escenas`, `${T.script.info.words} palabras`];
        const rhythm = studio?.rhythm_source || T.script?.info?.rhythm;
        if (rhythm === 'local') d.warnings.push('El ritmo se calculó localmente porque la skill content-studio-pro no estaba disponible.');
        if (e) d.links.push(['Leer el guion', here('explicacion')]);
        d.tech = [['Ritmo', rhythm || '—']];
        break;
      }
      case 'review_script':
      case 'review_voice': {
        const script = key === 'review_script';
        d.what = script ? 'Lees el guion y lo apruebas antes de grabar la narración.' : 'Escuchas la narración y la apruebas antes de producir el video.';
        d.actor = st.auto ? 'Aprobación automática: elegiste producir sin pausas.' : 'Tú. ExplicaMe espera tu decisión.';
        const from = script ? T.save_package?.finished : T.voice?.finished;
        const to = script ? T.voice?.started : T.render?.started;
        if (from && to) d.time = { waited: Date.parse(to) - Date.parse(from) };
        if (st.state === 'waiting') d.links.push(script ? ['Leer el guion', here('explicacion')] : ['Escuchar la narración', here('explicacion')]);
        break;
      }
      case 'voice': {
        const vInfo = T.voice?.info || {};
        const service = vInfo.provider ?? e?.narration?.mode;
        const isEleven = service === 'elevenlabs';
        d.what = isEleven
          ? 'Genera la narración con ElevenLabs y sincroniza las marcas de tiempo reales con las escenas.'
          : 'Genera la narración de respaldo y las marcas de tiempo a partir del guion aprobado.';
        d.actor = isEleven
          ? `ElevenLabs (${vInfo.model || 'eleven_multilingual_v2'}), con marcas de tiempo reales.`
          : 'Voz en español de Windows (SAPI · Helena).';
        const inputs = [['Guion', e ? e.script.split(/\s+/).length + ' palabras' : '—']];
        if (vInfo.voice_id) inputs.push(['Voz', vInfo.voice_id]);
        else if (!isEleven && vInfo.model) inputs.push(['Voz', vInfo.model]);
        if (vInfo.optimizer) inputs.push(['Optimizador', vInfo.optimizer === 'openrouter' ? `IA (${vInfo.optimizer_model || 'Qwen4'})` : 'Normalización hablada']);
        d.inputs = inputs;
        if (project.narration_url || vInfo.duration) {
          const syncLabel = isEleven
            ? (vInfo.sync === 'normalized_alignment'
              ? 'Sincronización real (normalized_alignment)'
              : 'Sincronización real (alignment con marcas de tiempo)')
            : 'Sincronización estimada por sílabas';
          d.results = [
            isEleven ? 'Narración con ElevenLabs generada en WAV.' : 'Narración de respaldo guardada en WAV.',
            vInfo.duration ? `Duración: ${seconds.format(vInfo.duration)} s` : '',
            syncLabel,
            vInfo.fallback_from ? 'Alternativa Windows SAPI activada tras fallo de ElevenLabs' : '',
          ].filter(Boolean);
          d.links.push(['Escuchar la narración', here('explicacion')]);
        }
        d.tech = [
          ['Archivo', 'engine/voz/voz.wav'],
          ['Sincronización', isEleven ? 'ElevenLabs with-timestamps → timeline.json' : 'timeline.json (sílabas)'],
        ];
        break;
      }
      case 'render': {
        const info = T.render?.info;
        d.what = 'Dibuja las escenas, las sincroniza con la narración y codifica el MP4. Después revisa su duración y tamaño.';
        d.actor = 'Motor de video local (Chrome sin ventana) y FFmpeg.';
        d.inputs = [['Presentación', SETTINGS.format[project.settings.format]], ['Escenas', e?.scenes?.length ?? '—']];
        const secs = info?.seconds ?? project.video_seconds;
        if (project.video_url || info) d.results = [`MP4 de ${seconds.format(secs)} s`, info?.size ? info.size.join(' × ') + ' px' : ''].filter(Boolean);
        if (project.video_url) {
          d.links.push(['Ver la lección en video', here('video')]);
          for (const [orientation, url] of Object.entries(project.video_formats || {})) {
            d.links.push([orientation === 'vertical' ? 'Descargar vertical' : 'Descargar horizontal', url]);
          }
        }
        d.tech = [['Registro', 'render.log'], ['Comprobación', 'ffprobe: audio y video']];
        break;
      }
      default: {
        d.what = 'Guarda el paquete educativo y el video en tu biblioteca local para que puedas volver a ellos.';
        d.actor = 'Base de datos SQLite y carpeta del proyecto, en tu computadora.';
        const rows = [];
        if (T.save_package) rows.push(['Materiales', T.save_package.finished ? 'guardados ' + clock.format(new Date(T.save_package.finished)) : 'guardando']);
        else if (e) rows.push(['Materiales', 'guardados']);
        if (project.video_url) rows.push(['Video', T.save_video?.finished ? 'guardado ' + clock.format(new Date(T.save_video.finished)) : 'guardado']);
        else rows.push(['Video', 'pendiente']);
        d.resultsPairs = rows;
        if (project.status === 'completed') {
          d.links.push(['Abrir la lección en video', here('video')], ['Solución', here('solucion')], ['Resumen', here('resumen')]);
          if (pack && pack.version !== 3) d.links.push(['Ejercicios', here('ejercicios')]);
        }
        d.entries = [T.save_package, T.save_video].filter(Boolean);
      }
    }
    if (st.state === 'failed') {
      d.warnings.unshift(st.interrupted ? 'Se interrumpió mientras trabajaba (por ejemplo, si el servidor se reinició).' : project.error || 'Esta etapa no terminó.');
    }
    return d;
  }

  function timeSection(key, d) {
    const st = states[key];
    const entry = st.entry;
    const rows = [];
    if (d.time?.at) rows.push(['Recibido', new Date(d.time.at).toLocaleString('es-MX')]);
    if (d.time?.waited !== undefined) rows.push(['Tiempo de espera', duration(d.time.waited)]);
    if (d.within) return section('Tiempo de ejecución', node('p', d.within));
    if (entry?.inline) return section('Tiempo de ejecución', node('p', 'Sin tiempo propio: llegó dentro de la etapa anterior.'));
    if (d.entries) {
      for (const [label, en] of [['Materiales', project.timeline?.save_package], ['Video', project.timeline?.save_video]]) {
        if (en?.finished && en?.started) rows.push([label, duration(span(en))]);
      }
    } else if (entry?.started) {
      rows.push(['Empezó', clock.format(new Date(entry.started))]);
      if (entry.finished) rows.push(['Terminó', clock.format(new Date(entry.finished))], ['Duración', duration(span(entry))]);
      else {
        const p = node('p');
        const t = node('span', duration(Date.now() - Date.parse(entry.started)));
        t.dataset.since = entry.started;
        p.append('En curso desde hace ', t);
        return section('Tiempo de ejecución', pairs(rows), p);
      }
    }
    if (!rows.length) {
      const legacy = st.legacy || !Object.keys(project.timeline || {}).length;
      const note = legacy ? 'No registrado: este proyecto se creó antes de medir los tiempos por etapa.' : st.state === 'pending' ? 'Todavía no empieza.' : 'Sin registro de tiempo.';
      return section('Tiempo de ejecución', node('p', note));
    }
    return section('Tiempo de ejecución', pairs(rows));
  }

  function fillPanel(key) {
    const def = NODES[key];
    const st = states[key];
    const d = describe(key);
    panelTitle.textContent = def.title;
    panelState.textContent = stateLineFull(key);
    panelState.dataset.state = st.state;
    const parts = [section('Qué hace', node('p', d.what)), section('Quién interviene', node('p', d.actor))];
    if (d.inputsPairs?.length) parts.push(section('Datos de entrada', pairs(d.inputsPairs, true)));
    else if (d.inputs.length) parts.push(section('Datos de entrada', pairs(d.inputs)));
    const result = [];
    if (d.resultsPairs?.length) result.push(pairs(d.resultsPairs, key === 'interpret'));
    if (d.results.length) result.push(list(d.results, key === 'solve' ? 'wf-list wf-data' : 'wf-list'));
    if (d.links.length) {
      const nav = node('p', '', 'wf-links');
      nav.append(...d.links.map(([text, href]) => link(text, href, 'text-link')));
      result.push(nav);
    }
    if (result.length) parts.push(section('Resultado', ...result));
    else if (!def.gate) parts.push(section('Resultado', node('p', st.state === 'done' ? 'Terminado sin datos adicionales.' : 'Aparecerá cuando la etapa termine.', 'wf-muted')));
    parts.push(timeSection(key, d));
    if (d.warnings.length) {
      const box = section(st.state === 'failed' ? 'Qué pasó' : 'Avisos', list(d.warnings, 'wf-list wf-warn'));
      box.dataset.tone = st.state === 'failed' ? 'failed' : 'warning';
      if (st.state === 'failed' && project.status === 'failed' && onRetry) {
        const retry = node('button', 'Volver a intentar esta etapa', 'button primary');
        retry.type = 'button';
        retry.addEventListener('click', async () => {
          retry.disabled = true;
          try { await onRetry(project); panel.close(); } finally { retry.disabled = false; }
        });
        box.append(retry);
      }
      parts.push(box);
    }
    const tech = [...d.tech, ['Etapa', key]];
    if (st.entry?.started) tech.push(['Inicio (UTC)', st.entry.started]);
    if (st.entry?.finished) tech.push(['Fin (UTC)', st.entry.finished]);
    const details = node('details', '', 'disclosure wf-tech');
    const summaryEl = node('summary', 'Detalles técnicos ');
    const chevron = icon('down');
    chevron.classList.add('chevron');
    summaryEl.append(chevron);
    details.append(summaryEl, pairs(tech));
    parts.push(details);
    const keepOpen = panelBody.querySelector('.wf-tech')?.open;
    panelBody.replaceChildren(...parts);
    if (keepOpen) details.open = true;
  }

  function stateLineFull(key) {
    const line = stateLine(key);
    const time = timeText(key);
    return time?.text ? `${line} · ${time.text}` : line;
  }

  function open(key) {
    openKey = key;
    fillPanel(key);
    if (!panel.open) panel.showModal();
    tick();
  }

  // Cuenta real del tiempo transcurrido de la etapa en curso (no es progreso).
  function tick() {
    clearInterval(ticker);
    const update = () => {
      for (const el of document.querySelectorAll('#workflow [data-since], #wf-panel [data-since]')) {
        el.textContent = duration(Date.now() - Date.parse(el.dataset.since));
      }
    };
    update();
    if (document.querySelector('#workflow [data-since], #wf-panel [data-since]')) ticker = setInterval(update, 1000);
  }

  function writeSummary() {
    const keys = ORDER;
    const done = keys.filter((k) => ['done', 'skipped'].includes(states[k].state)).length;
    const here = current(states);
    const total = Object.values(project.timeline || {}).reduce((sum, en) => sum + (en.inline ? 0 : span(en) || 0), 0);
    let text;
    if (project.status === 'completed') {
      text = `Las ${keys.length} etapas terminaron.` + (total ? ` Tiempo de trabajo medido: ${duration(total)}.` : '');
    } else if (here) {
      const st = states[here];
      const verb = st.state === 'running' ? 'Trabajando en' : st.state === 'failed' ? 'Se detuvo en' : 'Esperando en';
      text = `${done} de ${keys.length} etapas completadas. ${verb}: ${NODES[here].title.toLowerCase()}.`;
    } else {
      text = `${done} de ${keys.length} etapas completadas.`;
    }
    summary.textContent = text;
  }

  function render(next, isAuto) {
    project = next;
    auto = isAuto;
    states = deriveStates(project, auto);
    const sig = ORDER.map((k) => k + ':' + states[k].state + ':' + stateLine(k) + ':' + (timeText(k)?.text || '') + ':' + actorShort(k)).join('|');
    const first = !signature;
    const fresh = first ? [] : ORDER.filter((k) => previous[k] && previous[k] !== states[k].state && ['done', 'running', 'waiting'].includes(states[k].state));
    previous = Object.fromEntries(ORDER.map((k) => [k, states[k].state]));
    root.dataset.status = project.status;
    writeSummary();
    if (sig !== signature) {
      signature = sig;
      const phases = PHASES.map((phase) => {
        const li = node('li', '', 'wf-phase');
        li.dataset.phase = phase.key;
        const ol = node('ol', '', 'wf-nodes');
        ol.append(...phase.nodes.map(card));
        const done = phase.nodes.every((k) => ['done', 'skipped'].includes(states[k].state));
        li.dataset.done = done;
        li.append(node('h3', phase.label, 'wf-phase-name'), ol);
        return li;
      });
      canvas.querySelector('.wf-phases').replaceChildren(...phases);
      requestAnimationFrame(() => drawWires(fresh));
      if (!first && !reduceMotion.matches) {
        for (const key of fresh) {
          const mark = canvas.querySelector(`[data-key="${key}"] .wf-card`);
          if (mark) animate(mark, { opacity: [0.6, 1], transform: ['scale(0.98)', 'scale(1)'] }, { duration: 0.22, ease: easeOut });
        }
      }
    }
    if (panel.open && openKey) fillPanel(openKey);
    tick();
  }

  function reset() {
    signature = '';
    previous = {};
    project = null;
    clearInterval(ticker);
    if (panel.open) panel.close();
    canvas.querySelector('.wf-phases').replaceChildren();
    wires.replaceChildren();
  }

  return { render, reset, redraw: () => drawWires() };
}
