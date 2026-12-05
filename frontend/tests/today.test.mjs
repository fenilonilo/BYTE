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

import { KIND, billsLine, billsSoon, nextLine } from '../today.js';

test('nextLine picks the next timed item that is not done', () => {
  const items = [
    { time: '08:00', title: 'a' }, { time: '19:00', title: 'Go: Dia 7', status: 'Feita' },
    { time: '19:30', title: 'Go: Dia 8' }, { time: null, title: 'x' },
  ];
  assert.equal(nextLine(items, '10:00'), 'próximo: 19:30 Go: Dia 8');
  assert.equal(nextLine(items, '20:00'), null);
});

test('billsSoon keeps bills due within a week, overdue included', () => {
  const bills = [{ due: '2026-12-01' }, { due: '2026-12-10' }, { due: '2026-12-12' }];
  assert.equal(billsSoon(bills, '2026-12-04').length, 2);
  assert.equal(billsLine(2), '2 a pagar esta semana');
  assert.equal(billsLine(0), 'nenhuma conta esta semana');
});

test('timeline icons are ICON map keys, not emoji', () => {
  for (const k of Object.values(KIND)) assert.match(k.icon, /^[a-z]+$/);
});
