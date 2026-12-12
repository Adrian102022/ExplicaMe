// Figura de tiro parabólico: dibuja la trayectoria con las mismas ecuaciones del motor de Python
// (sin resistencia del aire, g constante) y la recorre en el tiempo físico con Motion.
import { animate } from './vendor/motion.min.js';

const SVG = 'http://www.w3.org/2000/svg';
let W = 560;
const MAX_PLOT_H = 270;
const MIN_PLOT_H = 96;
let H = 360;
const PAD = { left: 46, right: 26, top: 34, bottom: 64 };
const MIN_PLAY = 1.4;
const MAX_PLAY = 4.2;
const decimal = new Intl.NumberFormat('es-MX', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const short = new Intl.NumberFormat('es-MX', { maximumFractionDigits: 1 });
const reduceMotion = matchMedia('(prefers-reduced-motion: reduce)');
let uid = 0;

function el(tag, attrs = {}, parent) {
  const element = document.createElementNS(SVG, tag);
  for (const [name, value] of Object.entries(attrs)) element.setAttribute(name, value);
  if (parent) parent.append(element);
  return element;
}

function html(tag, className, text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text) element.textContent = text;
  return element;
}

function niceStep(span, target) {
  const raw = span / target;
  const power = 10 ** Math.floor(Math.log10(raw));
  const unit = raw / power;
  return (unit < 1.5 ? 1 : unit < 3.5 ? 2 : unit < 7.5 ? 5 : 10) * power;
}

export function physics({ v0, angle, h0 = 0, g = 9.8 }) {
  const rad = angle * Math.PI / 180;
  const vx = v0 * Math.cos(rad);
  const vy = v0 * Math.sin(rad);
  const tFlight = (vy + Math.sqrt(vy * vy + 2 * g * h0)) / g;
  return {
    v0, angle, h0, g, vx, vy, tFlight,
    tApex: vy / g,
    hMax: h0 + vy * vy / (2 * g),
    range: vx * tFlight,
    at(t) {
      return { x: vx * t, y: Math.max(0, h0 + vy * t - 0.5 * g * t * t), vy: vy - g * t };
    },
  };
}

function arrow(parent, className, id) {
  const group = el('g', { class: 'vector ' + className }, parent);
  const line = el('line', { 'marker-end': `url(#${id})` }, group);
  const label = el('text', { class: 'vector-label' }, group);
  return { group, line, label };
}

export function createTrajectoryFigure(stage, { label = 'Trayectoria del proyectil' } = {}) {
  const id = 'fig' + (++uid);
  stage.replaceChildren();

  const svg = el('svg', { viewBox: `0 0 ${W} ${H}`, class: 'plate-svg', role: 'img' });
  const title = el('title', { id: id + '-title' }, svg);
  svg.setAttribute('aria-labelledby', title.id);
  const defs = el('defs', {}, svg);
  for (const kind of ['vx', 'vy', 'axis']) {
    const marker = el('marker', { id: `${id}-${kind}`, viewBox: '0 0 10 10', refX: 8, refY: 5, markerWidth: 7, markerHeight: 7, orient: 'auto-start-reverse' }, defs);
    el('path', { d: 'M1 1 9 5 1 9z', class: 'arrowhead arrowhead-' + kind }, marker);
  }

  const grid = el('g', { class: 'grid' }, svg);
  const axes = el('g', { class: 'axes' }, svg);
  const ledge = el('rect', { class: 'ledge' }, svg);
  const ghost = el('path', { class: 'ghost' }, svg);
  const trace = el('path', { class: 'trace' }, svg);
  const apexGroup = el('g', { class: 'note note-apex' }, svg);
  const apexLine = el('line', {}, apexGroup);
  const apexText = el('text', {}, apexGroup);
  const rangeGroup = el('g', { class: 'note note-range' }, svg);
  const rangeLine = el('path', {}, rangeGroup);
  const rangeText = el('text', { 'text-anchor': 'middle' }, rangeGroup);
  const vx = arrow(svg, 'vector-vx', `${id}-vx`);
  const vy = arrow(svg, 'vector-vy', `${id}-vy`);
  vy.label.replaceChildren(document.createTextNode('v'), el('tspan', { 'baseline-shift': 'sub', class: 'sub' }));
  vy.label.lastChild.textContent = 'y';
  vx.label.replaceChildren(document.createTextNode('v'), el('tspan', { 'baseline-shift': 'sub', class: 'sub' }));
  vx.label.lastChild.textContent = 'x';
  const ball = el('circle', { r: 7, class: 'ball' }, svg);

  // Lecturas: ancho fijo y cifras tabulares para que no se mueva nada al actualizar.
  const readout = html('dl', 'readout');
  const fields = {};
  for (const [key, symbol, unit] of [['t', 't', 's'], ['x', 'x', 'm'], ['y', 'y', 'm'], ['vy', 'v', 'm/s']]) {
    const item = html('div', 'readout-item');
    const dt = html('dt');
    const sym = html('i', '', symbol);
    dt.append(sym);
    if (key === 'vy') dt.append(html('sub', '', 'y'));
    const dd = html('dd');
    const value = html('span', 'readout-value', '0.00');
    dd.append(value, html('span', 'readout-unit', ' ' + unit));
    item.append(dt, dd);
    readout.append(item);
    fields[key] = value;
  }

  const controls = html('div', 'plate-controls');
  const sliderLabel = html('label', 'scrub');
  const sliderText = html('span', 'scrub-text', 'Tiempo');
  const slider = html('input');
  slider.type = 'range';
  slider.min = '0';
  slider.max = '1000';
  slider.step = '1';
  slider.value = '0';
  sliderLabel.append(sliderText, slider);
  const replay = html('button', 'button ghost-button replay');
  replay.type = 'button';
  const replayIcon = document.createElementNS(SVG, 'svg');
  replayIcon.setAttribute('aria-hidden', 'true');
  el('use', { href: '/static/assets/icons.svg#replay' }, replayIcon);
  replay.append(replayIcon, html('span', '', 'Lanzar de nuevo'));
  const pace = html('span', 'pace');
  controls.append(sliderLabel, pace, replay);

  stage.append(svg, readout, controls);

  let model = null;
  let map = null;
  let length = 0;
  let playback = null;
  let played = false;
  let visible = false;
  let lastT = 0;

  function sx(x) { return PAD.left + x * map.scale; }
  function sy(y) { return H - PAD.bottom - y * map.scale; }

  function layout() {
    // El ancho del dibujo sigue al contenedor (con límites) para que el texto conserve su tamaño en móvil.
    const width = stage.clientWidth;
    if (width) W = Math.round(Math.min(560, Math.max(330, width)));
    const plotW = W - PAD.left - PAD.right;
    // Misma escala en ambos ejes: la forma de la parábola es la real.
    // La altura de la lámina se ajusta a la trayectoria, sin espacio muerto.
    let scale = plotW / (model.range * 1.1);
    let plotH = model.hMax * 1.16 * scale;
    if (plotH > MAX_PLOT_H) {
      scale = MAX_PLOT_H / (model.hMax * 1.16);
      plotH = MAX_PLOT_H;
    }
    plotH = Math.max(plotH, MIN_PLOT_H);
    H = Math.round(PAD.top + PAD.bottom + plotH);
    svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
    map = { scale, plotW, plotH };

    grid.replaceChildren();
    axes.replaceChildren();
    const maxX = plotW / scale;
    const maxY = plotH / scale;
    const step = niceStep(Math.max(maxX, maxY), 7);
    const minor = step / 2;
    for (let x = 0; x <= maxX + 1e-9; x += minor) {
      const major = Math.abs(x / step - Math.round(x / step)) < 1e-6;
      el('line', { x1: sx(x), x2: sx(x), y1: sy(0), y2: sy(maxY), class: major ? 'major' : 'minor' }, grid);
      if (major && x > 0 && sx(x) < W - PAD.right - 30) el('text', { x: sx(x), y: sy(0) + 18, 'text-anchor': 'middle', class: 'tick' }, axes).textContent = short.format(x);
    }
    for (let y = 0; y <= maxY + 1e-9; y += minor) {
      const major = Math.abs(y / step - Math.round(y / step)) < 1e-6;
      el('line', { x1: sx(0), x2: sx(maxX), y1: sy(y), y2: sy(y), class: major ? 'major' : 'minor' }, grid);
      if (major && y > 0) el('text', { x: sx(0) - 8, y: sy(y) + 4, 'text-anchor': 'end', class: 'tick' }, axes).textContent = short.format(y);
    }
    el('line', { x1: sx(0), y1: sy(0), x2: W - PAD.right + 8, y2: sy(0), class: 'axis', 'marker-end': `url(#${id}-axis)` }, axes);
    el('line', { x1: sx(0), y1: sy(0), x2: sx(0), y2: PAD.top - 14, class: 'axis', 'marker-end': `url(#${id}-axis)` }, axes);
    el('text', { x: W - PAD.right + 8, y: sy(0) + 18, 'text-anchor': 'end', class: 'axis-label' }, axes).textContent = 'x (m)';
    el('text', { x: sx(0) + 8, y: PAD.top - 12, class: 'axis-label' }, axes).textContent = 'y (m)';
    el('text', { x: sx(0) - 8, y: sy(0) + 18, 'text-anchor': 'end', class: 'tick' }, axes).textContent = '0';

    ledge.setAttribute('x', sx(0) - 10);
    ledge.setAttribute('width', 10);
    ledge.setAttribute('y', sy(model.h0));
    ledge.setAttribute('height', Math.max(0, sy(0) - sy(model.h0)));
    ledge.style.display = model.h0 > 0 ? '' : 'none';

    const samples = 96;
    let d = '';
    for (let i = 0; i <= samples; i++) {
      const p = model.at(model.tFlight * i / samples);
      d += (i ? ' L' : 'M') + sx(p.x).toFixed(2) + ' ' + sy(p.y).toFixed(2);
    }
    ghost.setAttribute('d', d);
    trace.setAttribute('d', d);
    length = trace.getTotalLength ? trace.getTotalLength() : 0;
    if (!length) length = 2000;
    trace.style.strokeDasharray = length + ' ' + length;

    const apexX = sx(model.vx * model.tApex);
    apexLine.setAttribute('x1', sx(0));
    apexLine.setAttribute('x2', apexX);
    apexLine.setAttribute('y1', sy(model.hMax));
    apexLine.setAttribute('y2', sy(model.hMax));
    apexText.setAttribute('x', Math.min(apexX + 10, W - PAD.right - 150));
    apexText.setAttribute('y', sy(model.hMax) - 9);
    apexText.replaceChildren(document.createTextNode('h'), el('tspan', { 'baseline-shift': 'sub', class: 'sub' }), document.createTextNode(' = ' + decimal.format(model.hMaxShown) + ' m'));
    apexText.childNodes[1].textContent = 'máx';

    const yDim = sy(0) + 34;
    rangeLine.setAttribute('d', `M${sx(0)} ${yDim - 5}v10M${sx(0)} ${yDim}H${sx(model.range)}M${sx(model.range)} ${yDim - 5}v10`);
    rangeText.setAttribute('x', (sx(0) + sx(model.range)) / 2);
    rangeText.setAttribute('y', yDim + 17);
    rangeText.textContent = 'alcance = ' + decimal.format(model.rangeShown) + ' m';
    title.textContent = `${label}: lanzamiento a ${short.format(model.v0)} m/s y ${short.format(model.angle)}°`
      + (model.h0 ? ` desde ${short.format(model.h0)} m de altura` : '')
      + `. Altura máxima ${decimal.format(model.hMaxShown)} m, alcance ${decimal.format(model.rangeShown)} m, `
      + `tiempo de vuelo ${decimal.format(model.tFlightShown)} s.`;

    const ratio = model.tFlight < MIN_PLAY ? MIN_PLAY / model.tFlight : model.tFlight > MAX_PLAY ? MAX_PLAY / model.tFlight : 1;
    map.duration = model.tFlight * ratio;
    pace.textContent = ratio === 1 ? 'Tiempo real'
      : ratio > 1 ? 'Cámara lenta, ' + short.format(1 / ratio) + '×' : 'Acelerado ' + short.format(1 / ratio) + '×';
  }

  function setVector(vector, x1, y1, x2, y2, labelX, labelY) {
    const tiny = Math.hypot(x2 - x1, y2 - y1) < 6;
    vector.group.style.opacity = tiny ? '0' : '1';
    vector.line.setAttribute('x1', x1);
    vector.line.setAttribute('y1', y1);
    vector.line.setAttribute('x2', x2);
    vector.line.setAttribute('y2', y2);
    vector.label.setAttribute('x', labelX);
    vector.label.setAttribute('y', labelY);
  }

  // Un solo valor (el tiempo físico) mueve la bola, el trazo, los vectores y las lecturas.
  function draw(t) {
    lastT = t;
    const p = model.at(t);
    const x = sx(p.x);
    const y = sy(p.y);
    ball.setAttribute('cx', x);
    ball.setAttribute('cy', y);
    const fraction = t / model.tFlight;
    trace.style.strokeDashoffset = String(length * (1 - fraction));
    const k = Math.max(24, 34 * W / 560) / Math.max(model.vx, Math.abs(model.vy));
    setVector(vx, x, y, x + model.vx * k, y, x + model.vx * k + 6, y + 16);
    const vyEnd = y - p.vy * k;
    setVector(vy, x, y, x, vyEnd, x - 22, (y + vyEnd) / 2 + 4);
    apexGroup.classList.toggle('is-shown', t >= model.tApex - 1e-6);
    rangeGroup.classList.toggle('is-shown', fraction >= 0.999);
    fields.t.textContent = decimal.format(t);
    fields.x.textContent = decimal.format(p.x);
    fields.y.textContent = decimal.format(p.y);
    fields.vy.textContent = decimal.format(p.vy).replace('-', '−');
    slider.value = String(Math.round(fraction * 1000));
    slider.setAttribute('aria-valuetext', `t = ${decimal.format(t)} s; x = ${decimal.format(p.x)} m; y = ${decimal.format(p.y)} m`);
  }

  function stop() {
    if (playback) playback.stop();
    playback = null;
    stage.classList.remove('is-playing');
  }

  function play() {
    if (!model) return;
    stop();
    played = true;
    if (reduceMotion.matches) {
      draw(model.tApex);
      apexGroup.classList.add('is-shown');
      rangeGroup.classList.add('is-shown');
      return;
    }
    stage.classList.add('is-playing');
    playback = animate(0, model.tFlight, {
      duration: map.duration,
      ease: 'linear',
      onUpdate: draw,
      onComplete: () => stage.classList.remove('is-playing'),
    });
  }

  slider.addEventListener('input', () => {
    stop();
    played = true;
    draw(model.tFlight * Number(slider.value) / 1000);
  });
  replay.addEventListener('click', play);

  const observer = new IntersectionObserver((entries) => {
    visible = entries.some((entry) => entry.isIntersecting);
    if (visible && !played) play();
  }, { threshold: 0.35 });
  observer.observe(stage);
  let lastWidth = 0;
  new ResizeObserver(() => {
    const width = Math.round(Math.min(560, Math.max(330, stage.clientWidth)));
    if (!model || !stage.clientWidth || width === lastWidth) return;
    lastWidth = width;
    layout();
    draw(lastT);
  }).observe(stage);

  return {
    set(params, shown = {}) {
      const next = physics(params);
      next.hMaxShown = shown.h_max ?? next.hMax;
      next.rangeShown = shown.range ?? next.range;
      next.tFlightShown = shown.t_flight ?? next.tFlight;
      const same = model && ['v0', 'angle', 'h0', 'g'].every((key) => model[key] === next[key]);
      if (same) return;
      stop();
      model = next;
      layout();
      played = false;
      draw(reduceMotion.matches ? model.tApex : 0);
      if (reduceMotion.matches) {
        apexGroup.classList.add('is-shown');
        rangeGroup.classList.add('is-shown');
        played = true;
      } else if (visible) {
        play();
      }
    },
    replay: play,
    stop,
  };
}
