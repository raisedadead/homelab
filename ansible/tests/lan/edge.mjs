import assert from 'node:assert/strict';
import { createHash, randomBytes } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { createServer } from 'node:http';
import { request } from 'node:https';
import { connect } from 'node:net';

const edge = '172.29.71.2';
const display = 'display.lan.example.test';
const consoleHost = 'console.lan.example.test';
const [, , mode, serial] = process.argv;

function accept(key) {
  return createHash('sha1').update(key + '258EAFA5-E914-47DA-95CA-C5AB0DC85B11').digest('base64');
}

function upstream(name) {
  const server = createServer(({ headers }, response) => {
    response.end(JSON.stringify({
      name, host: headers.host, origin: headers.origin,
      client: headers['x-forwarded-for'], authority: headers['x-forwarded-host'],
      scheme: headers['x-forwarded-proto'],
    }));
  });
  server.on('upgrade', ({ headers }, socket) => {
    const digest = accept(headers['sec-websocket-key']);
    socket.write('HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n' +
      `Connection: Upgrade\r\nSec-WebSocket-Accept: ${digest}\r\n\r\n`);
    socket.write(Buffer.from([0x81, name.length]));
    socket.write(name);
  });
  return server;
}

function get(servername, status, headers = {}, upgrade = false) {
  const key = randomBytes(16).toString('base64');
  const options = {
    host: edge, servername, agent: false, ca: readFileSync('/ca.crt'),
    headers: {
      Host: servername, Origin: `https://${servername}`, ...headers,
      ...(upgrade && { Connection: 'Upgrade', Upgrade: 'websocket',
        'Sec-WebSocket-Version': '13', 'Sec-WebSocket-Key': key }),
    },
  };
  return new Promise((resolve, reject) => {
    const req = request(options);
    req.on('error', reject);
    req.on('socket', socket => socket.on('secureConnect', () => {
      assert.equal(parseInt(socket.getPeerCertificate().serialNumber, 16), Number(serial));
    }));
    req.on('response', response => {
      assert.equal(response.statusCode, status, servername);
      let body = '';
      response.setEncoding('utf8');
      response.on('data', chunk => { body += chunk; });
      response.on('end', () => resolve(status === 200 ? JSON.parse(body) : null));
    });
    req.on('upgrade', (response, socket, head) => {
      assert.equal(status, 101);
      assert.equal(response.headers['sec-websocket-accept'], accept(key));
      socket.unshift(head);
      socket.on('readable', () => {
        const frame = socket.read(9); // FIN + 7-byte "display" or "console" text frame
        if (frame) {
          assert.deepEqual([...frame.subarray(0, 2)], [0x81, 7]);
          socket.destroy();
          resolve(frame.toString('utf8', 2));
        }
      });
    });
    req.end();
  });
}

async function closed(host, port) {
  await assert.rejects(new Promise((resolve, reject) => {
    const socket = connect(port, host, () => { socket.destroy(); resolve(); });
    socket.on('error', reject);
  }), { code: /^(ECONNREFUSED|ENETUNREACH|EHOSTUNREACH)$/ }, `${host}:${port}`);
}

async function probe(client) {
  for (const [host, name] of [[display, 'display'], [consoleHost, 'console']]) {
    if (client === '172.29.71.65' || (name === 'console' && client !== '172.29.71.49')) {
      await get(host, 403);
      continue;
    }
    assert.deepEqual(await get(host, 200), {
      name, host, origin: `https://${host}`, client, authority: host, scheme: 'https',
    });
    assert.equal(await get(host, 101, {}, true), name);
  }
  if (client === '172.29.71.49') {
    await get('unknown.lan.example.test', 403);
    await get(display, 421, { Host: consoleHost });
  }
  if (client === '172.29.71.33') {
    await get(consoleHost, 403, {}, true);
    await get(consoleHost, 400, { 'X-Forwarded-For': '172.29.71.49' });
    await get(display, 400, { 'X-Real-IP': '172.29.71.49' });
    await get(display, 400, { Forwarded: 'for=172.29.71.49' });
    await get(display, 400, { 'X-Forwarded-Host': consoleHost });
    await get(display, 400, { 'X-Forwarded-Proto': 'http' });
    for (const port of [80, 2019, 8080]) await closed(edge, port);
    await closed('172.29.72.4', 8080);
  }
}

if (mode === 'serve') {
  process.umask(0o177);
  upstream('display').listen('/run/lan/display.sock');
  upstream('console').listen(8080, '172.29.72.4');
} else {
  const timeout = setTimeout(() => { throw new Error('edge probe timed out'); }, 8000);
  await probe(mode);
  clearTimeout(timeout);
}
