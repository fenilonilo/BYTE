// Run: node --test frontend/tests/controls.test.mjs
import assert from 'node:assert/strict';
import { test } from 'node:test';

import { formatValue, monthCells, parseValue, wrapScroll } from '../controls.js';

test('monthCells december 2026 is 5 weeks from Nov 29', () => {
  const c = monthCells(2026, 11);
  assert.equal(c.length, 35);
  assert.equal(c[0].getDate(), 29);
  assert.equal(c[34].getDate(), 2);
});

test('monthCells february 2026 starts on its first Sunday', () => {
  const c = monthCells(2026, 1);
  assert.equal(c[0].getMonth(), 1);
  assert.equal(c.length, 28);
});

test('formatValue/parseValue round-trip every mode', () => {
  const d = new Date(2026, 11, 8, 8, 5);
  assert.equal(formatValue(d, 'datetime'), '2026-12-08T08:05');
  assert.equal(formatValue(d, 'date'), '2026-12-08');
  assert.equal(formatValue(d, 'time'), '08:05');
  assert.equal(formatValue(d, 'month'), '2026-12');
  for (const m of ['datetime', 'date', 'time', 'month']) {
    assert.equal(formatValue(parseValue(formatValue(d, m), m), m), formatValue(d, m));
  }
});

test('parseValue of an empty string is now', () => {
  assert.ok(Math.abs(parseValue('', 'datetime') - Date.now()) < 1000);
});

test('wrapScroll keeps the middle copy', () => {
  assert.equal(wrapScroll(100, 864), 964);
  assert.equal(wrapScroll(1400, 864), 536);
  assert.equal(wrapScroll(900, 864), 900);
  assert.equal(wrapScroll(5, 0), 5);
});
