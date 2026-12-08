// Pure helpers for the Diagnóstico section and the header chip. Run: node --test frontend/tests/diagnostics.test.mjs

export const STATUS_WORD = { ok: 'ok', off: 'desligado', degraded: 'parcial', error: 'erro' };
const ORDER = { error: 0, degraded: 1, ok: 2, off: 3 };

/** Errors first, then partial, then ok; the server order is kept inside each group. */
export const sortItems = (items) => items
  .map((item, i) => [item, i])
  .sort(([a, i], [b, j]) => ORDER[a.status] - ORDER[b.status] || i - j)
  .map(([item]) => item);

export const isProblem = (item) => item.status === 'error' || item.status === 'degraded';

/** Rows shown up front and the collapsed "Desligados". */
export function split(items) {
  return { shown: sortItems(items.filter((i) => i.status !== 'off')), off: items.filter((i) => i.status === 'off') };
}

/** The header chip: "Sistema ok" or "2 problemas"; the tooltip names them. */
export function chipView(items) {
  const bad = items.filter(isProblem);
  if (!bad.length) return { ok: true, text: 'Sistema ok', title: 'Tudo funcionando.' };
  return {
    ok: false,
    text: `${bad.length} problema${bad.length > 1 ? 's' : ''}`,
    title: bad.map((i) => `${i.label}: ${i.reason}`).join('; '),
  };
}

/** key -> reason for the items that are failing, so a section can say why it is unavailable. */
export const reasons = (items) => Object.fromEntries(items.filter(isProblem).map((i) => [i.key, i.reason]));

/** "Previsão indisponível agora." + " Falta X." when the diagnostics know why. */
export const withReason = (text, reason) => (reason ? `${text} ${reason[0].toUpperCase()}${reason.slice(1)}.` : text);
