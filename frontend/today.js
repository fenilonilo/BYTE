// Pure helpers for the "Hoje" timeline. Run: node --test frontend/tests/today.test.mjs

export const KIND = {
  event: { icon: '📅', word: 'evento' },
  task: { icon: '✅', word: 'tarefa' },
  reminder: { icon: '🔔', word: 'lembrete' },
  alarm: { icon: '⏰', word: 'alarme' },
  action: { icon: '⚙️', word: 'ação agendada' },
  alert: { icon: '🎯', word: 'bloco' },
  bill: { icon: '💳', word: 'conta' },
};

export const TASK_STATUSES = ['Feita', 'Mínima', 'Furou'];

/** "HH:MM" from a Date, the same shape the server sends. */
export const clockText = (d) => `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;

/** Untimed first, then by time; ties keep their order. Does not change the input. */
export function sortItems(items) {
  const rank = (i) => (i.time ? 1 : 0);
  return items.map((item, n) => ({ item, n }))
    .sort((a, b) => rank(a.item) - rank(b.item) || (a.item.time || '').localeCompare(b.item.time || '') || a.n - b.n)
    .map(({ item }) => item);
}

/** True once a timed item's minute has passed. Untimed items are never past. */
export const isPast = (item, now) => Boolean(item.time) && item.time < now;

/** Where the current-time marker goes: before the first timed item that is not past (or the end). */
export function markerIndex(items, now) {
  const at = items.findIndex((i) => i.time && i.time >= now);
  return at === -1 ? items.length : at;
}
