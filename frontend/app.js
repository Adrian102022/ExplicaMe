const $ = (id) => document.getElementById(id);
const createForm = $('create-form');
const prompt = $('prompt');
const views = ['create-view', 'history-view', 'project-view'];
const stages = [
  'Comprendiendo el tema',
  'Preparando la explicación',
  'Organizando las escenas',
  'Produciendo el resultado',
];
const examples = {
  ball: 'Una pelota sale del suelo a 20 m/s con un ángulo de 40°. Calcula el tiempo de vuelo, la altura máxima y el alcance.',
  height: 'Una piedra se lanza desde una altura de 5 metros a 15 m/s con un ángulo de 35°. ¿Cuánto tarda en caer y a qué distancia llega?',
};
const statusLabels = {
  pending: 'Pendiente', processing: 'En proceso', completed: 'Terminado', failed: 'Requiere atención',
};
const formatDate = new Intl.DateTimeFormat('es-MX', { dateStyle: 'medium' });
const number = new Intl.NumberFormat('es-MX', { maximumFractionDigits: 2 });
const filePicks = [
  { key: 'video', input: $('video-file'), button: $('pick-video'), files: [], count: 1, limit: 50 },
  { key: 'materials', input: $('material-files'), button: $('pick-materials'), files: [], count: 3, limit: 10 },
];
const icons = '/static/assets/icons.svg';
let routeVersion = 0;
let pollTimer;
let openedProject = '';
let startingError = null;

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

function updateCounter() {
  $('counter').textContent = number.format(prompt.value.length) + ' / 4,000';
  prompt.setCustomValidity('');
  prompt.removeAttribute('aria-invalid');
}

prompt.addEventListener('input', updateCounter);
prompt.addEventListener('invalid', (event) => {
  event.preventDefault();
  prompt.setAttribute('aria-invalid', 'true');
  showError('create-error', 'Escribe un tema de entre 10 y 4,000 caracteres.');
  prompt.focus();
});

document.querySelectorAll('[data-example]').forEach((button) => {
  button.addEventListener('click', () => {
    prompt.value = examples[button.dataset.example];
    updateCounter();
    showError('create-error', '');
    prompt.focus();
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
      item.append(node('span', file.name), remove);
      list.append(item);
    }
  }
  list.hidden = list.childElementCount === 0;
  $('file-note').hidden = list.hidden;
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

createForm.addEventListener('submit', async (event) => {
  event.preventDefault();
  const button = $('create-button');
  if (button.disabled) return;
  if (prompt.value.trim().length < 10) {
    prompt.setCustomValidity('Escribe al menos 10 caracteres.');
    prompt.reportValidity();
    return;
  }
  const form = new FormData(createForm);
  for (const picker of filePicks) {
    form.delete(picker.key);
    for (const file of picker.files) form.append(picker.key, file);
    picker.button.disabled = true;
  }
  button.disabled = true;
  showError('create-error', '');
  const caption = button.firstChild;
  const original = caption.textContent;
  caption.textContent = 'Guardando… ';
  try {
    const project = await api('/projects', { method: 'POST', body: form });
    try {
      await generate(project.id, 'prepare');
    } catch (error) {
      startingError = { id: project.id, message: error.message };
    }
    createForm.reset();
    createForm.querySelector('details').open = false;
    for (const picker of filePicks) picker.files = [];
    updateCounter();
    renderFiles();
    location.hash = 'proyecto/' + project.id;
  } catch (error) {
    showError('create-error', error.message);
  } finally {
    button.disabled = false;
    caption.textContent = original;
    for (const picker of filePicks) picker.button.disabled = false;
  }
});

function historyItem(project) {
  const item = node('a', '', 'card history-item');
  item.href = '#proyecto/' + project.id;
  const text = node('div');
  const date = formatDate.format(new Date(project.created_at));
  const outcome = project.video_url ? 'MP4 disponible'
    : project.narration_url ? 'Narración disponible' : 'Video pendiente';
  text.append(node('h2', project.title), node('p', [project.topic, date, outcome].join(' · ')));
  const arrow = icon('right');
  const status = node('span', statusLabels[project.status], 'badge');
  status.dataset.status = project.status;
  item.append(text, arrow, status);
  return item;
}

async function showHistory(version) {
  const content = $('history-content');
  content.replaceChildren(node('p', 'Cargando proyectos…', 'card'));
  try {
    const projects = await api('/projects');
    if (version !== routeVersion) return;
    if (projects.length) {
      const list = node('div', '', 'history-list');
      list.append(...projects.map(historyItem));
      content.replaceChildren(list);
    } else {
      const empty = node('div', '', 'card empty');
      empty.append(node('h2', 'Todavía no tienes proyectos'), node('p', 'Aquí aparecerán las explicaciones que crees.'));
      content.replaceChildren(empty);
    }
  } catch (error) {
    if (version !== routeVersion) return;
    const retry = node('button', 'Volver a cargar', 'secondary');
    retry.addEventListener('click', () => showHistory(version));
    const panel = node('div', '', 'card');
    panel.append(node('p', error.message), retry);
    content.replaceChildren(panel);
  }
}

function showStages(project) {
  const list = $('stages');
  list.replaceChildren();
  stages.forEach((title, index) => {
    const item = node('li', '', 'stage');
    const isDone = index < project.stage;
    const isCurrent = index === project.stage;
    let status = isDone ? 'Listo' : 'Pendiente';
    if (isCurrent && project.status === 'processing') status = 'En proceso';
    if (isCurrent && project.status === 'failed') status = 'Requiere atención';
    if (isCurrent && ['script', 'narration'].includes(project.phase)) status = 'En espera de tu aprobación';
    if (isCurrent) item.setAttribute('aria-current', 'step');
    if (isDone) item.dataset.state = 'done';
    const marker = node('span', isDone ? '' : String(index + 1), 'step-icon');
    if (isDone) marker.append(icon('check'));
    marker.setAttribute('aria-hidden', 'true');
    const details = node('span');
    details.append(node('span', title, 'stage-title'), node('span', status, 'stage-state'));
    item.append(marker, details);
    list.append(item);
  });
}

function clearMedia(element) {
  if (element.hasAttribute('src')) {
    element.pause();
    element.removeAttribute('src');
    element.load();
  }
}

function renderExplanation(explanation) {
  $('explanation').hidden = !explanation;
  if (!explanation) return;
  const values = [
    ['Tiempo de vuelo', explanation.results.t_flight, 's'],
    ['Altura máxima', explanation.results.h_max, 'm'],
    ['Alcance', explanation.results.range, 'm'],
  ];
  $('measurements').replaceChildren(...values.map(([label, value, unit]) => {
    const item = node('div');
    item.append(node('dt', label), node('dd', number.format(value) + ' ' + unit));
    return item;
  }));
  $('script-text').textContent = explanation.script;
  $('scene-list').replaceChildren(...explanation.scenes.map((scene) => node('li', scene)));
}

function renderVideo(project) {
  const video = $('player');
  $('result').hidden = !project.video_url;
  if (project.video_url) {
    if (video.getAttribute('src') !== project.video_url) video.src = project.video_url;
    $('download').href = project.download_url;
    $('duration').textContent = number.format(project.video_seconds) + ' s · '
      + (project.settings.format === 'landscape' ? 'Horizontal' : 'Vertical');
  } else {
    clearMedia(video);
  }
}

function renderProject(project, version) {
  $('project-heading').textContent = project.title;
  $('project-date').textContent = project.topic + ' · ' + formatDate.format(new Date(project.created_at));
  const badge = $('project-status');
  const label = statusLabels[project.status];
  if (badge.textContent !== label) badge.textContent = label;
  badge.dataset.status = project.status;
  showStages(project);
  renderExplanation(project.explanation);
  renderVideo(project);
  $('original').hidden = false;
  $('original-text').textContent = project.prompt;
  $('original-files').replaceChildren(...project.attachments.map((file) => node('li', file.name)));

  const actions = $('project-action');
  actions.replaceChildren();
  const title = $('project-detail-title');
  const message = $('project-message');
  const body = $('project-body');
  body.hidden = project.status === 'completed';
  if (body.hidden) return;

  if (project.status === 'processing') {
    title.textContent = project.phase === 'voice' ? 'Preparando la narración' : stages[Math.min(project.stage, 3)];
    message.textContent = 'Puedes volver a Mis proyectos y consultar el avance más tarde.';
    return;
  }

  const states = {
    draft: ['Listo para empezar', 'Prepara el guion y las escenas a partir de tu enunciado.', 'Preparar explicación', 'prepare'],
    script: ['Revisa el guion', 'Lee el guion y el plan de escenas. Si están bien, apruébalos para preparar la voz de ensayo.', 'Aprobar guion y preparar voz', 'voice'],
    narration: ['Escucha la narración', 'Escucha el audio de ensayo antes de producir el video.', 'Aprobar voz y producir video', 'render'],
  };
  let action = states[project.phase];
  if (project.status === 'failed') {
    action = ['Este paso necesita atención', project.error || 'Vuelve a intentar este paso.', 'Volver a intentar', project.phase];
    if (project.phase === 'prepare') {
      const edit = node('a', 'Editar enunciado en un proyecto nuevo', 'primary');
      edit.href = '#crear';
      edit.addEventListener('click', () => {
        prompt.value = project.prompt;
        for (const [key, value] of Object.entries(project.settings)) createForm.elements[key].value = value;
        updateCounter();
      });
      actions.append(edit);
    }
  }
  if (!action) return;
  const [heading, copy, buttonLabel, actionName] = action;
  title.textContent = heading;
  message.textContent = copy;
  if (project.narration_url && project.phase === 'narration') {
    const audio = node('audio');
    audio.src = project.narration_url;
    audio.controls = true;
    audio.preload = 'metadata';
    audio.setAttribute('aria-label', 'Narración de ensayo');
    actions.append(audio);
  }
  const button = node('button', buttonLabel, actionName === 'prepare' && project.status === 'failed' ? 'secondary' : 'primary');
  button.addEventListener('click', async () => {
    button.disabled = true;
    showError('project-error', '');
    try {
      await generate(project.id, actionName);
      if (routeVersion === version) await showProject(project.id, version, true);
    } catch (error) {
      if (routeVersion === version) showError('project-error', error.message);
    } finally {
      button.disabled = false;
    }
  });
  actions.append(button);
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
        ['id', 'status', 'phase', 'stage', 'error', 'video_seconds', 'video_url', 'download_url', 'narration_url']
          .map((key) => [key, project[key]]),
      ));
      pollTimer = setTimeout(() => showProject(id, version, true, stamp), 1000);
    }
  } catch (error) {
    if (version !== routeVersion) return;
    showError('project-error', error.message);
    if (poll) pollTimer = setTimeout(() => showProject(id, version, true), 3000);
  }
}

function onRoute(moveFocus = true) {
  const [view, id] = location.hash.slice(1).split('/');
  const project = view === 'proyecto' && id;
  const current = project ? 'project-view' : view === 'proyectos' ? 'history-view' : 'create-view';
  for (const name of views) $(name).hidden = name !== current;
  document.querySelectorAll('nav a').forEach((link) => {
    const active = link.getAttribute('href') === (current === 'create-view' ? '#crear' : '#proyectos');
    if (active) link.setAttribute('aria-current', current === 'project-view' ? 'location' : 'page');
    else link.removeAttribute('aria-current');
  });
  const version = ++routeVersion;
  clearTimeout(pollTimer);
  window.scrollTo(0, 0);
  if (current !== 'project-view' || openedProject !== id) {
    clearMedia($('player'));
    $('project-action').replaceChildren();
  }
  if (project) {
    openedProject = id;
    $('project-heading').textContent = 'Cargando explicación…';
    $('project-date').textContent = '';
    $('project-status').textContent = '';
    $('stages').replaceChildren();
    showError('project-error', '');
    for (const name of ['project-body', 'explanation', 'result', 'original']) $(name).hidden = true;
    showProject(id, version);
  } else if (current === 'history-view') {
    if (moveFocus) $('history-heading').focus();
    showHistory(version);
  } else if (moveFocus) {
    $('create-heading').focus();
  }
}

document.querySelector('.skip').addEventListener('click', (event) => {
  event.preventDefault();
  $('main').focus();
});
window.addEventListener('hashchange', () => onRoute());
onRoute(false);

function drawTrajectory() {
  const canvas = $('trajectory');
  const { width, height } = canvas.getBoundingClientRect();
  if (!width || !height) return;
  const scale = Math.min(window.devicePixelRatio || 1, 2);
  canvas.width = Math.round(width * scale);
  canvas.height = Math.round(height * scale);
  const ctx = canvas.getContext('2d');
  ctx.scale(scale, scale);
  const left = 22;
  const right = width - 15;
  const bottom = height - 25;
  const top = 14;
  const apex = (left + right) / 2;
  const rise = (bottom - top) * .72;

  function line(a, b, c, d) {
    ctx.beginPath();
    ctx.moveTo(a, b);
    ctx.lineTo(c, d);
    ctx.stroke();
  }

  ctx.strokeStyle = '#d1ddcd';
  for (let x = left; x <= right; x += (right - left) / 10) line(x, top, x, bottom);
  for (let y = bottom; y >= top; y -= (bottom - top) / 5) line(left, y, right, y);
  ctx.strokeStyle = '#829785';
  line(left, top, left, bottom);
  line(left, bottom, right + 2, bottom);
  ctx.setLineDash([4, 4]);
  line(apex, bottom - rise, apex, bottom);
  ctx.setLineDash([]);
  ctx.strokeStyle = '#204e39';
  ctx.lineWidth = 2.5;
  ctx.beginPath();
  ctx.moveTo(left, bottom);
  ctx.quadraticCurveTo(apex, bottom - 2 * rise, right, bottom);
  ctx.stroke();

  ctx.fillStyle = '#204e39';
  for (const [x, y] of [[left, bottom], [apex, bottom - rise], [right, bottom]]) {
    ctx.beginPath();
    ctx.arc(x, y, 4, 0, Math.PI * 2);
    ctx.fill();
  }
  ctx.font = '11px Segoe UI, sans-serif';
  ctx.textAlign = 'center';
  ctx.fillText('Altura máxima', apex, bottom - rise - 10);
  ctx.textAlign = 'right';
  ctx.fillText('Distancia', right, bottom + 16);
  ctx.textAlign = 'left';
  ctx.fillText('Altura', left, top - 4);
}

new ResizeObserver(drawTrajectory).observe($('trajectory'));
