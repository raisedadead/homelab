import assert from 'node:assert/strict';
import { createSocket } from 'node:dgram';
import { getServers, resolve4 } from 'node:dns/promises';
import { once } from 'node:events';
import { readFileSync } from 'node:fs';
import { createServer } from 'node:http';
import { get } from 'node:https';
import { connect } from 'node:net';

const edge = '172.29.74.2';
const edge6 = 'fd00:29:74::2';
const trial = 'trial.lan.example.test';
const sibling = 'display.lan.example.test';
const client = process.argv[2];

async function refused(name) {
  // Unbound can refuse a source with a header-only reply, which c-ares
  // reports as EBADRESP. Check the wire status, not a generic lookup failure.
  const query = Buffer.from([
    0x12, 0x34, 1, 0, 0, 1, 0, 0, 0, 0, 0, 0, // RD, one question
    ...name.split('.').flatMap(label => [label.length, ...Buffer.from(label)]),
    0, 0, 1, 0, 1, // A IN
  ]);
  const socket = createSocket('udp4');
  try {
    socket.connect(53, edge);
    await once(socket, 'connect');
    socket.send(query);
    const [answer] = await once(socket, 'message');
    assert.ok(answer.length >= 12);
    assert.equal(answer.readUInt16BE(0), query.readUInt16BE(0));
    assert.equal(answer.readUInt16BE(2) & 0xfa0f, 0x8005, `expected REFUSED for ${name}`);
    assert.equal(answer.readUInt16BE(6), 0, 'unexpected DNS answer');
  } finally {
    socket.close();
  }
}

async function request(name, status, headers = {}) {
  // Keep SNI and verification tied to the URL even when overriding Host.
  const options = { ca: readFileSync('/ca.crt'), servername: name, agent: false, family: 4, headers };
  // Only negative probes simulate a client that knows the IP despite DNS denial.
  if (status !== 200) options.lookup = (_, __, done) => done(null, edge, 4);
  const [response] = await once(get(`https://${name}/`, options), 'response');
  assert.equal(response.socket.localAddress, client);
  assert.equal(response.socket.remoteAddress, edge);
  assert.equal(response.statusCode, status, name);
  let body = '';
  for await (const chunk of response) body += chunk;
  if (status === 200) assert.equal(body, `${trial} via https from ${client}`);
}

async function probe() {
  assert.deepEqual(getServers(), [edge]);
  if (client === '172.29.74.33') {
    // First connection uses the guest's normal hostname lookup on a cold cache.
    await request(trial, 200);
    assert.deepEqual(await resolve4(trial), [edge]);
    await assert.rejects(resolve4(sibling), { code: 'ENOTFOUND' });
    await request(trial, 421, { Host: sibling });
    await assert.rejects(request(sibling), {
      code: /^(ERR_SSL_TLSV1_ALERT_INTERNAL_ERROR|ERR_TLS_CERT_ALTNAME_INVALID)$/,
    });
  } else {
    await refused(trial);
    await request(trial, 403);
    await request(trial, 400, { 'X-Forwarded-For': '172.29.74.33' });
  }
  // Outside both the local zone and Unbound's built-in negative .test zone.
  await refused('outside.example.org');
  for (const [host, port] of [[edge, 80], [edge, 8080], [edge, 2019], [edge6, 53], [edge6, 443]]) {
    const socket = connect(port, host);
    try {
      await assert.rejects(once(socket, 'connect'), { code: 'ECONNREFUSED' }, `${host}:${port}`);
    } finally {
      socket.destroy();
    }
  }
}

if (client === 'serve') {
  process.umask(0o177);
  createServer(({ headers }, response) => {
    response.end(`${headers.host} via ${headers['x-forwarded-proto']} from ${headers['x-forwarded-for']}`);
  }).listen('/run/lan/trial.sock');
} else {
  const timeout = setTimeout(() => { throw new Error('pilot probe timed out'); }, 8000);
  await probe();
  clearTimeout(timeout);
}
