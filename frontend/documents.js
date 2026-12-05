// Pure helpers for the Documentos section. Run: node --test frontend/tests/documents.test.mjs
// Generated HTML is untrusted: it runs only in a sandboxed srcdoc iframe, never in the panel's origin.

export const STATUS_WORD = { queued: 'na fila', working: 'escrevendo', ready: 'pronto', failed: 'falhou' };

// No allow-same-origin: the page must not reach the panel's localStorage (refresh token).
export const VIEWER_SANDBOX = 'allow-scripts allow-popups allow-popups-to-escape-sandbox';
export const VIEWER_CSP = "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:; font-src data:";

const GUARD = `<meta http-equiv="Content-Security-Policy" content="${VIEWER_CSP}"><base target="_blank">`;

/** Puts the CSP meta and `<base target="_blank">` first in `<head>` (created if missing). */
export function wrapForViewer(html) {
  const head = /<head(\s[^>]*)?>/i.exec(html);
  const active = /<(script|body|style)[\s>]/i.exec(html); // a "<head>" after these is not the head
  if (head && (!active || head.index < active.index)) {
    const at = head.index + head[0].length;
    return html.slice(0, at) + GUARD + html.slice(at);
  }
  const root = /^\s*(<!doctype[^>]*>\s*)?<html(\s[^>]*)?>/i.exec(html);
  const at = root ? root[0].length : 0;
  return `${html.slice(0, at)}<head>${GUARD}</head>${html.slice(at)}`;
}

const pad = (n) => String(n).padStart(2, '0');

/** `dd/mm HH:MM` in local time; '' for an unreadable date. */
export function createdText(iso) {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  return `${pad(d.getDate())}/${pad(d.getMonth() + 1)} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}
