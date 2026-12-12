import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { existsSync, readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { join } from 'node:path';

const require = createRequire(new URL('../jobs/package.json', import.meta.url));
const { chromium } = require('playwright');
const url = process.env.EXPLICAME_TEST_URL || 'http://127.0.0.1:8000';
const chrome = [process.env.CHROME_PATH, 'C:/Program Files/Google/Chrome/Application/chrome.exe']
  .find((candidate) => candidate && existsSync(candidate));
const browser = await chromium.launch({ executablePath: chrome });
const renderVideo = process.argv.includes('--render');
const screenshotDir = process.env.EXPLICAME_SCREENSHOTS;
try {
  const page = await browser.newPage({ colorScheme: 'dark', reducedMotion: 'reduce' });
  const errors = [];
  page.on('pageerror', (error) => errors.push(error.message));
  page.on('console', (message) => {
    if (message.type() === 'error' && /Content Security Policy/.test(message.text())) errors.push(message.text());
  });
  await page.goto(url);
  await page.getByRole('heading', { level: 1, name: 'De una pregunta a todo un mundo por aprender.' }).waitFor();
  await page.getByRole('heading', { level: 2, name: '¿Qué quieres explicar hoy?' }).waitFor();
  await page.waitForFunction(() => [...document.images].every((image) => image.complete && image.naturalWidth > 0));
  // La portada y el proyecto deben ofrecer los materiales de estudio.
  assert.equal(await page.locator('.artifacts [data-artifact]').count(), 6);
  await page.locator('.artifact-study').getByText('5 ejercicios con solución').waitFor();
  await page.getByRole('button', { name: 'Empezar con un problema' }).click();
  assert.equal(await page.evaluate(() => document.activeElement.id), 'prompt');
  const themeToggle = page.getByRole('button', { name: 'Modo oscuro' });
  assert.equal(await themeToggle.getAttribute('aria-pressed'), 'true');

  for (const theme of ['dark', 'light']) {
    if (theme === 'light') await themeToggle.click();
    assert.equal(await page.locator('html').getAttribute('data-theme'), theme);
    const pairs = await page.evaluate(() => {
      const styles = getComputedStyle(document.documentElement);
      const pairs = [['--ink', '--paper'], ['--ink-2', '--paper'], ['--ink-2', '--sheet'], ['--ink-2', '--wash'],
        ['--olive', '--paper'], ['--olive', '--sheet'], ['--on-forest', '--fill'], ['--on-forest', '--fill-hover'], ['--forest', '--forest-soft'],
        ['--ink-blue', '--sheet'], ['--error', '--error-bg'], ['--warning', '--warning-bg'], ['--success', '--success-bg']];
      const luminance = (name) => {
        const value = styles.getPropertyValue(name).trim().slice(1);
        const hex = value.length === 3 ? Array.from(value, (digit) => digit.repeat(2)).join('') : value;
        const rgb = hex.match(/../g).map((channel) => parseInt(channel, 16) / 255);
        const [r, g, b] = rgb.map((channel) => channel <= .04045 ? channel / 12.92 : ((channel + .055) / 1.055) ** 2.4);
        return .2126 * r + .7152 * g + .0722 * b;
      };
      return pairs.map(([foreground, background]) => {
        const [low, high] = [luminance(foreground), luminance(background)].sort((a, b) => a - b);
        return { foreground, background, ratio: (high + .05) / (low + .05) };
      });
    });
    for (const pair of pairs) assert(pair.ratio >= 4.5, JSON.stringify({ theme, ...pair }));

    for (const width of [320, 375, 768, 1024, 1440]) {
      await page.setViewportSize({ width, height: 900 });
      assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'desbordamiento a ' + width);
      const primary = await page.getByRole('button', { name: 'Crear mi experiencia de aprendizaje' }).boundingBox();
      assert(primary && primary.width >= 44 && primary.height >= 44);
      if (screenshotDir && (width === 375 || width === 1440)) {
        await page.screenshot({ path: join(screenshotDir, 'explicame-' + theme + '-' + width + '.png'), fullPage: true });
      }
    }
  }
  await page.reload();
  assert.equal(await page.locator('html').getAttribute('data-theme'), 'light');

  await page.keyboard.press('Tab');
  assert.equal(await page.evaluate(() => document.activeElement.textContent.trim()), 'Ir al contenido');
  await page.keyboard.press('Enter');
  assert.equal(await page.evaluate(() => document.activeElement.id), 'main');

  await page.getByRole('button', { name: 'Crear mi experiencia de aprendizaje' }).click();
  await page.getByRole('alert').filter({ hasText: '4,000 caracteres' }).waitFor();
  await page.getByRole('button', { name: /El tiro de una pelota/ }).click();
  assert.match(await page.locator('#prompt').inputValue(), /20 m\/s.*40°/);
  assert.equal(await page.evaluate(() => document.activeElement.id), 'prompt');
  await page.locator('#settings-toggle').click();
  assert(await page.getByRole('radio', { name: 'Vertical 9:16' }).isChecked());
  assert(await page.getByRole('radio', { name: 'Estudiantes' }).isChecked());
  assert(await page.getByRole('radio', { name: 'Producir sin pausas' }).isChecked());
  await page.getByRole('radio', { name: 'Revisar guion y voz' }).check();
  await page.getByRole('radio', { name: 'Público general' }).check();
  assert.match(await page.locator('#pref-summary').textContent(), /^Público general, video vertical/);

  const chooser = page.waitForEvent('filechooser');
  await page.getByRole('button', { name: 'Añadir imagen o documento' }).click();
  await (await chooser).setFiles({ name: 'clase.txt', mimeType: 'text/plain', buffer: Buffer.from('Notas de clase.') });
  await page.getByRole('button', { name: 'Quitar clase.txt' }).waitFor();
  await page.getByRole('button', { name: 'Quitar clase.txt' }).click();
  assert.equal(await page.getByRole('button', { name: 'Quitar clase.txt' }).count(), 0);
  await page.locator('#material-files').setInputFiles({
    name: 'referencia.txt', mimeType: 'text/plain', buffer: Buffer.from('Material de referencia.'),
  });

  async function createAndCheck(launch) {
    await page.getByRole('button', { name: 'Crear mi experiencia de aprendizaje' }).click();
    await page.waitForURL('**/#proyecto/*');
    await page.getByRole('heading', { name: 'Revisa el guion' }).waitFor();
    // Workflow visual: cada tarjeta refleja una etapa real del backend.
    await page.getByRole('heading', { name: 'Cómo se produce tu explicación' }).waitFor();
    const wf = page.locator('#workflow');
    for (const key of ['receive', 'interpret', 'tool', 'solve', 'verify', 'teach', 'materials', 'script']) {
      await wf.locator(`[data-key="${key}"][data-state="done"]`).waitFor();
    }
    await wf.locator('[data-key="review_script"][data-state="waiting"]').waitFor();
    for (const key of ['voice', 'render', 'package']) await wf.locator(`[data-key="${key}"][data-state="pending"]`).waitFor();
    assert.ok(await page.locator('.wf-wires g[data-state="done"]').count() >= 7);
    const project = await (await page.request.get(url + '/api/projects/' + new URL(page.url()).hash.split('/')[1])).json();
    assert.deepEqual(Object.keys(project.timeline), ['interpret', 'solve', 'verify', 'teach', 'materials', 'script', 'save_package']);
    await wf.locator('[data-key="verify"] .wf-card').click();
    const panel = page.getByRole('dialog', { name: 'Verificación' });
    await panel.getByText('Ecuaciones de vuelo').waitFor();
    await panel.getByText('Tiempo de ejecución').waitFor();
    assert.equal(await panel.locator('details.wf-tech').evaluate((d) => d.open), false);
    await page.keyboard.press('Escape');
    await panel.waitFor({ state: 'hidden' });
    assert.equal(await page.evaluate(() => document.activeElement?.closest('[data-key]')?.dataset.key), 'verify');
    // La bitácora se conserva en «Detalles de producción».
    await page.locator('.production-details').evaluate((d) => { d.open = true; });
    await page.locator('#stages [data-task="verify"]').getByText('6 comprobaciones superadas.').waitFor();
    assert.match(await page.locator('#project-heading').textContent(), launch);
    assert.equal(await page.locator('#result').isVisible(), false);
  }

  await createAndCheck(/20 m\/s a 40°/);
  const projectUrl = page.url();
  await page.getByText('Archivos adjuntos', { exact: true }).click();
  await page.getByText('referencia.txt', { exact: true }).waitFor();
  const packageNav = page.getByRole('navigation', { name: 'Materiales del paquete' });
  assert.equal(await packageNav.getByRole('link').count(), 9);
  await packageNav.getByRole('link', { name: /Resumen/ }).click();
  await page.locator('#theory summary').click();
  assert.equal(await page.locator('#theory .mini-equations li').count(), 3);
  assert.equal(await page.locator('#measurements dd').count(), 3);
  assert.equal(await page.locator('#given-rows tr').count(), 4);
  await packageNav.getByRole('link', { name: /Verificación/ }).click();
  await page.getByText('Cálculo verificado', { exact: true }).waitFor();
  await packageNav.getByRole('link', { name: /Solución paso a paso/ }).click();
  assert.equal(await page.locator('#calculation-steps li').count(), 8);
  assert.equal(await page.locator('#calculation-steps .step-note').count(), 8);
  assert.match(await page.locator('#final-answers').textContent(), /40.20 m/);
  // Con movimiento reducido la figura muestra el punto más alto sin animar.
  assert.equal(await page.locator('[data-figure="result"] .readout-value').first().textContent(), '1.31');
  await page.locator('[data-figure="result"]').getByRole('slider', { name: 'Tiempo' }).focus();
  await page.keyboard.press('End');
  assert.equal(await page.locator('[data-figure="result"] .readout-value').nth(1).textContent(), '40.20');
  await packageNav.getByRole('link', { name: /Ejercicios similares/ }).click();
  assert.equal(await page.locator('#practice article').count(), 5);
  await page.locator('#practice summary').first().click();
  assert.equal(await page.locator('#practice .equation:visible').count(), 8);
  await page.locator('#practice dd').first().waitFor();
  await packageNav.getByRole('link', { name: /Tarjetas de estudio/ }).click();
  assert.equal(await page.locator('#flashcards details').count(), 5);
  assert.equal(await page.locator('#flashcards p:visible').count(), 0);
  await page.locator('#flashcards summary').first().click();
  await page.locator('#flashcards p').first().waitFor();
  await packageNav.getByRole('link', { name: /Cuestionario/ }).click();
  const quiz = page.locator('#quiz');
  const radios = quiz.getByRole('radio');
  assert.equal(await radios.count(), 20);
  for (const option of [1, 7, 8, 14, 17]) await radios.nth(option).check();
  await quiz.getByRole('button').click();
  await quiz.getByText('Aciertos · 5 de 5').waitFor();
  assert.equal(await quiz.locator('.quiz-feedback:visible').count(), 5);
  await quiz.getByRole('button', { name: 'Volver a practicar' }).click();
  assert.equal(await quiz.locator('input:checked').count(), 0);
  for (const option of [0, 4, 9, 12, 16]) await radios.nth(option).check();
  await quiz.getByRole('button').click();
  await quiz.getByText('Aciertos · 0 de 5').waitFor();
  for (const width of [320, 375, 768, 1024, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    for (const name of [/Ejercicios similares/, /Tarjetas de estudio/, /Cuestionario/, /Resumen/, /Solución paso a paso/]) {
      await packageNav.getByRole('link', { name }).click();
      assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), name + ' a ' + width);
    }
  }
  await packageNav.getByRole('link', { name: /Explicación/ }).click();
  await page.locator('#script-text').waitFor();
  assert((await page.locator('#script-text').textContent()).length > 100);
  await page.getByRole('navigation').getByRole('link', { name: 'Mis proyectos' }).click();
  await page.locator('#history-content').getByRole('link', { name: /Tiro parabólico · 20 m\/s a 40°/ }).first().click();
  assert.equal(page.url(), projectUrl);
  await page.getByRole('heading', { name: 'Revisa el guion' }).waitFor();

  async function approveAndDownload(width, height, automatic = false) {
    if (!automatic) {
      await page.getByRole('button', { name: 'Aprobar guion y preparar voz' }).click();
      await page.getByRole('heading', { name: 'Escucha la narración' }).waitFor({ timeout: 60000 });
      await page.waitForFunction(() => document.querySelector('audio').duration > 0);
      assert.equal(await page.locator('#result').isVisible(), false);
      await page.getByRole('button', { name: 'Aprobar voz y producir video' }).click();
    }
    await page.getByRole('heading', { name: 'Video de ensayo' }).waitFor({ timeout: 300000 });
    await page.waitForFunction(() => document.querySelector('video').duration > 0);
    const actual = await page.locator('video').evaluate((video) => [video.videoWidth, video.videoHeight]);
    assert.deepEqual(actual, [width, height]);
    await page.locator('video').evaluate(async (video) => {
      video.muted = true;
      await video.play();
    });
    await page.waitForFunction(() => document.querySelector('video').currentTime > 0);
    await page.locator('video').evaluate((video) => video.pause());
    const downloading = page.waitForEvent('download');
    await page.getByRole('link', { name: 'Descargar MP4' }).click();
    const download = await downloading;
    assert.match(download.suggestedFilename(), /^explicame-ensayo-.*\.mp4$/);
    const media = spawnSync('ffprobe', ['-v', 'error', '-show_entries', 'stream=codec_type:format=duration',
      '-of', 'json', await download.path()], { encoding: 'utf8' });
    assert.equal(media.status, 0, media.stderr);
    const metadata = JSON.parse(media.stdout);
    const projectId = new URL(page.url()).hash.split('/')[1];
    const saved = await (await page.request.get(url + '/api/projects/' + projectId)).json();
    assert.equal(saved.status, 'completed');
    await page.goto(url + '/#proyecto/' + projectId + '/produccion');
    await page.locator('#workflow [data-key="package"][data-state="done"]').waitFor();
    assert.equal(await page.locator('#workflow .wf-node:not([data-state="done"])').count(), 0);
    for (const key of ['voice', 'render', 'save_video']) assert.equal(saved.timeline[key].state, 'done');
    await page.goto(url + '/#proyecto/' + projectId + '/video');
    assert.equal(saved.educational_package.exercises.length, 5);
    assert.equal(saved.educational_package.solution.answers.range, saved.explanation.calculation.results.range);
    assert.deepEqual(metadata.streams.map((stream) => stream.codec_type).sort(), ['audio', 'video']);
    console.log('MP4 verificado: ' + width + '×' + height + ', ' + metadata.format.duration + ' s, video y audio.');
  }

  if (renderVideo) await approveAndDownload(540, 960);

  await page.setViewportSize({ width: 375, height: 812 });
  await page.getByRole('link', { name: 'Nueva explicación', exact: true }).click();
  await page.getByRole('button', { name: /Una piedra desde una altura/ }).click();
  assert.match(await page.locator('#prompt').inputValue(), /5 metros/);
  await page.locator('#prompt').fill('Una pelota sale del suelo a 15 m/s. Calcula el tiempo de vuelo, la altura máxima y el alcance.');
  await page.locator('#settings-toggle').click();
  await page.getByRole('radio', { name: 'Horizontal 16:9' }).check();
  // Sin pausas solo cuando se produce el video: así la prueba rápida no deja renders en marcha.
  await page.getByRole('radio', { name: renderVideo ? 'Producir sin pausas' : 'Revisar guion y voz' }).check();
  await page.getByRole('button', { name: 'Crear mi experiencia de aprendizaje' }).click();
  await page.waitForURL('**/#proyecto/*');
  const pausedUrl = page.url();
  const angle = page.getByRole('textbox', { name: '¿Con qué ángulo sobre la horizontal se lanza?' });
  await angle.fill('55°');
  await page.getByRole('button', { name: 'Continuar', exact: true }).click();
  if (!renderVideo) await page.getByRole('heading', { name: 'Revisa el guion' }).waitFor();
  await page.waitForFunction(() => /15 m\/s a 55°/.test(document.querySelector('#project-heading').textContent), null, { timeout: 60000 });
  assert.equal(page.url(), pausedUrl);
  assert.match(await page.locator('#project-heading').textContent(), /15 m\/s a 55°/);
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  if (renderVideo) await approveAndDownload(1280, 720, true);
  await page.reload();
  await page.getByRole('heading', { name: /Tiro parabólico · 15 m\/s a 55°/ }).waitFor();
  await packageNav.getByRole('link', { name: /Cuestionario/ }).click();
  await quiz.getByText('21.57 m', { exact: true }).first().waitFor();
  assert.equal(await quiz.getByText('40.20 m', { exact: true }).count(), 0);
  console.log('Guía, ejercicios, tarjetas y cuestionario comprobados en dos proyectos.');
  const motionPage = await browser.newPage({ reducedMotion: 'no-preference' });
  motionPage.on('pageerror', (error) => errors.push(error.message));
  await motionPage.setViewportSize({ width: 1440, height: 900 });
  await motionPage.goto(url);
  await motionPage.locator('.spread').scrollIntoViewIfNeeded();
  // La entrada del paquete termina con todo visible y las líneas que salen del enunciado.
  await motionPage.waitForFunction(() => [...document.querySelectorAll('[data-artifact]')]
    .every((item) => getComputedStyle(item).opacity === '1'), null, { timeout: 8000 });
  assert(await motionPage.locator('.spread-links path').count() > 0);
  await motionPage.goto(projectUrl + '/solucion');
  await motionPage.waitForFunction(() => document.querySelector('[data-figure="result"] .readout-value')?.textContent === '2.62', null, { timeout: 8000 });
  assert.equal(await motionPage.locator('[data-figure="result"] .note-range.is-shown').count(), 1);
  await motionPage.close();
  await page.goto(url + '/#crear');
  await page.locator('#tool-catalog summary').click();
  await page.locator('#tool-list').getByRole('button', { name: 'Ecuación lineal' }).click();
  await page.locator('#settings-panel').evaluate(el => { el.open = true; });
  await page.getByRole('radio', { name: 'Secundaria' }).check();
  await page.getByRole('radio', { name: 'Matemáticas' }).check();
  await page.getByRole('radio', { name: 'Revisar guion y voz' }).check();
  await page.locator('#create-button').click();
  await page.getByRole('heading', { name: 'Revisa el guion' }).waitFor();
  await packageNav.getByRole('link', { name: /Resumen/ }).click();
  assert.equal(await page.locator('#measurements dd').textContent(), '5');
  assert.equal(await page.locator('#given-rows tr').count(), 1);
  await packageNav.getByRole('link', { name: /Solución paso a paso/ }).click();
  assert.equal(await page.locator('.result-plate').isVisible(), false);
  await packageNav.getByRole('link', { name: /Explicación/ }).click();
  await page.locator('#studio-info summary').click();
  assert.match(await page.locator('#script-audience').textContent(), /secundaria/);
  const saving = page.waitForEvent('download');
  await page.getByRole('button', { name: 'Guardar guion y plan de escenas' }).click();
  const file = await saving;
  assert.match(readFileSync(await file.path(), 'utf8'), /Plan de escenas/);
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  console.log('Catálogo, nivel, ecuación y descarga del guion comprobados.');
  assert.deepEqual(errors, []);
  console.log('Temas, contraste, navegación, interacciones y diseño adaptable verificados en 320, 375, 768, 1024 y 1440 px.');
} finally {
  await browser.close();
}
