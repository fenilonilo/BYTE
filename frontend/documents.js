// Pure helpers for the Documentos section. Run: node --test frontend/tests/documents.test.mjs
// Generated HTML is untrusted: it runs only in a sandboxed srcdoc iframe, never in the panel's origin.

export const STATUS_WORD = { queued: 'na fila', working: 'escrevendo', ready: 'pronto', failed: 'falhou' };

// No allow-same-origin: the page must not reach the panel's localStorage (refresh token).
export const VIEWER_SANDBOX = 'allow-scripts allow-popups allow-popups-to-escape-sandbox';
export const VIEWER_CSP = "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:; font-src data:";

const GUARD = `<meta http-equiv="Content-Security-Policy" content="${VIEWER_CSP}"><base target="_blank">`;

/**
 * Puts the CSP meta and `<base target="_blank">` first in the document, right after a doctype if
 * any (before it would force quirks mode). Bare meta/base before other content are parsed into
 * the real head, so no regex has to find the head (comments and scripts can fake one).
 */
export function wrapForViewer(html) {
  const at = /^[\s\ufeff]*<!doctype[^>]*>/i.exec(html)?.[0].length ?? 0;
  return html.slice(0, at) + GUARD + html.slice(at);
}

const pad = (n) => String(n).padStart(2, '0');

/** `dd/mm HH:MM` in local time; '' for an unreadable date. */
export function createdText(iso) {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  return `${pad(d.getDate())}/${pad(d.getMonth() + 1)} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}
