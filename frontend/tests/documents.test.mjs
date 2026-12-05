// Run: node --test frontend/tests/documents.test.mjs
import assert from 'node:assert/strict';
import { test } from 'node:test';

import { STATUS_WORD, VIEWER_CSP, VIEWER_SANDBOX, createdText, wrapForViewer } from '../documents.js';

const META = `<meta http-equiv="Content-Security-Policy" content="${VIEWER_CSP}">`;
const BASE = '<base target="_blank">';

const GUARD = META + BASE;
const DOCTYPE = '<!DOCTYPE html>';

test('guard is first, whatever the head looks like', () => {
  for (const html of [
    '<!-- <head> --><head><script>x</script>',
    '<html><head><title>x</title></head><body>hi</body></html>',
    '<HTML><HEAD lang="pt"><script>1</script></HEAD></HTML>',
    '<script>"<head>"</script><p>x</p>',
    '<script>1</script><head></head>',
    '<html><body><script>1</script></body></html>',
    'texto',
  ]) assert.ok(wrapForViewer(html).startsWith(GUARD + html), html);
});

test('guard goes right after a doctype, never before it', () => {
  for (const rest of ['<HTML><HEAD><title>t</title>', '<html><body>x</body></html>', '<!-- <head> --><head>']) {
    for (const lead of ['', '\ufeff', '  \n']) {
      const out = wrapForViewer(`${lead}${DOCTYPE}${rest}`);
      assert.equal(out, `${lead}${DOCTYPE}${GUARD}${rest}`);
    }
  }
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
