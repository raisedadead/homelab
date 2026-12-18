// Run from the app directory. Never serve a private layout, even on loopback.
import { execFileSync, spawnSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { chromium } from 'playwright';

function transact(directory, input = '') {
  return spawnSync('.venv/bin/python', ['-B', '-m', 'scripts.display_author', directory], {
    input, encoding: 'utf8', maxBuffer: 40 * 1024 * 1024, stdio: ['pipe', 'pipe', 'ignore'],
  });
}

export function authorPage(browser) {
  return browser.newPage({ offline: true, serviceWorkers: 'block', acceptDownloads: false });
}

export async function edit(page, directory) {
  const initial = transact(directory);
  if (initial.status !== 0) throw new Error('Invalid private inputs');
  const { revision, ...layout } = JSON.parse(initial.stdout);
  const bundle = execFileSync('bun', ['build', 'display/author.js', '--target=browser', '--format=iife', '--minify'],
    { encoding: 'utf8' });
  const digest = createHash('sha256').update(bundle).digest('base64');
  const policy = `default-src 'none'; script-src 'sha256-${digest}'; style-src 'unsafe-inline'; ` +
    "img-src data:; base-uri 'none'; form-action 'none'";
  const css = readFileSync('display/view.css', 'utf8') + readFileSync('display/editor.css', 'utf8');
  if (/<\/script/i.test(bundle) || /<\/style/i.test(css)) throw new Error('Unsafe bundle');

  try {
    await page.route('**/*', route => route.abort());
    await page.setContent(`<!doctype html><html lang="en" data-scheme="atlas"><head>
      <meta http-equiv="Content-Security-Policy" content="${policy}">
      <title>Display layout · Mac preferences</title><style>${css}</style></head>
      <body><script>${bundle}</script></body></html>`);
    const draft = await page.evaluate(data => window.authorLayout(data), layout);
    if (!draft) return 'cancelled';
    const result = transact(directory, JSON.stringify({ revision, preferences: JSON.parse(draft) }));
    if (result.status === 0) return 'saved';
    const message = result.status === 2 ? 'Inputs changed elsewhere. Reopen the editor before saving.' :
      'Could not verify the save. Check the private inputs and reopen the editor.';
    await page.evaluate(text => {
      const dialog = document.querySelector('dialog');
      dialog.inert = false;
      const close = dialog.querySelector('[data-cancel]');
      close.textContent = 'Close';
      const status = dialog.querySelector('[role=status]');
      status.textContent = text;
      dialog.replaceChildren(dialog.querySelector('header'), status);
      close.focus();
      return new Promise(resolve => { dialog.onclose = () => resolve(); });
    }, message);
    return result.status === 2 ? 'conflict' : 'failed';
  } finally {
    await page.close();
  }
}

if (import.meta.main) {
  let browser;
  try {
    const executablePath = process.env.CHROMIUM_EXECUTABLE;
    if (!executablePath || process.argv.length !== 3) throw new Error('Missing arguments');
    browser = await chromium.launch({ executablePath, headless: false,
      args: ['--disable-webgl', '--host-resolver-rules=MAP * ~NOTFOUND'] });
    const outcome = await edit(await authorPage(browser), process.argv[2]);
    console.log(`Local preferences: ${outcome}. No package published.`);
    if (outcome === 'conflict' || outcome === 'failed') process.exitCode = 1;
  } catch {
    console.error('Editor interrupted. Check private inputs, CHROMIUM_EXECUTABLE and the local toolchain.');
    process.exitCode = 1;
  } finally {
    await browser?.close();
  }
}
