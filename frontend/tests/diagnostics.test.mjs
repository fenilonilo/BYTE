// Run: node --test frontend/tests/diagnostics.test.mjs
import assert from 'node:assert/strict';
import { test } from 'node:test';

import { chipView, reasons, sortItems, split, withReason } from '../diagnostics.js';

const item = (key, status, reason = '') => ({ key, label: key.toUpperCase(), status, reason });

test('sortItems puts errors first, then partial, ok, off, keeping server order inside a group', () => {
  const sorted = sortItems([item('a', 'ok'), item('b', 'error'), item('c', 'off'), item('d', 'degraded'), item('e', 'error')]);
  assert.deepEqual(sorted.map((i) => i.key), ['b', 'e', 'd', 'a', 'c']);
});

test('split keeps the switched-off ones apart', () => {
  const { shown, off } = split([item('a', 'off'), item('b', 'ok'), item('c', 'error')]);
  assert.deepEqual(shown.map((i) => i.key), ['c', 'b']);
  assert.deepEqual(off.map((i) => i.key), ['a']);
});

test('chipView says ok, or counts the problems and names them', () => {
  assert.deepEqual(chipView([item('a', 'ok'), item('b', 'off')]), { ok: true, text: 'Sistema ok', title: 'Tudo funcionando.' });
  const view = chipView([item('a', 'error', 'token recusado'), item('b', 'degraded', 'só leitura'), item('c', 'ok')]);
  assert.equal(view.ok, false);
  assert.equal(view.text, '2 problemas');
  assert.equal(view.title, 'A: token recusado; B: só leitura');
  assert.equal(chipView([item('a', 'error', 'x')]).text, '1 problema');
});

test('reasons and withReason explain an unavailable section', () => {
  const map = reasons([item('weather', 'error', 'tempo esgotado'), item('lights', 'ok'), item('music', 'off')]);
  assert.deepEqual(map, { weather: 'tempo esgotado' });
  assert.equal(withReason('Previsão indisponível agora.', map.weather), 'Previsão indisponível agora. Tempo esgotado.');
  assert.equal(withReason('Previsão indisponível agora.', undefined), 'Previsão indisponível agora.');
});
