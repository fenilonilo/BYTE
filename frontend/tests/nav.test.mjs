// Run: node --test frontend/tests/nav.test.mjs
import assert from 'node:assert/strict';
import { test } from 'node:test';

import { AREAS, SCREEN_EL, areaOf, screenOf } from '../nav.js';

test('areaOf finds the area of a screen', () => {
  assert.equal(areaOf('cameras'), 'devices');
  assert.equal(areaOf('term'), 'memory');
  assert.equal(areaOf('muse'), 'apps');
  assert.equal(areaOf('nope'), null);
});

test('screenOf maps section targets to screens', () => {
  assert.equal(screenOf('#pane-term', 'memory'), 'term');
  assert.equal(screenOf('#sec-diag', 'settings'), 'diag');
  assert.equal(screenOf('#sec-muse', 'apps'), 'muse');
  assert.equal(screenOf('#fin-bills', 'apps', 'sec-finance'), 'finance');
});

test('screenOf falls back to the area first screen', () => {
  assert.equal(screenOf(null, 'apps'), 'today');
  assert.equal(screenOf('#nope', 'devices'), 'lights');
});

test('every screen has one element and one area', () => {
  const screens = Object.values(AREAS).flatMap((a) => a.screens);
  assert.equal(new Set(screens).size, screens.length);
  assert.deepEqual(Object.keys(SCREEN_EL).sort(), [...screens].sort());
  const els = Object.values(SCREEN_EL);
  assert.equal(new Set(els).size, els.length);
});
