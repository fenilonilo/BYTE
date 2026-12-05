// Run: node --test frontend/tests/today.test.mjs
import assert from 'node:assert/strict';
import { test } from 'node:test';

import { clockText, isPast, markerIndex, sortItems } from '../today.js';

const at = (time, title = time) => ({ time, title });

test('sortItems puts untimed first, then by time, and keeps ties', () => {
  const sorted = sortItems([at('19:00', 'b'), at(null, 'x'), at('09:30'), at('19:00', 'a'), at('', 'y')]);
  assert.deepEqual(sorted.map((i) => i.title), ['x', 'y', '09:30', 'b', 'a']);
});

test('isPast only for timed items before now', () => {
  assert.equal(isPast(at('09:00'), '10:00'), true);
  assert.equal(isPast(at('10:00'), '10:00'), false);
  assert.equal(isPast(at(null), '23:59'), false);
});

test('markerIndex sits before the first item not yet past', () => {
  const items = sortItems([at(null), at('08:00'), at('12:00'), at('18:00')]);
  assert.equal(markerIndex(items, '09:00'), 2);
  assert.equal(markerIndex(items, '07:00'), 1);
  assert.equal(markerIndex(items, '23:00'), 4);
});

test('clockText pads hours and minutes', () => {
  assert.equal(clockText(new Date(2026, 11, 4, 7, 5)), '07:05');
});
