// Run: node --test frontend/tests/documents.test.mjs
import assert from 'node:assert/strict';
import { test } from 'node:test';

import { STATUS_WORD, VIEWER_CSP, VIEWER_SANDBOX, createdText, wrapForViewer } from '../documents.js';

const META = `<meta http-equiv="Content-Security-Policy" content="${VIEWER_CSP}">`;
const BASE = '<base target="_blank">';

test('CSP meta and base come first in an existing head, before title', () => {
  const out = wrapForViewer('<html><head><title>x</title></head><body>hi</body></html>');
  assert.ok(out.includes(`<head>${META}${BASE}<title>x</title>`));
});

test('head with attributes is handled', () => {
  const out = wrapForViewer('<HTML><HEAD lang="pt"><script>1</script></HEAD></HTML>');
  assert.ok(out.indexOf(META) < out.indexOf('<script>'));
  assert.ok(out.indexOf(META) > out.indexOf('<HEAD lang="pt">'));
});

test('no head: both tags are created before any script', () => {
  for (const html of ['<script>alert(1)</script><p>x</p>', '<html><body><script>1</script></body></html>', 'texto']) {
    const out = wrapForViewer(html);
    assert.match(out, /<head>/);
    assert.ok(out.indexOf(META) !== -1 && out.indexOf(BASE) !== -1);
    if (out.includes('<script>')) assert.ok(out.indexOf(META) < out.indexOf('<script>'));
  }
});

test('a "<head>" inside a comment or script before the real head does not win', () => {
  const out = wrapForViewer('<script>"<head>"</script><p>x</p>');
  assert.ok(out.indexOf(META) < out.indexOf('<script>'));
});

test('sandbox never shares the panel origin', () => {
  assert.ok(!VIEWER_SANDBOX.includes('allow-same-origin'));
  assert.equal(VIEWER_SANDBOX, 'allow-scripts allow-popups allow-popups-to-escape-sandbox');
});

test('CSP blocks the network', () => {
  assert.equal(VIEWER_CSP, "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:; font-src data:");
});

test('status words and date', () => {
  assert.deepEqual(STATUS_WORD, { queued: 'na fila', working: 'escrevendo', ready: 'pronto', failed: 'falhou' });
  assert.equal(createdText(new Date(2026, 11, 5, 9, 7).toISOString()), '05/12 09:07');
  assert.equal(createdText('junk'), '');
});
