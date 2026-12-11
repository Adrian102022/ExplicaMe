import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { existsSync } from 'node:fs';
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
  const page = await browser.newPage();
  const errors = [];
  page.on('pageerror', (error) => errors.push(error.message));
  page.on('console', (message) => {
    if (message.type() === 'error' && /Content Security Policy/.test(message.text())) errors.push(message.text());
  });
  await page.goto(url);
  await page.getByRole('heading', { name: /Convierte cualquier idea/ }).waitFor();
  for (const width of [320, 375, 768, 1024, 1440]) {
    await page.setViewportSize({ width, height: 920 });
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'desbordamiento a ' + width);
    const primary = await page.getByRole('button', { name: 'Crear mi explicación' }).boundingBox();
    assert(primary && primary.width >= 44 && primary.height >= 44);
    if (screenshotDir && (width === 375 || width === 1440)) {
      await page.screenshot({ path: join(screenshotDir, 'explicame-' + width + '.png'), fullPage: true });
    }
  }

  await page.keyboard.press('Tab');
  assert.equal(await page.evaluate(() => document.activeElement.textContent.trim()), 'Ir al contenido');
  await page.keyboard.press('Enter');
  assert.equal(await page.evaluate(() => document.activeElement.id), 'main');

  await page.getByRole('button', { name: 'Crear mi explicación' }).click();
  await page.getByRole('alert').filter({ hasText: '4,000 caracteres' }).waitFor();
  await page.getByRole('button', { name: /El tiro de una pelota/ }).click();
  assert.match(await page.locator('#prompt').inputValue(), /20 m\/s.*40°/);
  assert.equal(await page.evaluate(() => document.activeElement.id), 'prompt');
  await page.getByText('Personalizar', { exact: true }).click();
  assert.equal(await page.getByLabel('Formato').inputValue(), 'vertical');
  assert.equal(await page.getByLabel('Público').inputValue(), 'students');
  await page.getByLabel('Público').selectOption('general');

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
    await page.getByRole('button', { name: 'Crear mi explicación' }).click();
    await page.waitForURL('**/#proyecto/*');
    await page.getByRole('heading', { name: 'Revisa el guion' }).waitFor();
    assert.match(await page.locator('#project-heading').textContent(), launch);
    assert.equal(await page.locator('#result').isVisible(), false);
  }

  await createAndCheck(/20 m\/s a 40°/);
  const projectUrl = page.url();
  await page.getByText('Enunciado y archivos', { exact: true }).click();
  await page.getByText('referencia.txt', { exact: true }).waitFor();
  assert.equal(await page.locator('#measurements dd').count(), 3);
  await page.getByRole('link', { name: 'Mis proyectos' }).click();
  await page.getByRole('link', { name: /Tiro parabólico · 20 m\/s a 40°/ }).first().click();
  assert.equal(page.url(), projectUrl);
  await page.getByRole('heading', { name: 'Revisa el guion' }).waitFor();

  async function approveAndDownload(width, height) {
    await page.getByRole('button', { name: 'Aprobar guion y preparar voz' }).click();
    await page.getByRole('heading', { name: 'Escucha la narración' }).waitFor({ timeout: 60000 });
    await page.waitForFunction(() => document.querySelector('audio').duration > 0);
    assert.equal(await page.locator('#result').isVisible(), false);
    await page.getByRole('button', { name: 'Aprobar voz y producir video' }).click();
    await page.getByRole('heading', { name: 'Video de ensayo' }).waitFor({ timeout: 230000 });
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
    assert.deepEqual(metadata.streams.map((stream) => stream.codec_type).sort(), ['audio', 'video']);
    console.log('MP4 verificado: ' + width + '×' + height + ', ' + metadata.format.duration + ' s, video y audio.');
  }

  if (renderVideo) await approveAndDownload(540, 960);

  await page.setViewportSize({ width: 375, height: 812 });
  await page.getByRole('link', { name: 'Crear', exact: true }).click();
  await page.getByRole('button', { name: /Una piedra desde una altura/ }).click();
  await page.getByText('Personalizar', { exact: true }).click();
  await page.getByLabel('Formato').selectOption('landscape');
  await createAndCheck(/15 m\/s a 35°/);
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  if (renderVideo) await approveAndDownload(1280, 720);
  await page.reload();
  await page.getByRole('heading', { name: /Tiro parabólico · 15 m\/s a 35°/ }).waitFor();
  assert.deepEqual(errors, []);
  console.log('Interacciones, persistencia, navegación con teclado y diseño adaptable verificados en 320, 375, 768, 1024 y 1440 px.');
} finally {
  await browser.close();
}
