import { animate, stagger } from './vendor/motion.min.js';
import { studyMaterials } from './study.js';
import { createTrajectoryFigure } from './figure.js';
import { createWorkflow } from './workflow.js';

const $ = (id) => document.getElementById(id);
const study = studyMaterials(node, icon);
const createForm = $('create-form');
const prompt = $('prompt');
const views = ['create-view', 'history-view', 'project-view'];
const reduceMotion = matchMedia('(prefers-reduced-motion: reduce)');
const easeOut = [0.23, 1, 0.32, 1];
const icons = '/static/assets/icons.svg';

// Etapas reales del backend: prepare (0 interpretar, 1 calcular y verificar, 2 guion) → voice (3) → render (4).
const steps = ['Entender el problema', 'Calcular y verificar', 'Preparar materiales y guion', 'Grabar la narración', 'Producir el video'];
const tasks = [
  { key: 'interpret', step: 0, title: 'Interpretar el enunciado', actor: 'Intérprete' },
  { key: 'compute', step: 1, title: 'Calcular con Python', actor: 'Python' },
  { key: 'verify', step: 1, title: 'Verificar por separado', actor: 'Verificador' },
  { key: 'teach', step: 2, title: 'Preparar los materiales y el guion', actor: 'ExplicaMe' },
  { key: 'voice', step: 3, title: 'Grabar la narración', actor: 'ElevenLabs' },
  { key: 'render', step: 4, title: 'Producir el video', actor: 'Motor de video y FFmpeg' },
];
const materials = [
  { key: 'produccion', label: 'Producción', icon: 'production' },
  { key: 'video', label: 'Lección en video', icon: 'play' },
  { key: 'solucion', label: 'Solución paso a paso', icon: 'equation' },
  { key: 'explicacion', label: 'Explicación', icon: 'text' },
  { key: 'resumen', label: 'Resumen', icon: 'summary' },
  { key: 'ejercicios', label: 'Ejercicios similares', icon: 'pen', study: true },
  { key: 'cuestionario', label: 'Cuestionario', icon: 'quiz', study: true },
  { key: 'tarjetas', label: 'Tarjetas de estudio', icon: 'cards', study: true },
  { key: 'verificacion', label: 'Verificación', icon: 'shield' },
];
const sources = {
  local: 'Guía local de ExplicaMe',
  local_fallback: 'Se usó la guía local porque la redacción remota no estuvo disponible o no pasó la validación.',
  openrouter: 'Redacción con IA mediante OpenRouter',
};
function studySource(pack) {
  if (pack.version === 3) return 'Lección y respuestas de IA · sin verificación matemática.';
  if (!pack.normalized_fields?.length) return sources[pack.provider];
  const labels = {overview: 'la teoría', summary: 'el resumen', notes: 'las explicaciones', narration: 'el guion',
    cards: 'las tarjetas', quiz: 'el cuestionario', practice: 'los ejercicios', hook: 'la apertura',
    concept: 'el concepto', takeaway: 'la síntesis', hint: 'la pista'};
  const sections = new Set(pack.normalized_fields.map(field => labels[field.split('.')[0]]).filter(Boolean));
  return `${sources[pack.provider]}. ExplicaMe ajustó automáticamente ${new Intl.ListFormat('es').format(sections)}.`;
}
const examples = {
  horizontal: 'Un lanzador de béisbol arroja una pelota horizontalmente desde un barranco a 9 m/s. ¿Qué distancia horizontal y vertical recorre a los 1.5 segundos de caída?',
  algebra: 'Resuelve 3x + 7 = 22.',
  ball: 'Una pelota sale del suelo a 20 m/s con un ángulo de 40°. Calcula el tiempo de vuelo, la altura máxima y el alcance.',
  height: 'Una piedra se lanza desde una altura de 5 metros a 15 m/s con un ángulo de 35°. ¿Cuánto tarda en caer y a qué distancia llega?',
};
const statusLabels = { pending: 'Pendiente', processing: 'En proceso', completed: 'Terminado', failed: 'Requiere atención' };
const audienceLabels = { students: 'estudiantes', general: 'público general', advanced: 'nivel avanzado' };
const unknownLabels = {
  vx: 'velocidad horizontal', vy0: 'velocidad vertical inicial', t_apex: 'tiempo hasta el punto más alto',
  h_max: 'altura máxima', t_flight: 'tiempo de vuelo', range: 'alcance', impact_speed: 'rapidez al aterrizar',
  impact_angle_deg: 'ángulo de impacto',
};
const givenLabels = { speed: ['Rapidez inicial', 'v₀'], angle: ['Ángulo de lanzamiento', 'θ'], height: ['Altura de lanzamiento', 'h₀'], gravity: ['Gravedad', 'g'] };
const formatDate = new Intl.DateTimeFormat('es-MX', { dateStyle: 'medium' });
const formatTime = new Intl.DateTimeFormat('es-MX', { dateStyle: 'medium', timeStyle: 'short' });
const number = new Intl.NumberFormat('es-MX', { maximumFractionDigits: 2 });
const withUnit = (value, unit) => number.format(value) + (unit === '°' ? '°' : ' ' + unit);
const fixed = new Intl.NumberFormat('es-MX', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const filePicks = [
  { key: 'video', input: $('video-file'), button: $('pick-video'), files: [], count: 1, limit: 50 },
  { key: 'materials', input: $('material-files'), button: $('pick-materials'), files: [], count: 3, limit: 10 },
];

let routeVersion = 0;
let pollTimer;
let openedProject = '';
let startingError = null;
let firstRoute = true;
let currentProject = null;
let pendingStatement = '';
let inViewTransition = false;
let shownDetails = new Set();
const autoBusy = new Set();
const workflow = createWorkflow({
  root: $('workflow'), panel: $('wf-panel'), node, icon, link, animate, reduceMotion, easeOut,
  answersOf: (project) => answersOf(project),
  onRetry: async (project) => {
    const version = routeVersion;
    showError('project-error', '');
    try {
      await generate(project.id, project.phase);
      if (routeVersion === version) await showProject(project.id, version, true);
    } catch (error) {
      if (routeVersion === version) showError('project-error', error.message);
      throw error;
    }
  },
});
const resultFigure = createTrajectoryFigure(document.querySelector('[data-figure="result"]'), { label: 'Figura 1' });

function node(tag, text, className) {
  const element = document.createElement(tag);
  if (text) element.textContent = text;
  if (className) element.className = className;
  return element;
}

function icon(name) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  const use = document.createElementNS(svg.namespaceURI, 'use');
  use.setAttribute('href', icons + '#' + name);
  svg.setAttribute('aria-hidden', 'true');
  svg.append(use);
  return svg;
}

function link(text, href, className) {
  const a = node('a', text, className);
  a.href = href;
  return a;
}

function showError(id, message) {
  const element = $(id);
  element.textContent = message || '';
  element.hidden = !message;
}

async function api(path, options = {}) {
  let response;
  try {
    response = await fetch('/api' + path, { cache: 'no-store', ...options });
  } catch {
    throw new Error('Se perdió la conexión con ExplicaMe. Inténtalo de nuevo.');
  }
  const result = await response.json().catch(() => null);
  if (!response.ok) throw new Error(result?.detail || 'Ocurrió un error. Inténtalo de nuevo.');
  return result;
}

// ---------- Producción sin pausas (preferencia local por proyecto) ----------
function autoProjects() {
  try { return new Set(JSON.parse(localStorage.getItem('explicame-auto') || '[]')); } catch { return new Set(); }
}
function setAuto(id) {
  const set = autoProjects();
  set.add(id);
  try { localStorage.setItem('explicame-auto', JSON.stringify([...set].slice(-50))); } catch { /* sin almacenamiento */ }
}

// ---------- Portada: diagrama problema → paquete ----------
const spread = document.querySelector('.spread');
const links = spread.querySelector('.spread-links');
let spreadPlayed = false;

function drawLinks() {
  const box = spread.getBoundingClientRect();
  if (!box.width) return [];
  const slip = spread.querySelector('.slip').getBoundingClientRect();
  const items = [...spread.querySelectorAll('[data-artifact]')];
  links.replaceChildren();
  const besides = items.length && items[0].getBoundingClientRect().left > slip.right + 20;
  links.classList.toggle('is-off', !besides);
  if (!besides) return [];
  links.setAttribute('viewBox', `0 0 ${box.width} ${box.height}`);
  const x0 = slip.right - box.left;
  const y0 = slip.top - box.top + slip.height / 2;
  const nearest = Math.min(...items.map((item) => item.getBoundingClientRect().left));
  // Solo se conectan los materiales de la columna más cercana; el resto se lee por proximidad.
  return items.filter((item) => item.getBoundingClientRect().left - nearest < 8).map((item) => {
    const r = item.getBoundingClientRect();
    const x1 = r.left - box.left - 6;
    const y1 = r.top - box.top + Math.min(32, r.height / 2);
    const mid = x0 + (x1 - x0) * 0.55;
    const path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
    path.setAttribute('d', `M${x0 + 6} ${y0}C${mid} ${y0} ${mid} ${y1} ${x1} ${y1}`);
    path.setAttribute('pathLength', '1');
    links.append(path);
    return path;
  });
}

function playSpread() {
  const paths = drawLinks();
  if (spreadPlayed || reduceMotion.matches) return;
  spreadPlayed = true;
  const items = spread.querySelectorAll('[data-artifact]');
  // Una sola entrada: la ficha guía, las líneas salen de ella y los materiales llegan en ola.
  animate(spread.querySelector('.spread-source'), { opacity: [0, 1], transform: ['translateY(10px)', 'translateY(0)'] }, { duration: 0.5, ease: easeOut });
  if (paths.length) {
    animate(paths, { strokeDashoffset: [1, 0] }, { duration: 0.6, delay: stagger(0.06, { startDelay: 0.25 }), ease: [0.77, 0, 0.175, 1] });
  }
  animate(items, { opacity: [0, 1], transform: ['translateY(14px)', 'translateY(0)'] },
    { duration: 0.55, delay: stagger(0.08, { startDelay: 0.35, ease: 'easeOut' }), ease: easeOut });
}

if (!reduceMotion.matches) spread.classList.add('is-waiting');
new IntersectionObserver((entries, observer) => {
  if (entries.some((entry) => entry.isIntersecting)) {
    spread.classList.remove('is-waiting');
    playSpread();
    observer.disconnect();
  }
}, { threshold: 0.15 }).observe(spread);
new ResizeObserver(() => { if (!$('create-view').hidden) drawLinks(); }).observe(spread);

$('start-brief').addEventListener('click', () => {
  $('brief').scrollIntoView({ behavior: reduceMotion.matches ? 'auto' : 'smooth', block: 'start' });
  prompt.focus({ preventScroll: true });
});

// ---------- Encargo ----------
function updateCounter() {
  const counter = $('counter');
  counter.hidden = prompt.value.length < 3600;
  counter.textContent = number.format(prompt.value.length) + ' / 4,000';
  prompt.setCustomValidity('');
  prompt.removeAttribute('aria-invalid');
}

prompt.addEventListener('input', updateCounter);
prompt.addEventListener('invalid', (event) => {
  event.preventDefault();
  prompt.setAttribute('aria-invalid', 'true');
  showError('create-error', 'Escribe un enunciado de entre 3 y 4,000 caracteres.');
  prompt.focus();
});

function radioLabel(name) {
  const input = document.querySelector(`input[name="${name}"]:checked`);
  return input ? input.parentElement.textContent.trim() : '';
}

function updatePreferenceSummary() {
  const format = document.querySelector('input[name="format"]:checked')?.value === 'landscape' ? 'video horizontal' : 'video vertical';
  const auto = document.querySelector('input[name="review-mode"]:checked')?.value === 'auto';
  const byAudience = document.querySelector('input[name="level"]:checked').value === 'auto';
  $('pref-summary').textContent = [radioLabel(byAudience ? 'audience' : 'level'), format, radioLabel('style').toLowerCase()].join(', ')
    + (auto ? ', sin pausas' : '');
}
document.querySelectorAll('.preferences input').forEach((input) => input.addEventListener('change', updatePreferenceSummary));

const preferences = $('settings-panel');
preferences.addEventListener('toggle', () => {
  if (preferences.open) {
    animate(preferences.querySelector('.pref-body'), reduceMotion.matches
      ? { opacity: [0, 1] }
      : { opacity: [0, 1], transform: ['translateY(-6px)', 'translateY(0)'] }, { duration: 0.2, ease: easeOut });
  }
});

function setExample(text, subject) {
  prompt.value = text;
  const selected = createForm.elements.subject;
  if (selected.value !== 'auto') selected.value = subject;
  updateCounter();
  showError('create-error', '');
  prompt.focus();
}

const catalog = $('tool-catalog');
catalog.addEventListener('toggle', async () => {
  const list = $('tool-list');
  if (!catalog.open || list.children.length) return;
  try {
    const { tools, concepts } = await api('/projects/capabilities');
    list.replaceChildren();
    if (concepts) list.append(node('p', 'También puedes preguntar por conceptos de física o matemáticas. La IA explica las ideas sin certificar cálculos.', 'field-help'));
    for (const [subject, label] of [['math', 'Matemáticas'], ['physics', 'Física'], ['chemistry', 'Química']]) {
      const group = node('div', '', 'examples');
      for (const tool of tools.filter(t => t.subject === subject)) {
        const button = node('button', tool.title, 'example');
        button.type = 'button';
        button.addEventListener('click', () => {
          catalog.open = false;
          setExample(tool.example, subject);
        });
        group.append(button);
      }
      list.append(node('h3', label, 'sub-title'), group);
    }
  } catch (error) {
    list.textContent = error.message;
  }
});
document.querySelectorAll('[data-example]').forEach((button) => {
  button.addEventListener('click', () => {
    setExample(examples[button.dataset.example], button.dataset.example === 'algebra' ? 'math' : 'physics');
  });
});

function renderFiles() {
  const list = $('selected-files');
  list.replaceChildren();
  for (const picker of filePicks) {
    for (const [index, file] of picker.files.entries()) {
      const remove = node('button', '', 'file-remove');
      remove.type = 'button';
      remove.setAttribute('aria-label', 'Quitar ' + file.name);
      remove.append(icon('close'));
      remove.addEventListener('click', () => {
        picker.files.splice(index, 1);
        showError('create-error', '');
        renderFiles();
        picker.button.focus();
      });
      const item = node('li');
      item.append(icon(picker.key === 'video' ? 'video' : 'document'), node('span', file.name), remove);
      list.append(item);
    }
  }
  list.hidden = list.childElementCount === 0;
  $('file-note').hidden = list.hidden;
  prompt.required = !filePicks.some(p => p.key === 'materials' && p.files.length);
  prompt.setCustomValidity('');
}

for (const picker of filePicks) {
  picker.button.addEventListener('click', () => picker.input.click());
  picker.input.addEventListener('change', () => {
    const selection = [...picker.input.files];
    const keep = picker.key === 'video' ? [] : picker.files;
    const next = [...keep, ...selection.filter((file) => !keep.some(
      (previous) => previous.name === file.name && previous.size === file.size,
    ))];
    picker.input.value = '';
    if (!selection.length) return;
    if (next.length > picker.count || selection.some((file) => file.size === 0 || file.size > picker.limit * 1024 * 1024)) {
      showError('create-error', picker.count === 1
        ? 'Elige un video de hasta 50 MB.'
        : 'Puedes adjuntar hasta tres archivos de 10 MB cada uno.');
      return;
    }
    picker.files = next;
    showError('create-error', '');
    renderFiles();
  });
}

async function generate(id, action) {
  return api('/projects/' + id + '/generate', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ action }),
  });
}

function resetBrief() {
  createForm.reset();
  $('review-form').reset();
  preferences.open = false;
  for (const picker of filePicks) picker.files = [];
  updateCounter();
  updatePreferenceSummary();
  renderFiles();
}

createForm.addEventListener('submit', async (event) => {
  event.preventDefault();
  const button = $('create-button');
  if (button.disabled) return;
  if (prompt.value.trim().length < 3 && (prompt.required || prompt.value.trim())) {
    prompt.setCustomValidity('Escribe al menos 3 caracteres o adjunta el ejercicio.');
    prompt.reportValidity();
    return;
  }
  const form = new FormData(createForm);
  const auto = document.querySelector('input[name="review-mode"]:checked')?.value === 'auto';
  form.set('auto_produce', String(auto));
  for (const picker of filePicks) {
    form.delete(picker.key);
    for (const file of picker.files) form.append(picker.key, file);
    picker.button.disabled = true;
  }
  button.disabled = true;
  showError('create-error', '');
  button.setAttribute('aria-busy', 'true');
  $('send-status').textContent = 'Guardando tu encargo…';
  try {
    const project = await api('/projects', { method: 'POST', body: form });
    if (auto) setAuto(project.id);
    try {
      await generate(project.id, 'prepare');
    } catch (error) {
      startingError = { id: project.id, message: error.message };
    }
    pendingStatement = project.prompt;
    goToProject(project.id);
  } catch (error) {
    showError('create-error', error.message);
  } finally {
    button.disabled = false;
    button.removeAttribute('aria-busy');
    $('send-status').textContent = '';
    for (const picker of filePicks) picker.button.disabled = false;
  }
});

// El enunciado viaja de la mesa de encargo a la cabecera del proyecto.
function goToProject(id) {
  const sheet = document.querySelector('.problem-sheet');
  const statement = $('original');
  const change = () => {
    sheet.classList.remove('vt-encargo');
    history.pushState(null, '', '#proyecto/' + id);
    resetBrief();
    onRoute();
    statement.classList.add('vt-encargo');
  };
  if (!document.startViewTransition || reduceMotion.matches) {
    change();
    statement.classList.remove('vt-encargo');
    return;
  }
  sheet.classList.add('vt-encargo');
  inViewTransition = true;
  const transition = document.startViewTransition(change);
  transition.finished.finally(() => {
    inViewTransition = false;
    statement.classList.remove('vt-encargo');
  });
}

// ---------- Portadas de paquetes (recientes y biblioteca) ----------
function hasExplanation(project) {
  return ['script', 'voice', 'narration', 'render', 'complete'].includes(project.phase);
}

function outcome(project) {
  if (project.video_url) return project.has_package ? 'Paquete completo' : 'Video listo';
  if (project.status === 'processing') return 'En producción';
  if (project.status === 'failed') return 'Un paso necesita atención';
  if (project.phase === 'script') return 'Guion por revisar';
  if (project.phase === 'narration') return 'Narración por aprobar';
  if (project.phase === 'clarification') return 'Falta un dato';
  return 'Por empezar';
}

function statusBadge(status) {
  const badge = node('span', statusLabels[status] || status, 'status');
  badge.dataset.status = status;
  return badge;
}

function cover(project) {
  const item = node('li');
  const a = node('a', '', 'cover');
  a.href = '#proyecto/' + project.id;
  a.dataset.status = project.status;
  const head = node('div', '', 'cover-head');
  head.append(node('span', project.topic, 'cover-topic'), statusBadge(project.status));
  const date = node('time', formatTime.format(new Date(project.created_at)), 'cover-date');
  date.dateTime = project.created_at;
  const ready = hasExplanation(project);
  const contents = node('ul', '', 'cover-materials');
  contents.setAttribute('aria-label', 'Materiales');
  for (const [label, name, on] of [
    ['Video', 'play', !!project.video_url], ['Solución', 'equation', ready], ['Explicación', 'text', ready],
    ['Resumen', 'summary', ready], ...(project.has_package ? [['Práctica', 'pen', true]] : []), ['Verificación', 'shield', ready],
  ]) {
    const li = node('li', '', on ? 'is-ready' : '');
    li.append(icon(name), node('span', label));
    if (!on) li.append(node('span', ' (pendiente)', 'visually-hidden'));
    contents.append(li);
  }
  a.append(head, node('h3', project.title, 'cover-title'), node('p', outcome(project), 'cover-outcome'), contents, date);
  item.append(a);
  return item;
}

function showRecents(projects) {
  const section = document.querySelector('.recents');
  const items = projects.slice(0, 3).map(cover);
  $('recent-list').replaceChildren(...items);
  section.hidden = items.length === 0;
}

async function refreshRecents(version) {
  try {
    const projects = await api('/projects');
    if (version === routeVersion) showRecents(projects);
  } catch {
    // Los recientes son opcionales; la biblioteca permite reintentar.
  }
}

async function showHistory(version) {
  const content = $('history-content');
  content.replaceChildren(node('p', 'Cargando proyectos…', 'loading-line'));
  try {
    const projects = await api('/projects');
    if (version !== routeVersion) return;
    showRecents(projects);
    if (projects.length) {
      const list = node('ul', '', 'covers library');
      list.append(...projects.map(cover));
      content.replaceChildren(list);
    } else {
      const empty = node('div', '', 'empty');
      empty.append(node('h2', 'Todavía no tienes proyectos'),
        node('p', 'Cada problema que encargues queda aquí como un paquete: video, solución, explicación y verificación.'),
        link('Crear mi primera experiencia', '#crear', 'button primary'));
      content.replaceChildren(empty);
    }
  } catch (error) {
    if (version !== routeVersion) return;
    const retry = node('button', 'Volver a cargar', 'button secondary');
    retry.type = 'button';
    retry.addEventListener('click', () => showHistory(version));
    const panel = node('div', '', 'empty');
    panel.append(node('p', error.message, 'error'), retry);
    content.replaceChildren(panel);
  }
}

// ---------- Proyecto: estado real ----------
function progressOf(project) {
  const byPhase = { draft: 0, prepare: Math.min(project.stage, 2), clarification: 0, script: 2, voice: 3, narration: 3, render: 4, complete: 5 };
  const current = project.status === 'completed' ? 5 : byPhase[project.phase] ?? Math.min(project.stage, 4);
  let state = 'working';
  let label = 'En proceso';
  if (project.status === 'failed') [state, label] = ['failed', 'Requiere atención'];
  else if (project.phase === 'clarification') [state, label] = ['waiting', 'Falta un dato'];
  else if (project.phase === 'script' && project.status !== 'processing') [state, label] = ['waiting', 'Espera tu revisión'];
  else if (project.phase === 'narration' && project.status !== 'processing') [state, label] = ['waiting', 'Espera tu aprobación'];
  else if (project.phase === 'draft' && project.status !== 'processing') [state, label] = ['todo', 'Listo para empezar'];
  return { current, state, label };
}

function materialState(project, key) {
  const { current, state } = progressOf(project);
  const ready = !!project.explanation;
  switch (key) {
    case 'produccion':
      if (project.status === 'completed') return ['ready', 'Terminada'];
      if (state === 'waiting') return ['review', progressOf(project).label];
      return [state === 'failed' ? 'failed' : state === 'todo' ? 'todo' : 'working', state === 'todo' ? 'Por empezar' : statusLabels[project.status]];
    case 'video':
      if (project.video_url) return ['ready', 'Listo'];
      if (current === 4) return state === 'failed' ? ['failed', 'Requiere atención'] : ['working', 'En producción'];
      return ['todo', 'Pendiente'];
    case 'explicacion':
      if (!ready) return state === 'working' ? ['working', 'En preparación'] : ['todo', 'Pendiente'];
      if (project.phase === 'script' && project.status === 'pending') return ['review', 'Por revisar'];
      if (project.phase === 'narration' && project.status === 'pending') return ['review', 'Escucha la voz'];
      return ['ready', 'Lista'];
    default:
      if (ready) return ['ready', key === 'verificacion' && project.explanation.verification?.status === 'verified' ? 'Verificado' : 'Listo'];
      return current <= 2 && state === 'working' ? ['working', 'En preparación'] : ['todo', 'Pendiente'];
  }
}

function defaultPane(project) {
  return project.status === 'completed' && project.video_url ? 'video' : 'produccion';
}

function available(project, material) {
  if (material.study) return !!project.educational_package;
  return material.key === 'produccion' || material.key === 'video' || !!project.explanation;
}

function paneFromHash(project) {
  const pane = location.hash.slice(1).split('/')[2];
  return materials.some((material) => material.key === pane && available(project, material)) ? pane : '';
}

function renderNav(project, active) {
  const list = $('material-nav');
  const items = materials.filter((m) => !m.study || !project.explanation || project.has_package).map((material) => {
    const [state, label] = materialState(project, material.key);
    const li = node('li');
    li.dataset.state = state;
    const enabled = available(project, material);
    const el = enabled ? node('a') : node('span');
    el.className = 'material-link';
    if (enabled) el.href = `#proyecto/${project.id}/${material.key}`;
    if (material.key === active) el.setAttribute('aria-current', 'page');
    const text = node('span', '', 'material-text');
    const name = material.key === 'solucion' && project.educational_package?.version === 3 ? 'Ideas clave' : material.label;
    text.append(node('span', name, 'material-name'), node('span', label, 'material-state'));
    el.append(icon(material.icon), text);
    li.append(el);
    return li;
  });
  const signature = items.map((li) => li.dataset.state + li.textContent).join('|') + active;
  if (list.dataset.signature !== signature) {
    list.dataset.signature = signature;
    list.replaceChildren(...items);
  }
}

function selectPane(key, animateIn = false) {
  let shown = null;
  document.querySelectorAll('[data-pane]').forEach((pane) => {
    const on = pane.dataset.pane === key;
    pane.hidden = !on;
    if (on) shown = pane;
  });
  if (animateIn && shown && !reduceMotion.matches) animate(shown, { opacity: [0, 1] }, { duration: 0.16, ease: 'easeOut' });
  // En el índice horizontal (móvil), el material abierto queda a la vista.
  const list = $('material-nav');
  const active = list.querySelector('[aria-current="page"]');
  if (active && list.scrollWidth > list.clientWidth) list.scrollLeft = active.parentElement.offsetLeft - 16;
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

function chip(symbolText, text, note) {
  const span = node('span', '', 'chip');
  span.append(node('i', symbolText), document.createTextNode(' = ' + text));
  if (note) span.append(node('small', note));
  return span;
}

function taskDetail(task, project) {
  const e = project.explanation;
  const box = node('div', '', 'log-detail');
  if (e?.problem_spec?.version === 2 && ['interpret','compute'].includes(task.key)) {
    const spec = e.problem_spec;
    const chips = node('div', '', 'chips');
    if (task.key === 'interpret') {
      box.append(node('p', spec.topic + ' · ' + (spec.interpreter_model || 'Intérprete local')));
      for (const d of Object.values(spec.inputs)) chips.append(chip(d.label, [d.value, d.unit].join(' '), d.source));
    } else {
      box.append(node('p', 'Python · ' + (e.verification.precision === 'exact' ? 'Cálculo exacto' : 'Cálculo numérico')));
      for (const step of answersOf(project)) chips.append(chip(step.title, step.display));
    }
    box.append(chips);
  } else if (task.key === 'interpret' && e?.problem_spec) {
    const spec = e.problem_spec;
    const chips = node('div', '', 'chips');
    for (const key of ['speed', 'angle', 'height', 'gravity']) {
      const given = spec[key];
      if (!given) continue;
      chips.append(chip(givenLabels[key][1], withUnit(given.value, given.unit),
        given.source === 'enunciado' ? 'del enunciado' : given.source === 'aclaración' ? 'tu respuesta' : 'supuesto'));
    }
    box.append(chips, node('p', 'Se pide: ' + spec.unknowns.map((name) => unknownLabels[name] || name).join(', ') + '. '
      + (spec.interpreter === 'openrouter' ? 'Interpretado con IA (OpenRouter).' : 'Interpretado con el analizador local.')));
  } else if (task.key === 'compute' && e?.calculation) {
    const r = e.results;
    box.append(node('p', `Modelo determinista de tiro parabólico, ${e.calculation.steps.length} ecuaciones resueltas.`));
    const chips = node('div', '', 'chips');
    chips.append(chip('t', fixed.format(r.t_flight) + ' s'), chip('h', fixed.format(r.h_max) + ' m'), chip('x', fixed.format(r.range) + ' m'));
    box.append(chips);
  } else if (task.key === 'verify' && e?.verification) {
    const count = e.verification.checks?.length || 0;
    box.append(node('p', e.verification.status === 'verified' ? `${count} comprobaciones superadas.` : 'La verificación no se completó.'),
      link('Ver la verificación', `#proyecto/${project.id}/verificacion`, 'text-link'));
  } else if (task.key === 'teach' && e) {
    box.append(node('p', `Guion para ${e.studio?.audience || audienceLabels[project.settings.audience] || 'estudiantes'}, con ${e.scenes.length} escenas.`),
      link('Leer el guion', `#proyecto/${project.id}/explicacion`, 'text-link'));
    if (project.educational_package) {
      box.append(node('p', studySource(project.educational_package)),
        link('Practicar con ejercicios', `#proyecto/${project.id}/ejercicios`, 'text-link'));
    }
  } else if (task.key === 'voice' && project.narration_url) {
    const vProv = project.timeline?.voice?.info?.provider ?? project.explanation?.narration?.mode;
    const msg = vProv === 'elevenlabs' ? 'Narración con ElevenLabs lista.' : 'Narración local lista.';
    box.append(node('p', msg), link('Escucharla', `#proyecto/${project.id}/explicacion`, 'text-link'));
  } else if (task.key === 'render' && project.video_url) {
    box.append(node('p', `MP4 de ${number.format(project.video_seconds)} s, ${project.settings.format === 'landscape' ? 'horizontal 16:9' : 'vertical 9:16'}.`),
      link('Ver la lección', `#proyecto/${project.id}/video`, 'text-link'));
  } else {
    return null;
  }
  return box;
}

function showStages(project) {
  const list = $('stages');
  const { current, state, label } = progressOf(project);
  const fresh = [];
  const conceptual = project.educational_package?.version === 3;
  const items = tasks.filter(t => !conceptual || !['compute', 'verify'].includes(t.key)).map((task) => {
    const item = node('li', '', 'log-item');
    const done = task.step < current;
    const here = task.step === current;
    item.dataset.state = done ? 'done' : here ? state : 'todo';
    item.dataset.task = task.key;
    if (here) item.setAttribute('aria-current', 'step');
    const marker = node('span', '', 'log-marker');
    marker.setAttribute('aria-hidden', 'true');
    if (done) marker.append(icon('check'));
    const body = node('div', '', 'log-body');
    const head = node('div', '', 'log-head');
    head.append(node('span', task.title, 'stage-title'), node('span', task.actor, 'actor'));
    const status = node('span', done ? 'Listo' : here ? label : 'Pendiente', 'stage-state');
    if (here && state === 'working') status.prepend(workingArc());
    body.append(head, status);
    const detail = done || (here && state === 'waiting') ? taskDetail(task, project) : null;
    if (detail) {
      body.append(detail);
      const key = project.id + task.key;
      if (!shownDetails.has(key)) fresh.push([key, task.key]);
    }
    item.append(marker, body);
    return item;
  });
  const signature = items.map((item) => item.dataset.state + item.textContent).join('|');
  if (list.dataset.signature === signature) return;
  const firstRender = !list.dataset.signature;
  list.dataset.signature = signature;
  list.replaceChildren(...items);
  // Lo que acaba de completarse aparece; lo que ya estaba listo al abrir no se anima.
  for (const [key, taskKey] of fresh) {
    shownDetails.add(key);
    const detail = list.querySelector(`[data-task="${taskKey}"] .log-detail`);
    if (!firstRender && detail && !reduceMotion.matches) {
      animate(detail, { opacity: [0, 1], transform: ['translateY(6px)', 'translateY(0)'] }, { duration: 0.28, ease: easeOut });
    }
  }
}

function clearMedia(element) {
  if (element.hasAttribute('src')) {
    element.pause();
    element.removeAttribute('src');
    element.load();
  }
}

function symbol(name, sub) {
  const i = node('i', name);
  if (sub) i.append(node('sub', sub));
  return i;
}

function answersOf(project) {
  const solution = project.educational_package?.solution;
  if (!solution) return [];
  return solution.steps.filter(s => Object.hasOwn(solution.answers, s.id));
}

function renderStudio(project) {
  const studio = project.explanation.studio;
  $('studio-info').hidden = !studio;
  if (!studio) return;
  const report = $('studio-report');
  report.replaceChildren(node('p', `${studio.words} palabras · ${studio.estimated_seconds} s estimados · ${studio.audience}`, 'field-help'));
  const hooks = node('ol', '', 'scenes');
  hooks.append(...studio.hooks.map(h => node('li', h)));
  report.append(node('h3', 'Apertura del guion y alternativas', 'sub-title'), hooks);
  if (studio.beats.length) {
    const lines = node('ol', '', 'scenes');
    for (const beat of studio.beats) lines.append(node('li', beat.start + ' s · ' + beat.line));
    report.append(node('h3', 'Ritmo estimado por Content Studio Pro', 'sub-title'), lines);
  }
  const skills = node('ul', '', 'checks');
  skills.append(node('li', 'Humanizer · pautas de redacción y revisión de frases de relleno.'),
    node('li', studio.rhythm_source === 'local' ? 'Ritmo calculado localmente.' :
      'Content Studio Pro · ' + (studio.editorial_suggestions ?? 0) + ' sugerencias de estilo.'),
    node('li', studio.skills['videos-explicativos-claude'] ? 'Videos explicativos · escenas sincronizadas con la narración.' :
      'Motor de video pendiente de instalación.'));
  report.append(skills);
  const download = node('button', 'Guardar guion y plan de escenas', 'button secondary');
  download.type = 'button';
  download.onclick = () => {
    const data = [project.title, project.explanation.script, 'Plan de escenas',
      ...project.explanation.scene_plan.map(s => s.anchor + ' · ' + s.description),
      'Aperturas', ...studio.hooks, 'Ritmo estimado', ...studio.beats.map(b => b.start + ' s · ' + b.line)];
    const href = URL.createObjectURL(new Blob([data.join('\n\n')], {type: 'text/plain;charset=utf-8'}));
    const a = document.createElement('a');
    a.href = href;
    a.download = 'ExplicaMe-guion.txt';
    a.click();
    setTimeout(() => URL.revokeObjectURL(href), 1500);
  };
  report.append(download);
}

function renderExplanation(project) {
  const explanation = project.explanation;
  if (!explanation) return;
  renderStudio(project);
  const conceptual = project.educational_package?.version === 3;
  $('solution-heading').textContent = conceptual ? 'Ideas clave · explicación de IA' : 'Solución paso a paso';
  $('summary-heading').textContent = conceptual ? 'Resumen del tema' : 'Resumen de resultados';
  $('practice-heading').nextElementSibling.textContent = conceptual ?
    'Explica cada idea con tus palabras. Abre la pregunta para ver una respuesta de la IA.' :
    'Usa las mismas hipótesis del problema original. Abre cada solución para comprobar tus resultados.';
  $('quiz-heading').nextElementSibling.textContent = conceptual ?
    'Las claves de este cuestionario las propone la IA. Revisa el razonamiento de cada respuesta.' :
    'Elige una respuesta por pregunta. Al terminar podrás revisar cada explicación.';
  $('problem-assumptions').previousElementSibling.hidden = !explanation.problem_spec?.assumptions?.length;
  $('measurements').hidden = $('measurements').nextElementSibling.hidden = $('given-rows').closest('.table-wrap').hidden = conceptual;
  const general = explanation.problem_spec?.version === 2;
  const values = general ? answersOf(project).map(s => [s.title, null, s.display, '']) : [
    ['Tiempo de vuelo', symbol('t', 'v'), explanation.results.t_flight, 's'],
    ['Altura máxima', symbol('h', 'máx'), explanation.results.h_max, 'm'],
    ['Alcance', symbol('x', 'máx'), explanation.results.range, 'm'],
  ];
  $('measurements').replaceChildren(...values.map(([label, sym, value, unit]) => {
    const item = node('div');
    const dt = node('dt', label);
    if (sym) dt.append(sym);
    const dd = node('dd', general ? value : fixed.format(value));
    dd.append(node('span', unit, 'unit'));
    item.append(dt, dd);
    return item;
  }));

  const spec = explanation.problem_spec;
  const inputs = general ? spec.inputs : spec;
  const keys = general ? Object.keys(inputs) : ['speed', 'angle', 'height', 'gravity'];
  $('given-rows').replaceChildren(...keys.filter(key => inputs?.[key]).map((key) => {
    const given = inputs[key];
    const row = node('tr');
    const name = node('th');
    name.scope = 'row';
    if (general) name.textContent = given.label;
    else name.append(document.createTextNode(givenLabels[key][0] + ' '), node('i', givenLabels[key][1]));
    const origin = given.source === 'enunciado' ? 'Del enunciado' + (given.evidence ? ': «' + given.evidence + '»' : '')
      : given.source === 'aclaración' ? 'Tu respuesta' : 'Supuesto del modelo';
    row.append(name, node('td', general ? [given.value, given.unit].join(' ') : withUnit(given.value, given.unit), 'num'), node('td', origin));
    return row;
  }));

  $('script-text').textContent = explanation.script;
  $('script-audience').textContent = 'Escrito para ' + (explanation.studio?.audience || audienceLabels[project.settings.audience] || 'estudiantes')
    + '. Es el texto que se narra en el video.';
  const verified = explanation.verification?.status === 'verified';
  $('verified-label').hidden = !verified;
  const checks = verified ? explanation.verification.checks || [] : [];
  $('verification-checks').hidden = checks.length === 0;
  $('verification-checks').replaceChildren(...checks.map((check) => node('li', check.charAt(0).toUpperCase() + check.slice(1))));
  $('provenance').replaceChildren(...[
    ['Interpretación', conceptual ? 'Pregunta conceptual · OpenRouter' : spec?.interpreter === 'openrouter' ? 'IA mediante OpenRouter, con cada dato localizado en el enunciado' : 'Analizador local de ExplicaMe'],
    ...(!conceptual ? [['Cálculo', 'Python · ' + (explanation.topic || 'Tiro parabólico') + ' · ' + (explanation.calculation?.steps.length || 0) + ' pasos']] : []),
    ...(spec?.interpreter_model ? [['Modelo del intérprete', spec.interpreter_model]] : []),
    ...(project.educational_package?.educator_model ? [['Modelo del redactor', project.educational_package.educator_model]] : []),
    ['Verificación', conceptual ? studySource(project.educational_package) : verified ? checks.length + ' comprobaciones independientes del resultado' : 'Sin verificar'],
    ...(project.educational_package && !conceptual ? [['Materiales de estudio', studySource(project.educational_package)],
      ['Práctica', general ? 'Python comprobó los cinco ejercicios y las cinco claves.' : 'Python resolvió y verificó los cinco ejercicios y comprobó las dos claves numéricas.']] : []),
    ['Narración', (project.timeline?.voice?.info?.provider ?? explanation.narration?.mode) === 'elevenlabs'
      ? 'ElevenLabs con marcas de tiempo reales' : 'Windows SAPI (alternativa local)'],
    ['Video', 'Motor local de video y FFmpeg'],
  ].map(([term, value]) => {
    const div = node('div');
    div.append(node('dt', term), node('dd', value));
    return div;
  }));

  const steps = project.educational_package?.solution?.steps ?? explanation.calculation?.steps ?? [];
  $('calculation-steps').replaceChildren(...(conceptual ? project.educational_package.flashcards.map(card => {
    const item = node('li', '', 'equation');
    item.append(node('span', card.question, 'equation-title'), node('p', card.answer, 'step-note'));
    return item;
  }) : study.equations(steps)));
  $('problem-assumptions').replaceChildren(...(spec?.assumptions || []).map((item) => node('li', item)));
  $('scene-list').replaceChildren(...explanation.scenes.map((scene) => node('li', scene)));
  $('scene-details').hidden = !explanation.scenes.length;

  const plate = document.querySelector('.result-plate');
  plate.hidden = !spec?.speed || !spec?.angle;
  if (!plate.hidden) {
    const params = { v0: spec.speed.value, angle: spec.angle.value, h0: spec.height?.value || 0, g: spec.gravity?.value || 9.8 };
    $('result-caption').textContent = 'Trayectoria calculada para ' + explanation.launch
      + (params.h0 ? ' desde ' + number.format(params.h0) + ' m' : '') + ', con g = ' + number.format(params.g) + ' m/s².';
    resultFigure.set(params, explanation.results);
  }

  const slot = $('narration-slot');
  const keepAudio = project.narration_url && project.phase !== 'narration';
  if (keepAudio && !slot.querySelector('audio')) {
    const vProv = project.timeline?.voice?.info?.provider ?? explanation.narration?.mode;
    const audioLabel = vProv === 'elevenlabs' ? 'Narración con ElevenLabs' : 'Narración de voz';
    const audio = node('audio');
    audio.src = project.narration_url;
    audio.controls = true;
    audio.preload = 'metadata';
    audio.setAttribute('aria-label', audioLabel);
    slot.replaceChildren(node('p', audioLabel, 'block-label'), audio);
  } else if (!keepAudio) {
    slot.replaceChildren();
  }
}

function renderVideo(project) {
  const video = $('player');
  $('result').hidden = !project.video_url;
  $('video-empty').hidden = !!project.video_url;
  if (project.video_url) {
    if (video.getAttribute('src') !== project.video_url) video.src = project.video_url;
    $('download').href = project.download_url;
    const extra = $('download-other');
    const other = project.settings.format === 'vertical' ? 'landscape' : 'vertical';
    extra.hidden = !project.video_formats?.[other];
    if (!extra.hidden) {
      extra.href = project.video_formats[other];
      extra.textContent = other === 'landscape' ? 'Descargar horizontal' : 'Descargar vertical';
    }
    $('duration').textContent = number.format(project.video_seconds) + ' s, '
      + (project.settings.format === 'landscape' ? 'horizontal 16:9' : 'vertical 9:16');
  } else {
    clearMedia(video);
    const { current, state } = progressOf(project);
    $('video-empty-text').textContent = current === 4 && state === 'working'
      ? 'El motor de video está produciendo la lección. Suele tardar unos minutos.'
      : current === 4 && state === 'failed' ? 'La producción del video necesita atención. Revisa la producción.'
        : 'El video se produce después de aprobar el guion y la narración.';
  }
}

function actionButton(project, version, label, actionName, primary = true) {
  const button = node('button', label, 'button ' + (primary ? 'primary' : 'secondary'));
  button.type = 'button';
  button.addEventListener('click', async () => {
    button.disabled = true;
    button.setAttribute('aria-busy', 'true');
    showError('project-error', '');
    try {
      await generate(project.id, actionName);
      if (routeVersion === version) await showProject(project.id, version, true);
    } catch (error) {
      if (routeVersion === version) showError('project-error', error.message);
    } finally {
      button.disabled = false;
      button.removeAttribute('aria-busy');
    }
  });
  return button;
}

async function autoAdvance(project, version) {
  const next = { script: 'voice', narration: 'render' }[project.phase];
  const key = project.id + project.phase;
  if (!next || project.status !== 'pending' || autoBusy.has(key)) return;
  autoBusy.add(key);
  try {
    await generate(project.id, next);
    if (routeVersion === version) await showProject(project.id, version, true);
  } catch (error) {
    if (routeVersion === version) showError('project-error', error.message);
  } finally {
    autoBusy.delete(key);
  }
}

function renderNextStep(project, version) {
  const actions = $('project-action');
  const title = $('project-detail-title');
  const message = $('project-message');
  const body = $('project-body');
  body.hidden = false;
  body.dataset.tone = '';

  if (project.status === 'completed') {
    actions.replaceChildren(link('Ver la lección en video', `#proyecto/${project.id}/video`, 'button primary'));
    title.textContent = 'Tu paquete está listo';
    message.textContent = project.educational_package?.version === 3 ?
      'Puedes ver la lección y repasar las ideas con los ejercicios, las preguntas y las tarjetas de la IA.' :
      'La lección en video, la solución, la explicación, el resumen y la verificación ya están disponibles.';
    body.dataset.tone = 'done';
    return;
  }

  if (project.clarification) {
    const { field, question, unit } = project.clarification;
    body.dataset.tone = 'waiting';
    if (actions.querySelector('.clarification-form')?.dataset.field === field) return;
    actions.replaceChildren();
    title.textContent = question;
    message.textContent = 'Falta este dato para calcular. Respóndelo en ' + unit + ' y la producción continúa.';
    const form = node('form', '', 'clarification-form');
    form.dataset.field = field;
    const input = node('input', '', 'text-input');
    input.required = true;
    input.maxLength = 80;
    input.inputMode = 'decimal';
    input.autocomplete = 'off';
    input.setAttribute('aria-labelledby', title.id);
    input.placeholder = 'Por ejemplo: 10 ' + unit + '…';
    const button = node('button', 'Continuar', 'button primary');
    form.append(input, button);
    actions.append(form);
    form.addEventListener('submit', async (event) => {
      event.preventDefault();
      button.disabled = true;
      showError('project-error', '');
      try {
        await api('/projects/' + project.id + '/clarification', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ field, answer: input.value }),
        });
        if (routeVersion === version) {
          await showProject(project.id, version, true);
          const nextInput = actions.querySelector('input');
          if (nextInput) nextInput.focus();
        }
      } catch (error) {
        if (routeVersion === version) {
          showError('project-error', error.message);
          input.focus();
        }
      } finally {
        button.disabled = false;
      }
    });
    return;
  }

  actions.replaceChildren();
  const auto = project.settings.auto_produce || autoProjects().has(project.id);
  if (project.status === 'processing') {
    const { current } = progressOf(project);
    title.textContent = project.phase === 'voice' ? 'Grabando la narración' : project.phase === 'render' ? 'Produciendo el video' : steps[Math.min(current, 4)];
    message.textContent = auto
      ? 'La producción continúa aunque cierres esta página. Puedes volver desde Mis proyectos.'
      : 'Este paso sigue en curso. Puedes salir y volver desde Mis proyectos.';
    return;
  }
  if (auto && project.status === 'pending' && ['script', 'narration'].includes(project.phase)) {
    title.textContent = project.phase === 'script' ? 'Guion listo; sigue la narración' : 'Narración lista; sigue el video';
    message.textContent = 'Producción sin pausas: continúo sin esperar tu revisión.';
    if (!project.settings.auto_produce) autoAdvance(project, version);
    return;
  }

  const states = {
    draft: ['Listo para empezar', 'Preparo el cálculo, el guion y las escenas a partir de tu enunciado.', 'Preparar explicación', 'prepare'],
    script: ['Revisa el guion', project.educational_package?.version === 3 ?
      'La IA propuso esta explicación conceptual. Revisa las ideas y el guion antes de preparar la voz.' :
      'Ya puedes estudiar la solución. Lee el guion y apruébalo cuando quieras generar la narración.', 'Aprobar guion y preparar voz', 'voice'],
    narration: ['Escucha la narración', 'Si el audio suena bien, apruébalo y produzco el video.', 'Aprobar voz y producir video', 'render'],
  };
  let action = states[project.phase];
  if (project.status === 'failed') {
    body.dataset.tone = 'failed';
    action = ['Este paso necesita atención', project.error || 'Vuelve a intentar este paso.', 'Volver a intentar', project.phase];
    if (project.phase === 'prepare') {
      const edit = link('Editar enunciado en un proyecto nuevo', '#crear', 'button primary');
      edit.addEventListener('click', () => {
        prompt.value = project.prompt;
        for (const [key, value] of Object.entries(project.settings)) {
          const input = createForm.querySelector(`input[name="${key}"][value="${value}"]`);
          if (input) input.checked = true;
        }
        updateCounter();
        updatePreferenceSummary();
      });
      actions.append(edit);
    }
  } else if (action) {
    body.dataset.tone = 'waiting';
  }
  if (!action) {
    body.hidden = true;
    return;
  }
  const [heading, copy, buttonLabel, actionName] = action;
  title.textContent = heading;
  message.textContent = copy;
  if (project.narration_url && project.phase === 'narration') {
    const vProv = project.timeline?.voice?.info?.provider ?? project.explanation?.narration?.mode;
    const audioLabel = vProv === 'elevenlabs' ? 'Narración con ElevenLabs' : 'Narración de voz';
    const audio = node('audio');
    audio.src = project.narration_url;
    audio.controls = true;
    audio.preload = 'metadata';
    audio.setAttribute('aria-label', audioLabel);
    actions.append(audio);
  }
  actions.append(actionButton(project, version, buttonLabel, actionName, !(actionName === 'prepare' && project.status === 'failed')));
  if (project.phase === 'script' && project.status === 'pending') {
    actions.append(link('Leer el guion', `#proyecto/${project.id}/explicacion`, 'button secondary'));
  }
}

function renderProject(project, version) {
  const previous = currentProject?.id === project.id ? currentProject : null;
  currentProject = project;
  $('project-heading').textContent = project.title;
  const date = $('project-date');
  date.replaceChildren(document.createTextNode(project.topic + ', '), node('time', formatDate.format(new Date(project.created_at))));
  date.lastChild.dateTime = project.created_at;
  const badge = $('project-status');
  const label = statusLabels[project.status];
  if (badge.textContent !== label) badge.textContent = label;
  badge.dataset.status = project.status;
  $('original').hidden = false;
  $('original-text').textContent = project.prompt || project.explanation?.source_text || 'Ejercicio adjunto';
  $('original-attachments').hidden = project.attachments.length === 0;
  $('original-files').replaceChildren(...project.attachments.map((file) => node('li', file.name)));
  $('agent-turn').hidden = false;
  $('progress').hidden = false;

  const pane = paneFromHash(project) || defaultPane(project);
  const paneChanged = !!previous && document.querySelector(`[data-pane="${pane}"]`)?.hidden;
  renderNav(project, pane);
  workflow.render(project, project.settings.auto_produce || autoProjects().has(project.id));
  showStages(project);
  renderExplanation(project);
  // Keep practice selections intact while voice and video status updates arrive.
  if (!previous || previous.has_package !== project.has_package) study.render(project.educational_package);
  renderVideo(project);
  renderNextStep(project, version);
  selectPane(pane, paneChanged);
  // Momento de entrega: el paquete pasa a terminado mientras lo miras.
  if (previous && previous.status !== 'completed' && project.status === 'completed' && !reduceMotion.matches) {
    animate('#material-nav > li', { opacity: [0.4, 1], transform: ['translateX(-6px)', 'translateX(0)'] },
      { duration: 0.32, delay: stagger(0.05), ease: easeOut });
  }
}

async function showProject(id, version, poll = false, previous = '') {
  try {
    if (poll && previous) {
      const status = await api('/projects/' + id + '/status');
      if (version !== routeVersion) return;
      if (JSON.stringify(status) === previous) {
        pollTimer = setTimeout(() => showProject(id, version, true, previous), 1300);
        return;
      }
    }
    const project = await api('/projects/' + id);
    if (version !== routeVersion) return;
    renderProject(project, version);
    showError('project-error', startingError?.id === id ? startingError.message : '');
    startingError = null;
    if (!poll) $('project-heading').focus();
    if (project.status === 'processing') {
      const stamp = JSON.stringify(Object.fromEntries(
        ['id', 'status', 'phase', 'stage', 'error', 'video_seconds', 'video_url', 'download_url', 'video_formats', 'narration_url', 'timeline', 'clarification']
          .map((key) => [key, project[key]]),
      ));
      clearTimeout(pollTimer);
      pollTimer = setTimeout(() => showProject(id, version, true, stamp), 1000);
    }
  } catch (error) {
    if (version !== routeVersion) return;
    showError('project-error', error.message);
    if (poll) pollTimer = setTimeout(() => showProject(id, version, true), 3000);
  }
}

// ---------- Rutas ----------
function onRoute(moveFocus = true) {
  const [view, id] = location.hash.slice(1).split('/');
  const project = view === 'proyecto' && id;
  // Cambiar de material dentro del mismo paquete no recarga el proyecto.
  if (project && id === openedProject && !$('project-view').hidden && currentProject?.id === id) {
    const pane = paneFromHash(currentProject) || defaultPane(currentProject);
    renderNav(currentProject, pane);
    selectPane(pane, true);
    return;
  }
  const current = project ? 'project-view' : view === 'proyectos' ? 'history-view' : 'create-view';
  const changed = $(current).hidden;
  for (const name of views) $(name).hidden = name !== current;
  if (changed && !firstRoute && !inViewTransition && !reduceMotion.matches) {
    animate($(current), { opacity: [0, 1] }, { duration: 0.18, ease: 'easeOut' });
  }
  document.querySelectorAll('.primary-nav a').forEach((a) => {
    const active = a.hash === (current === 'create-view' ? '#crear' : current === 'history-view' ? '#proyectos' : '');
    if (active) a.setAttribute('aria-current', 'page');
    else a.removeAttribute('aria-current');
  });
  document.title = project ? 'Proyecto · ExplicaMe' : current === 'history-view' ? 'Mis proyectos · ExplicaMe' : 'ExplicaMe';
  const version = ++routeVersion;
  clearTimeout(pollTimer);
  window.scrollTo(0, 0);
  if (current !== 'project-view' || openedProject !== id) {
    workflow.reset();
    clearMedia($('player'));
    $('project-action').replaceChildren();
    $('narration-slot').replaceChildren();
    resultFigure.stop();
  }
  if (project) {
    openedProject = id;
    currentProject = null;
    shownDetails = new Set();
    workflow.reset();
    $('workflow').hidden = true;
    $('project-heading').textContent = 'Cargando proyecto…';
    $('project-date').textContent = '';
    $('project-status').textContent = '';
    for (const list of ['stages', 'material-nav']) {
      $(list).replaceChildren();
      delete $(list).dataset.signature;
    }
    showError('project-error', '');
    for (const name of ['agent-turn', 'progress', 'project-body', 'original']) $(name).hidden = true;
    if (pendingStatement) {
      $('original').hidden = false;
      $('original-text').textContent = pendingStatement;
      $('original-attachments').hidden = true;
      pendingStatement = '';
    }
    showProject(id, version);
  } else if (current === 'history-view') {
    openedProject = '';
    if (moveFocus) $('history-heading').focus();
    showHistory(version);
  } else {
    openedProject = '';
    if (moveFocus) $('create-heading').focus();
    refreshRecents(version);
    requestAnimationFrame(drawLinks);
  }
  if (firstRoute && current === 'create-view' && !reduceMotion.matches) {
    animate('.hero h1', { opacity: [0, 1], transform: ['translateY(12px)', 'translateY(0)'] }, { duration: 0.6, ease: easeOut });
    animate('.hero-aside', { opacity: [0, 1], transform: ['translateY(8px)', 'translateY(0)'] }, { duration: 0.5, delay: 0.1, ease: easeOut });
  }
  firstRoute = false;
}

document.querySelector('.skip').addEventListener('click', (event) => {
  event.preventDefault();
  $('main').focus();
});
window.addEventListener('hashchange', () => onRoute());
updatePreferenceSummary();
onRoute(false);
