// Pure helpers for the "Hoje" timeline. Run: node --test frontend/tests/today.test.mjs

// `icon` is a key of the ICON map in app.js (SVG: emoji render as empty boxes without an emoji font).
export const KIND = {
  event: { icon: 'calendar', word: 'evento' },
  task: { icon: 'check', word: 'tarefa' },
  reminder: { icon: 'bell', word: 'lembrete' },
  alarm: { icon: 'clock', word: 'alarme' },
  action: { icon: 'gear', word: 'ação agendada' },
  alert: { icon: 'target', word: 'bloco' },
  bill: { icon: 'card', word: 'conta' },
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

const notDone = (i) => i.status !== 'Feita' && i.status !== 'Mínima';

/** The Início line: the next timed item from now on that is not done, or null. */
export function nextLine(items, now) {
  const next = items.find((i) => i.time && i.time >= now && notDone(i));
  return next ? `próximo: ${next.time} ${next.title}` : null;
}

/** Bills due up to `days` days after `today` (ISO dates compare as text); overdue ones count. */
export function billsSoon(bills, today, days = 7) {
  const end = new Date(`${today}T12:00`);
  end.setDate(end.getDate() + days);
  const last = end.toLocaleDateString('sv-SE');
  return bills.filter((b) => b.due <= last);
}

/** "2 a pagar esta semana" / "nenhuma conta esta semana". */
export const billsLine = (n) => (n ? `${n} a pagar esta semana` : 'nenhuma conta esta semana');
