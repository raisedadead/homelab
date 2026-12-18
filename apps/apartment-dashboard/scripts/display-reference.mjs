import { existsSync } from 'node:fs';
import { mkdir, readFile, writeFile } from 'node:fs/promises';
import { basename, join } from 'node:path';
import { chromium } from 'playwright';
import { PNG } from 'pngjs';
import { serve } from './serve.mjs';

const [mode, directory, ...extra] = process.argv.slice(2);
if (!['capture', 'check'].includes(mode) || !directory || directory.startsWith('-') || extra.length) {
  throw new Error('Usage: node scripts/display-reference.mjs capture|check <reference-directory>');
}
const images = join(directory, 'images');
const manifest = join(directory, 'render.json');
if (mode === 'capture' && (existsSync(images) || existsSync(manifest))) {
  throw new Error('Reference already exists. Capture into a new directory.');
}

const viewports = [{ width: 1920, height: 1080 }, { width: 1920, height: 1007 }, { width: 1440, height: 900 }];
const options = { deviceScaleFactor: 1, hasTouch: true, reducedMotion: 'reduce', serviceWorkers: 'block' };
const executablePath = process.env.CHROMIUM_EXECUTABLE;

async function screenshot(page, view) {
  await page.locator(`#stage .${view}`).waitFor();
  await page.mouse.move(0, 0);
  await page.evaluate(() => document.activeElement.blur());
  await page.waitForFunction(async () => {
    await document.fonts.ready;
    await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
    return document.fonts.status === 'loaded';
  });
  return page.screenshot({ type: 'png', animations: 'disabled', caret: 'hide' });
}

async function render(browser, url, viewport, theme, frames) {
  const page = await browser.newPage({ ...options, viewport });
  page.setDefaultTimeout(5000);
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  page.on('console', message => { if (message.type() === 'error') errors.push(message.text()); });
  await page.context().route('**/*', route => {
    const request = route.request();
    const target = new URL(request.url());
    const allowed = /^\/(display(?:\/|$)|compare\/|shared\/(?:ui|lake)\.js$)/.test(target.pathname);
    if (target.origin === url && request.method() === 'GET' && allowed) {
      return route.continue();
    }
    errors.push('Blocked unexpected request');
    return route.abort();
  });
  await page.goto(`${url}/display`);
  await page.locator('#stage .daylight').waitFor();
  if (theme === 'day') await page.locator('#stage [data-theme-toggle]').tap();
  const suffix = `${viewport.width}x${viewport.height}-${theme}.png`;
  frames.set(`daylight-${suffix}`, await screenshot(page, 'daylight'));
  await page.locator('#stage [data-enter="living"]').first().tap();
  frames.set(`atlas-${suffix}`, await screenshot(page, 'atlas'));
  await page.close();
  if (errors.length) throw new Error(`${suffix}: ${errors.join('\n')}`);
}

async function compare(name, bytes) {
  const expected = PNG.sync.read(await readFile(join(images, name)));
  const actual = PNG.sync.read(bytes);
  if (expected.width === actual.width && expected.height === actual.height && expected.data.equals(actual.data)) return 0;

  // Dim unchanged pixels; mark changed pixels and missing rows or columns in magenta.
  const width = Math.max(expected.width, actual.width);
  const height = Math.max(expected.height, actual.height);
  const diff = new PNG({ width, height });
  let changed = 0;
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      const offset = (y * width + x) * 4;
      const before = x < expected.width && y < expected.height ? expected.data.readUInt32BE((y * expected.width + x) * 4) : null;
      const after = x < actual.width && y < actual.height ? actual.data.readUInt32BE((y * actual.width + x) * 4) : null;
      if (before !== after) {
        diff.data.writeUInt32BE(0xff00ffff, offset);
        changed++;
      } else {
        const gray = (after >>> 24) >> 2;
        diff.data.writeUInt32BE(gray * 0x01010100 + 255, offset);
      }
    }
  }
  const path = join('output/preview', `diff-${name}`);
  await mkdir('output/preview', { recursive: true });
  await writeFile(path, PNG.sync.write(diff));
  console.error(`${name}: ${changed} changed pixels → ${path}`);
  return changed;
}

const frames = new Map();
const { server, url } = await serve();
let browser;
try {
  browser = await chromium.launch(executablePath ? { executablePath } : { channel: 'chrome' });
  for (const viewport of viewports) {
    for (const theme of ['night', 'day']) await render(browser, url, viewport, theme, frames);
  }
} finally {
  server.close();
  await browser?.close();
}

if (mode === 'capture') {
  const metadata = {
    route: '/display', browser: executablePath ? basename(executablePath) : 'chrome', version: browser.version(),
    platform: process.platform, arch: process.arch, ...options, viewports, images: [...frames.keys()],
  };
  await mkdir(directory, { recursive: true });
  await mkdir(images);
  for (const [name, bytes] of frames) await writeFile(join(images, name), bytes, { flag: 'wx' });
  await writeFile(manifest, JSON.stringify(metadata, null, 2) + '\n', { flag: 'wx' });
  console.log(`Captured ${frames.size} PNGs in ${images}`);
} else {
  let changed = 0;
  for (const [name, bytes] of frames) changed += await compare(name, bytes);
  console.log(`${frames.size} PNGs checked: ${changed} changed pixels`);
  if (changed) process.exitCode = 1;
}
