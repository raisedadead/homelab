import { createServer } from 'node:http';
import { readFile } from 'node:fs/promises';
import { extname } from 'node:path';

// Only these exact paths are public. Never resolve a request against the working tree.
const files = new Map([
  ['/', 'preview/index.html'],
  ['/style.css', 'preview/style.css'],
  ['/preview.js', 'preview/preview.js'],
  ['/frame', 'preview/frame.html'],
  ['/frame.js', 'preview/frame.js'],
  ['/apartment', 'preview/apartment.html'],
  ['/compare', 'preview/compare/index.html'],
  ['/display', 'preview/compare/display.html'],
  ['/controls.js', 'preview/controls.js'],
  ['/miniature.js', 'preview/miniature.js'],
  ['/local/apartment.glb', 'output/apartment.glb'],
  ['/local/three.bundle.min.js', 'output/preview/three.bundle.min.js'],
]);

for (const name of ['apartment.css', 'apartment.js', 'diorama.js', 'shell.js', 'day-rooms.js', 'night-rooms.js']) {
  files.set('/' + name, 'preview/' + name);
}

for (const name of [
  'demo.js', 'details.js', 'compare.js', 'tokens.css', 'compare.css', 'picker.css',
  'home.js', 'display.js', 'display.css',
  'atlas.js', 'atlas.css', 'switchboard.js', 'switchboard.css', 'daylight.js', 'daylight.css',
]) {
  files.set(`/compare/${name}`, `preview/compare/${name}`);
}

for (const name of ['light-color.js', 'snapshots.js', 'ui.js', 'lake.js']) {
  files.set(`/shared/${name}`, `shared/${name}`);
}

for (const name of ['card.json', 'measurements.svg', 'Home-Assistant-3D-Floorplan.js', 'three.bundle.min.js']) {
  files.set('/' + name, 'output/preview/' + name);
}

const types = { '.glb': 'model/gltf-binary', '.html': 'text/html', '.js': 'text/javascript',
  '.css': 'text/css', '.svg': 'image/svg+xml', '.json': 'application/json' };

const policy = "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self' blob:; object-src 'none'; base-uri 'none';";

export async function serve(port = 0) {
  const server = createServer(async (req, res) => {
    const route = req.url.split('?')[0];
    const file = files.get(route);

    if (!file || req.method !== 'GET' || req.headers.host !== `127.0.0.1:${server.address().port}`) {
      res.writeHead(404).end();

      return;
    }

    try {
      const body = await readFile(file);
      const embeddable = route === '/' || route === '/apartment';
      res.writeHead(200, {
        'Content-Type': types[extname(file)] + (file.endsWith('.glb') ? '' : '; charset=utf-8'),
        'Content-Security-Policy': `${policy} frame-ancestors ${embeddable ? "'self'" : "'none'"}; frame-src ${route === '/frame' ? "'self'" : "'none'"}`,
        'X-Frame-Options': embeddable ? 'SAMEORIGIN' : 'DENY',
        'Cache-Control': 'no-store',
        'X-Content-Type-Options': 'nosniff',
      }).end(body);
    } catch {
      res.writeHead(500).end('Preview missing. Run make build.');
    }
  });

  await new Promise((resolve, reject) => server.once('error', reject).listen(port, '127.0.0.1', resolve));

  return { server, url: `http://127.0.0.1:${server.address().port}` };
}

if (import.meta.main) {
  const { url } = await serve(4173);
  console.log(`Synthetic dashboard: ${url}/`);
  console.log(`Frame: ${url}/frame\nWebView: ${url}/frame?webview`);
  console.log(`Apartment mock: ${url}/frame?apartment`);
  console.log(`Compare concepts: ${url}/compare`);
  console.log(`Home display: ${url}/display`);
}
