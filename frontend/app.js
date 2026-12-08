import { api, MOCK, signIn as signInDevice, signedIn, token } from './api.js';
import * as art from './art.js';
import { STATUS_WORD, chipView, reasons, sortItems, withReason } from './diagnostics.js';
import { IDLE_WARN_SECONDS, createVoice } from './live.js';
import { createAtom } from './atom.js';
import { connectProjectTerm, paneView } from './project-term.js';
import { HANDOFF, coreState, isActive, noteLook, phaseText, placeholder, route } from './lynus.js';
import { createLynusCore } from './lynus-core.js';
import { panelSocket } from './panel-socket.js';
import { wsUrl } from './server.js';
import { STATUS_WORD as DOC_STATUS, VIEWER_SANDBOX, createdText, wrapForViewer } from './documents.js';
import { createTerminal } from './terminal.js';
import { countdown, elapsed, urgency } from './time.js';
import { KIND, TASK_STATUSES, billsLine, billsSoon, clockText, isPast, markerIndex, nextLine } from './today.js';
import { CONDITION_WORD, chart, dayLabel, hourLabel, rangeBar } from './weather.js';
import { SCREEN_EL, areaOf, screenOf } from './nav.js';
import { monthCells, mountPicker, mountSeg } from './controls.js';

const $ = (sel, root = document) => root.querySelector(sel);
const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)');

function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === false || v == null) continue;
    if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else if (k === 'class') el.className = v;
    else el.setAttribute(k, v === true ? '' : v);
  }
  el.append(...children.flat().filter((c) => c != null && c !== false));
  return el;
}
const svg = (d, solid = false) => {
  const s = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  s.setAttribute('viewBox', '0 0 16 16');
  s.setAttribute('aria-hidden', 'true');
  s.innerHTML = solid ? `<path d="${d}" fill="currentColor" stroke="none"/>` : `<path d="${d}"/>`;
  return s;
};
// A line icon on the 24-unit grid the redesign uses.
const icon = (inner) => {
  const s = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  s.setAttribute('viewBox', '0 0 24 24');
  s.setAttribute('class', 'i');
  s.setAttribute('aria-hidden', 'true');
  s.innerHTML = inner;
  return s;
};
const WARN = '<path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/><path d="M12 9v4M12 17h.01"/>';
const BELL = '<path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9"/><path d="M10.3 21a1.94 1.94 0 0 0 3.4 0"/>';
const ALARM = '<circle cx="12" cy="13" r="8"/><path d="M12 9v4l2 2M5 3 2 6M22 6l-3-3"/>';
const ICON = {
  play: 'M4.5 2.8v10.4L13 8z', pause: 'M4 3h3v10H4zM9 3h3v10H9z',
  next: 'M3.5 3v10L10 8zM11 3h1.6v10H11z', prev: 'M12.5 3v10L6 8zM3.4 3H5v10H3.4z',
  shuffle: 'M2 4.5h2.5c3 0 4 7 7 7H14M2 11.5h2.5c1.2 0 2-1 2.7-2.3M9 6.6C9.6 5.4 10.3 4.5 11.5 4.5H14M12.5 3 14 4.5 12.5 6M12.5 10 14 11.5 12.5 13',
  trash: 'M3 4.5h10M6.5 4.5V3h3v1.5M4.5 4.5l.6 8.5h5.8l.6-8.5',
  minus: 'M3.5 8h9', plus: 'M3.5 8h9M8 3.5v9',
  calendar: 'M3 3.5h10v9.5H3zM3 6.5h10M5.5 2v2.5M10.5 2v2.5',
  check: 'M3.5 8.5l3 3 6-6.5',
  bell: 'M4 11V7a4 4 0 0 1 8 0v4l1 1H3zM6.5 13.5a1.5 1.5 0 0 0 3 0',
  clock: 'M8 2.5a5.5 5.5 0 1 0 0 11 5.5 5.5 0 0 0 0-11zM8 5v3.2l2 1.3',
  gear: 'M8 5.5a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5zM8 1.8v1.7M8 12.5v1.7M1.8 8h1.7M12.5 8h1.7M3.6 3.6l1.2 1.2M11.2 11.2l1.2 1.2M3.6 12.4l1.2-1.2M11.2 4.8l1.2-1.2',
  target: 'M8 2.5a5.5 5.5 0 1 0 0 11 5.5 5.5 0 0 0 0-11zM8 5.2a2.8 2.8 0 1 0 0 5.6 2.8 2.8 0 0 0 0-5.6zM8 7.4v1.2',
  card: 'M2 4h12v8H2zM2 6.8h12M4 10h2.5',
  dot: 'M7 8h2',
};

// One-shot motion (a chain tug, a coin landing); looping motion lives in style.css.
const play = (el, frames, opts) => { if (el && !reducedMotion.matches) el.animate(frames, opts); };
const SPRING = 'cubic-bezier(0.3, 1.6, 0.5, 1)';
const looks = (box, sel, cls) => new Map([...box.querySelectorAll(sel)].map((n) => [n.dataset.key, n.classList.contains(cls)]));
// A re-render builds fresh nodes. Showing the old look for one style pass lets CSS transitions play
// for a change made elsewhere (by voice, by the phone app). Returns whether `cls` was switched on.
function carry(node, was, cls) {
  const now = node.classList.contains(cls);
  if (was === undefined || was === now) return false;
  node.classList.toggle(cls, was);
  node.getBoundingClientRect();
  node.classList.toggle(cls, now);
  return now;
}

const MODES = { cool: 'frio', dry: 'seco', fan: 'ventilar', auto: 'auto' };
const FANS = { auto: 'auto', low: 'baixa', mid: 'média', high: 'alta', nature: 'natural' };
const KINDS = { track: 'faixa', album: 'álbum', playlist: 'playlist', artist: 'artista' };
const AGENT_LABEL = { idle: 'em espera', listening: 'ouvindo', thinking: 'pensando', speaking: 'falando' };
const VOICE_LABEL = { off: 'desligada', wake: 'esperando “Ei Byte”', connecting: 'conectando', listening: 'ouvindo', thinking: 'pensando', speaking: 'falando' };
const SECTION_TAG = { health: 'saúde', lights: 'luzes', climate: 'clima', music: 'música', today: 'hoje', agenda: 'agenda', finance: 'finanças', alerts: 'alertas', weather: 'tempo', memory: 'memória', docs: 'documentos', lists: 'listas', cameras: 'câmeras' };

const brl = (cents) => (cents / 100).toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' });
const localDate = (d = new Date()) => d.toLocaleDateString('sv-SE');
const mmss = (ms) => {
  const s = Math.max(0, Math.floor(ms / 1000));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
};
const tzOffset = () => {
  const m = -new Date().getTimezoneOffset();
  const a = Math.abs(m);
  return `${m >= 0 ? '+' : '-'}${String(Math.floor(a / 60)).padStart(2, '0')}:${String(a % 60).padStart(2, '0')}`;
};
const temp = (t) => t.toLocaleString('pt-BR', { minimumFractionDigits: t % 1 ? 1 : 0, maximumFractionDigits: 1 });

const state = { diag: {}, lights: null, climates: null, music: null, devices: null, reminders: null, conversationId: null, since: 0 };
// ---------------------------------------------------------------- terminal

const hm = (d) => d.toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' });
const term = createTerminal({
  out: $('#term-out'), form: $('#term-form'), input: $('#term-input'),
  commands: {
    status: { help: 'estado do agente, da voz e da conversa', run: () => {
      renderAgent();
      return [...document.querySelectorAll('#sec-agent [data-fact]')]
        .map((d) => `${d.dataset.fact.padEnd(16)} ${d.textContent}`).join('\n');
    } },
    lembretes: { help: 'lembretes e alarmes pendentes', run: async () => {
      await loadReminders(true);
      if (!state.reminders?.length) return 'nenhum lembrete ou alarme';
      return state.reminders.map((r) => {
        const ms = new Date(r.at) - Date.now();
        return `${(ms > 0 ? countdown(ms) : dueWord(r)).padEnd(8)} ${r.text} · ${r.kind} ${hm(new Date(r.at))} · ${r.id}`;
      }).join('\n');
    } },
    luzes: { help: 'estado das luzes', run: () => (state.lights?.length
      ? state.lights.map((l) => `${l.name.padEnd(14)} ${lightMeta(l)}`).join('\n') : 'nenhuma luz lida') },
    agenda: { help: 'eventos de hoje', run: async () => {
      const { events } = await api.events(localDate());
      return events.length
        ? events.map((e) => `${hm(new Date(e.start))}  ${e.title} (${e.duration_minutes} min)`).join('\n') : 'nada hoje';
    } },
    atualizar: { help: 'relê casa, lembretes, agenda e gastos', run: async () => {
      await Promise.all([refreshAll(null), loadReminders(true), loadAgenda(true), loadFinance(true)]);
      return 'ok';
    } },
    falar: { help: 'abre ou fecha a conversa por voz', run: () => { voice.toggle(); } },
    nova: { help: 'começa uma conversa de chat nova', run: () => { newConversation(); } },
    hora: { help: 'data e hora local', run: () => new Date().toLocaleString('pt-BR', { dateStyle: 'full', timeStyle: 'medium' }) },
    sair: { help: 'encerra a sessão do painel', run: () => { signOut(); } },
  },
});

let atom = null;
let agentAtom = null; // small copies: Agente screen and the composer's voice button;
let talkAtom = null; // each renders only while shown
let busy = 0;
let speaking = 0;
let timers = [];
let voiceState = 'off';

// ---------------------------------------------------------------- agent state

// Connecting already buffers the mic, so the orb eases straight into listening (no frantic detour).
const VOICE_AGENT = { connecting: 'listening', listening: 'listening', thinking: 'thinking', speaking: 'speaking' };

function setAgent(name) {
  // A live voice session owns the orb; chat activity shows only outside it.
  const effective = VOICE_AGENT[voiceState] || (speaking > 0 ? 'speaking' : busy > 0 ? 'thinking' : name);
  document.body.dataset.agent = effective;
  $('#agent-state').textContent = voiceState === 'connecting' ? 'conectando' : AGENT_LABEL[effective];
  atom?.setState(effective);
  agentAtom?.setState(effective);
  talkAtom?.setState(effective);
}
function idleOrListening() {
  const input = $('#chat-input');
  setAgent(document.activeElement === input && input.value.trim() ? 'listening' : 'idle');
}
async function withAgent(promise) {
  busy++;
  setAgent('thinking');
  try { return await promise; } finally { busy--; idleOrListening(); }
}

// ---------------------------------------------------------------- feedback

// The server describes climate state with enum values and dot decimals; show them in pt-BR.
const climateText = (text) => text
  .replace(/\bmodo (cool|dry|fan|auto)\b/g, (_, m) => `modo ${MODES[m]}`)
  .replace(/\bventilador (auto|low|mid|high|nature)\b/g, (_, f) => `ventilador ${FANS[f]}`)
  .replace(/\d+\.\d+/g, (n) => Number(n).toLocaleString('pt-BR'));

const noteTimers = {};
function note(section, text, isError = false) {
  const el = $(`[data-note="${section}"]`);
  if (!el) return;
  el.textContent = section === 'climate' ? climateText(text) : text;
  el.classList.toggle('error', isError);
  if (text) term.log(SECTION_TAG[section] || section, el.textContent, isError ? 'error' : '');
  clearTimeout(noteTimers[section]);
  if (!isError) noteTimers[section] = setTimeout(() => { el.textContent = ''; }, 6000);
}

function handleError(section, err) {
  if (err.status === 401) {
    if (!token.get()) return; // already signed out; a late reply must not blame the token
    return signOut('Token recusado. Entre de novo.');
  }
  const msg = err.status === 504
    ? `Sem resposta do aparelho: estado desconhecido. Relendo antes de tentar de novo.`
    : err.status >= 500 ? 'O servidor falhou ao executar. Tente de novo em instantes.'
    : err.message;
  note(section, msg, true);
  // An offline or unknown Connect device usually means the device list moved on.
  if (section === 'music' && (err.status === 422 || err.status === 504)) loadDevices();
}

const skeleton = () => h('div', { class: 'skeleton', 'aria-hidden': 'true' }, h('span'), h('span'), h('span'));
const empty = (title, hint) => h('div', { class: 'empty-state' }, h('strong', {}, title), hint);
const sectionError = (text, retry) => h('div', { class: 'section-error', role: 'alert' },
  h('span', {}, text), h('button', { class: 'btn small', type: 'button', onclick: retry }, 'Tentar de novo'));

// Re-rendering destroys focused controls, so background refreshes skip a section in use.
const inUse = (el) => el.contains(document.activeElement) && document.activeElement !== el;

// ---------------------------------------------------------------- confirmation

let pendingExpiry = 0;
function clearPending(root) {
  root.querySelectorAll('.pending').forEach((p) => p.remove());
}

/** Show an inline Confirm/Cancel strip. Nothing runs until the owner presses Confirm. */
function showPending(summary, host, { onConfirm, onCancel, before = null }) {
  const scope = host.closest('.transcript, .console') || host;
  clearPending(scope);
  const node = $('#tpl-pending').content.firstElementChild.cloneNode(true);
  node.setAttribute('role', 'group');
  node.setAttribute('aria-label', `Confirmação pendente: ${summary}`);
  node.tabIndex = -1;
  $('.summary', node).textContent = summary;
  const yes = $('[data-confirm]', node);
  const no = $('[data-cancel]', node);
  yes.addEventListener('click', async () => {
    yes.disabled = no.disabled = true;
    yes.setAttribute('aria-busy', 'true');
    await onConfirm();
    node.remove();
  });
  no.addEventListener('click', () => { node.remove(); onCancel(); });
  host.insertBefore(node, before);
  node.focus({ preventScroll: true });
  node.scrollIntoView({ block: 'nearest', behavior: reducedMotion.matches ? 'auto' : 'smooth' });
  return node;
}

function showPanelPending(summary, section, onDone) {
  const sec = section ? $(`#sec-${section} .vb`) : $('#global-pending');
  const node = showPending(summary, sec, {
    before: section ? $('.note', sec) : null,
    onConfirm: async () => {
      try {
        const res = await withAgent(api.confirm(true));
        note(section || 'lights', res.message);
        onDone?.();
      } catch (err) {
        if (err.status === 409) note(section || 'lights', 'A confirmação expirou. Peça de novo.', true);
        else handleError(section || 'lights', err);
      }
      refreshAll(section);
      if (!section) { loadAgenda(true); loadFinance(true); } // restored after a reload: owner unknown
    },
    onCancel: () => {
      api.confirm(false).catch(() => {});
      note(section || 'lights', 'Cancelado. Nada foi executado.');
    },
  });
  clearTimeout(pendingExpiry);
  pendingExpiry = setTimeout(() => {
    if (!node.isConnected) return;
    node.remove();
    note(section || 'lights', 'A confirmação expirou sem resposta. Nada foi executado.');
  }, 60_000);
}

async function runAction(section, call, onDone) {
  clearPending(document); // the server drops a pending action on any new request
  try {
    const res = await withAgent(call());
    if (res.status === 'pending_confirmation') {
      showPanelPending(res.pending_confirmation?.summary || res.message, section, onDone);
      return;
    }
    note(section, res.message);
    onDone?.();
  } catch (err) {
    handleError(section, err);
  }
  await refreshAll(section);
}

// ---------------------------------------------------------------- scenes

// Scene names come from the server; a keyword picks the card's icon and colour.
const SCENE_LOOK = [
  [/noite|dormir|sono/i, '103,160,255', '<path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9z"/>'],
  [/cinema|filme|tv/i, '150,88,255', '<rect x="2" y="5" width="20" height="13" rx="2"/><path d="M8 21h8"/>'],
  [/leitura|ler|estudo/i, '0,221,249', '<path d="M2 4h7a3 3 0 0 1 3 3v13a2 2 0 0 0-2-2H2zM22 4h-7a3 3 0 0 0-3 3v13a2 2 0 0 1 2-2h8z"/>'],
  [/dia|manh|acord/i, '255,196,107', '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>'],
  [/./, '94,224,160', '<path d="M12 3l1.9 5.8L20 10l-5 3.7L16.9 20 12 16.3 7.1 20 9 13.7 4 10l6.1-1.2z"/>'],
];

async function loadScenes() {
  const row = $('#scenes-row');
  try {
    const { scenes } = await api.scenes();
    row.hidden = !scenes.length;
    row.replaceChildren(...scenes.map((name, i) => {
      const [, c, path] = SCENE_LOOK.find(([re]) => re.test(name));
      return h('button', {
        class: 'scene rise', type: 'button', style: `--i:${i};--c:${c}`,
        onclick: () => runAction('lights', () => api.runScene(name)),
      }, h('i', {}, icon(path)), name);
    }));
  } catch {
    row.hidden = true; // no scenes row is better than a broken one
  }
}

// ---------------------------------------------------------------- lights

const hsl = (hue, sat, light) => {
  const a = sat * Math.min(light, 1 - light);
  const f = (n) => { const k = (n + hue / 30) % 12; return Math.round(255 * (light - a * Math.max(-1, Math.min(k - 3, 9 - k, 1)))); };
  return `${f(0)},${f(8)},${f(4)}`;
};
// The card glows in the lamp's own colour (an r,g,b triplet for --c).
function glowRgb(l) {
  if (l.mode === 'colour') return hsl(l.color.hue, Math.max(35, l.color.saturation) / 100, 0.6);
  const t = l.color_temperature / 100;
  return [255 - 32 * t, 194 + 37 * t, 122 + 133 * t].map(Math.round).join(',');
}
function lightMeta(l) {
  if (l.available === false) return 'sem resposta agora';
  if (!l.power) return 'desligada';
  if (l.mode === 'colour') return `cor · matiz ${l.color.hue}°`;
  if (l.mode === 'scene') return 'cena';
  if (l.mode === 'music') return 'ritmo da música';
  return l.color_temperature < 50 ? 'branco quente' : 'branco frio';
}
function rangeFill(input, out, suffix = '%') {
  const v = `${((input.value - input.min) / (input.max - input.min)) * 100}%`;
  input.style.setProperty('--fill', v);
  input.style.setProperty('--v', v);
  if (out) out.textContent = `${input.value}${suffix}`;
}

const SWATCHES = [
  { label: 'Branco quente', css: '#ffc46b', change: { color_temperature: 0 }, white: 0 },
  { label: 'Branco frio', css: '#fff4e0', change: { color_temperature: 100 }, white: 100 },
  { label: 'Ciano', css: '#00ddf9', change: { hue: 187, saturation: 100 }, hue: 187 },
  { label: 'Violeta', css: '#9658ff', change: { hue: 262, saturation: 100 }, hue: 262 },
  { label: 'Rosa', css: '#ff7a8a', change: { hue: 352, saturation: 100 }, hue: 352 },
];
const hueGap = (a, b) => Math.min(Math.abs(a - b), 360 - Math.abs(a - b));
function swatchOn(l) {
  if (l.mode === 'colour') return SWATCHES.filter((w) => 'hue' in w).reduce((x, y) => (hueGap(y.hue, l.color.hue) < hueGap(x.hue, l.color.hue) ? y : x));
  if (l.mode === 'white') return l.color_temperature < 50 ? SWATCHES[0] : SWATCHES[1];
  return null;
}

function lightCard(l, i) {
  const level = l.mode === 'colour' ? l.color.brightness : l.brightness;
  const away = l.available === false;
  const bulb = h('div', { class: 'bulb' }, icon('<path d="M9 18h6M10 21h4M12 3a6 6 0 0 0-4 10.5c.6.6 1 1.4 1 2.5h6c0-1.1.4-1.9 1-2.5A6 6 0 0 0 12 3z"/>'));
  const card = h('article', { class: `card lamp s4 rise ${away ? 'na' : l.power ? 'on' : 'off'}`, style: `--i:${i};--c:${glowRgb(l)}`, 'data-key': l.name },
    h('div', { class: 'top-r' }, bulb, away
      ? h('span', { class: 'chip' }, h('span', { class: 'd' }), 'sem resposta')
      : h('button', {
        class: `sw${l.power ? ' on' : ''}`, type: 'button', role: 'switch', 'aria-checked': String(l.power), 'aria-label': `Ligar ${l.name}`,
        onclick: (e) => {
          // The card answers the hand at once; the state read after the command corrects it if it failed.
          const on = !l.power;
          e.currentTarget.classList.toggle('on', on);
          card.classList.toggle('on', on);
          card.classList.toggle('off', !on);
          runAction('lights', () => api.setLight(l.name, { power: on }));
        },
      })),
    h('div', {}, h('h4', {}, l.name), h('span', { class: 'muted' }, lightMeta(l))));
  if (away) return card;
  const out = h('b', {});
  const range = h('input', {
    class: 'range', type: 'range', min: 1, max: 100, value: level, 'aria-label': `Brilho de ${l.name}`,
    oninput: () => rangeFill(range, out),
    onchange: () => {
      const b = Number(range.value);
      const change = l.mode === 'colour' ? { hue: l.color.hue, saturation: l.color.saturation, brightness: b } : { brightness: b };
      runAction('lights', () => api.setLight(l.name, change));
    },
  });
  rangeFill(range, out);
  const on = swatchOn(l);
  card.append(
    h('div', { class: 'lv' }, range, out),
    h('div', { class: 'swatches', role: 'group', 'aria-label': `Cor de ${l.name}` }, SWATCHES.map((w) => h('button', {
      type: 'button', class: w === on ? 'on' : '', style: `--s:${w.css}`, 'aria-label': w.label, 'aria-pressed': String(w === on),
      onclick: () => runAction('lights', () => api.setLight(l.name, { ...w.change, brightness: Number(range.value) })),
    }))));
  return card;
}

function setCount(key, text) {
  const n = $(`[data-count="${key}"]`);
  if (n) n.textContent = text ?? '';
}

function renderLights() {
  const list = $('#lights-list');
  const lit = state.lights?.filter((l) => l.power && l.available !== false) ?? [];
  setCount('lights', state.lights?.length ? `${lit.length}/${state.lights.length}` : '');
  $('#lights-off').disabled = !lit.length;
  $('#sec-lights .head p').textContent = state.lights?.length
    ? `${lit.length} de ${state.lights.length} acesa${state.lights.length === 1 ? '' : 's'}` : 'Lâmpadas da casa';
  if (state.lights === null) return list.replaceChildren(sectionError(withReason('Luzes indisponíveis agora.', state.diag.lights), () => refreshAll('lights')));
  if (!state.lights.length) return list.replaceChildren(empty('Nenhuma luz configurada.', 'Adicione as lâmpadas na configuração do servidor.'));
  if (list.matches(":active")) return; // a drag on a slider must not be cut by a state read
  list.classList.toggle('settled', list.childElementCount > 0); // cards rise once, not on every state read
  const was = looks(list, '.lamp', 'on');
  list.replaceChildren(...state.lights.map(lightCard));
  list.querySelectorAll('.lamp').forEach((lamp) => carry(lamp, was.get(lamp.dataset.key), 'on'));
}

function lightsOff() {
  const lit = state.lights?.filter((l) => l.power && l.available !== false) ?? [];
  runAction('lights', async () => {
    const res = await Promise.allSettled(lit.map((l) => api.setLight(l.name, { power: false })));
    const failed = res.filter((r) => r.status === 'rejected').length;
    return { status: 'done', message: failed ? `${failed} luz(es) não responderam.` : 'Todas as luzes apagadas.' };
  });
}

// ---------------------------------------------------------------- climate

const tempDebounce = {};
// The mono comma is as wide as a digit; a tighter sans comma keeps "23,5" reading as one number.
const tempParts = (t) => {
  const [int, dec] = temp(t).split(',');
  return dec ? [int, h('span', { class: 'dec' }, ','), dec] : [int];
};
const NS = 'http://www.w3.org/2000/svg';
const svgEl = (tag, attrs) => {
  const el = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
  return el;
};
// 270° thermostat ring: 41 ticks, a track and the value arc (16–30 °C over the track's 556 px).
function dialSvg() {
  const svg = svgEl('svg', { viewBox: '0 0 300 300', 'aria-hidden': 'true' });
  const defs = svgEl('defs', {});
  const grad = svgEl('linearGradient', { id: 'cold', x1: 0, y1: 0, x2: 1, y2: 1 });
  grad.append(svgEl('stop', { offset: 0, 'stop-color': '#67a0ff' }), svgEl('stop', { offset: 1, 'stop-color': '#00ddf9' }));
  defs.append(grad);
  const ticks = svgEl('g', { class: 'ticks' });
  for (let k = 0; k <= 40; k++) {
    const a = (k / 40) * 1.5 * Math.PI;
    const r2 = k % 5 ? 142 : 146;
    ticks.append(svgEl('line', { x1: 150 + 138 * Math.cos(a), y1: 150 + 138 * Math.sin(a), x2: 150 + r2 * Math.cos(a), y2: 150 + r2 * Math.sin(a) }));
  }
  svg.append(defs, ticks,
    svgEl('circle', { class: 'trk', cx: 150, cy: 150, r: 118, 'stroke-dasharray': '556 742' }),
    svgEl('circle', { class: 'val', cx: 150, cy: 150, r: 118, 'stroke-dasharray': '0 742' }));
  return svg;
}
const dialArc = (svg, t) => $('.val', svg).setAttribute('stroke-dasharray', `${556 * Math.min(1, Math.max(0, (t - 16) / 14))} 742`);

function segOf(id, label, values, current, disabled, onPick) {
  const select = h('select', { id }, Object.entries(values).map(([v, text]) => h('option', { value: v, selected: v === current }, text)));
  const wrap = h('div', { class: 'field' }, h('label', { for: id, class: 'lbl' }, label), select);
  mountSeg(select);
  const seg = select.nextElementSibling;
  seg.classList.add('full');
  seg.setAttribute('aria-label', label);
  seg.querySelectorAll('button').forEach((b) => { b.disabled = disabled; });
  select.addEventListener('change', () => onPick(select.value));
  return wrap;
}

function climateBlock(c, i) {
  const away = c.available === false;
  const off = !c.power || away;
  const set = (change) => runAction('climate', () => api.setClimate(c.name, change));
  let target = c.target_temperature;
  const tempEl = h('span', { class: 'temp', 'aria-live': 'polite' }, away ? '–' : tempParts(target), h('sup', {}, '°C'));
  const dial = dialSvg();
  if (!away) dialArc(dial, target);
  const nudge = (delta) => {
    target = Math.min(30, Math.max(18, Math.round(target + delta)));
    tempEl.replaceChildren(...tempParts(target), h('sup', {}, '°C'));
    dialArc(dial, target);
    clearTimeout(tempDebounce[c.name]);
    tempDebounce[c.name] = setTimeout(() => {
      delete tempDebounce[c.name];
      set({ target_temperature: target });
    }, 1500); // one command after the owner stops clicking
  };
  const sw = (key, label) => h('button', {
    class: `sw${c[key] ? ' on' : ''}`, type: 'button', role: 'switch', 'aria-checked': String(Boolean(c[key])), 'aria-label': label, disabled: away || (key !== 'power' && off),
    onclick: () => set({ [key]: !c[key] }),
  });
  const row = (key, label, sub, rgb, path) => h('div', { class: 'row' },
    h('div', { class: 'ico', style: `--c:${rgb}` }, icon(path)),
    h('div', { class: 'grow' }, h('b', {}, label), h('span', { class: 'muted' }, sub)),
    sw(key, label));
  return h('div', { class: `clima${off ? ' off' : ''}`, 'data-key': c.name },
    h('article', { class: 'card rise', style: `--i:${i * 2}` },
      h('div', { class: 'card-h' },
        h('span', { class: 'eyebrow' }, icon('<path d="M14 14.8V4a2 2 0 0 0-4 0v10.8a4 4 0 1 0 4 0z"/>'), c.name),
        h('div', { class: 'card-tools' }, h('span', { class: 'sub' }, away ? 'sem resposta' : c.power ? 'Ligado' : 'Desligado'), sw('power', `Ligar ${c.name}`))),
      c.has_error ? h('p', { class: 'warn card-warn', role: 'alert' }, 'O aparelho está reportando erro.') : null,
      h('div', { class: 'dial-wrap' }, h('div', { class: 'dial' }, dial,
        h('div', { class: 'center' },
          h('span', { class: 'mode' }, away ? 'indisponível' : off ? 'desligado' : MODES[c.mode] ?? c.mode),
          tempEl,
          h('span', { class: 'muted' }, away ? '' : `ambiente ${temp(c.current_temperature)}°`)),
        h('div', { class: 'steps' },
          h('button', { class: 'round', type: 'button', disabled: off, 'aria-label': 'Diminuir um grau', onclick: () => nudge(-1) }, '−'),
          h('button', { class: 'round', type: 'button', disabled: off, 'aria-label': 'Aumentar um grau', onclick: () => nudge(1) }, '+')))),
      h('div', { class: 'card-b' },
        segOf(`mode-${i}`, 'Modo', MODES, c.mode, off, (v) => set({ mode: v })),
        segOf(`fan-${i}`, 'Ventilação', FANS, c.fan_speed, off, (v) => set({ fan_speed: v })))),
    h('div', { class: 'stack' },
      h('div', { class: 'tiles rise', style: `--i:${i * 2 + 1}` },
        h('div', { class: 'tile card' }, h('small', {}, 'Ambiente'), h('b', {}, away ? '–' : `${temp(c.current_temperature)}°`), h('small', {}, 'agora')),
        h('div', { class: 'tile card' }, h('small', {}, 'Alvo'), h('b', {}, away ? '–' : `${temp(c.target_temperature)}°`), h('small', {}, off ? 'desligado' : MODES[c.mode] ?? c.mode))),
      h('article', { class: 'card fill rise', style: `--i:${i * 2 + 2}` },
        h('div', { class: 'card-h' }, h('span', { class: 'eyebrow' }, 'Opções')),
        h('div', { class: 'card-b' },
          row('swing', 'Oscilar', 'a aleta varre o ambiente', '0,221,249', '<path d="M4 12a8 8 0 0 1 16 0M8 12a4 4 0 0 1 8 0"/><path d="M12 12v8"/>'),
          row('power_save', 'Economia', 'menos consumo, ajuste suave', '94,224,160', '<path d="M11 20A7 7 0 0 1 9.8 6.1C15.5 5 17 4.5 19 2c1 2 2 4.2 2 8 0 5.5-4.8 10-10 10z"/><path d="M2 21c0-3 1.9-5.4 5.1-6"/>'),
          away ? h('p', { class: 'help' }, 'Sem contato com o aparelho agora. Ele volta sozinho quando responder.') : null))));
}

function renderClimate() {
  const box = $('#climate-list');
  const first = state.climates?.[0];
  setCount('climate', first && first.available !== false ? `${temp(first.target_temperature)}°` : '');
  const chip = $('#climate-chip');
  chip.hidden = !state.climates?.length;
  const ok = state.climates?.every((c) => c.available !== false);
  chip.className = `chip ${ok ? 'ok' : 'bad'}`;
  chip.replaceChildren(h('span', { class: 'd' }), ok ? 'conectado' : 'sem resposta');
  $('#sec-climate .head p').textContent = state.climates?.length ? `LG ThinQ · ${state.climates.map((c) => c.name).join(', ')}` : 'LG ThinQ';
  if (state.climates === null) return box.replaceChildren(sectionError(withReason('Ar-condicionado indisponível agora.', state.diag.climate), () => refreshAll('climate')));
  if (!state.climates.length) return box.replaceChildren(empty('Nenhum ar-condicionado configurado.', 'Configure o LG ThinQ no servidor.'));
  if (box.matches(':active') || Object.keys(tempDebounce).length) return; // mid-adjustment: keep the owner's numbers
  box.replaceChildren(...state.climates.map(climateBlock));
}

// ---------------------------------------------------------------- music

// A stable two-colour gradient per name: covers and result art without fetching images.
function artOf(name) {
  let n = 0;
  for (const ch of name || '') n = (n * 31 + ch.charCodeAt(0)) >>> 0;
  return `--a1:hsl(${n % 360} 80% 62%);--a2:hsl(${(n >> 8) % 360} 70% 28%)`;
}
// Real cover art from Spotify's public oEmbed (no token): the API's MusicItem carries no image.
const COVERS = new Map();
const CDN = /^https:\/\/[\w.-]+\.(spotifycdn|scdn)\.(com|co)\/[\w/.-]+$/;
function coverOf(uri) {
  if (!COVERS.has(uri)) {
    COVERS.set(uri, fetch(`https://open.spotify.com/oembed?url=${encodeURIComponent(uri)}`)
      .then((r) => (r.ok ? r.json() : null))
      .then((j) => (CDN.test(j?.thumbnail_url || '') ? j.thumbnail_url : null))
      .catch(() => null));
  }
  return COVERS.get(uri);
}
function paintArt(el, item) {
  el.setAttribute('style', artOf(item?.name));
  el.dataset.uri = item?.uri || '';
  if (MOCK || !item?.uri?.startsWith('spotify:')) return;
  coverOf(item.uri).then((url) => {
    if (url && el.dataset.uri === item.uri) el.style.setProperty('--img', `url("${url}")`);
  });
}
const MUSIC_ICON = {
  shuffle: '<path d="M16 3h5v5M4 20 21 3M21 16v5h-5M15 15l6 6M4 4l5 5"/>',
  prev: '<path d="M19 20 9 12l10-8zM5 19V5"/>',
  next: '<path d="m5 4 10 8-10 8zM19 5v14"/>',
  play: '<path d="m6 4 14 8-14 8z"/>',
  pause: '<rect x="6" y="4" width="4" height="16" rx="1"/><rect x="14" y="4" width="4" height="16" rx="1"/>',
  vol: '<path d="M11 5 6 9H2v6h4l5 4zM15.5 8.5a5 5 0 0 1 0 7"/>',
};

function renderMusic() {
  const box = $('#music-now');
  const m = state.music;
  const cover = $('#music-cover');
  if (m === null) {
    cover.hidden = true;
    return box.replaceChildren(sectionError(withReason('Spotify indisponível agora.', state.diag.music), () => refreshAll('music')));
  }
  cover.hidden = false;
  const item = m.item;
  if (cover.dataset.uri !== (item?.uri || '')) paintArt(cover, item);
  cover.classList.toggle('playing', m.playing);
  if (box.matches(':active')) return; // mid-drag on the volume
  const out = h('b', { class: 'mono vol-out' });
  const vol = h('input', {
    class: 'range', type: 'range', min: 0, max: 100, value: m.volume, 'aria-label': 'Volume',
    oninput: () => rangeFill(vol, out, ''),
    onchange: () => runAction('music', () => api.controlMusic({ volume: Number(vol.value) })),
  });
  rangeFill(vol, out, '');
  const ctl = (label, path, body, extra = {}) => h('button', {
    class: 'icon-btn', type: 'button', 'aria-label': label,
    onclick: () => runAction('music', () => api.controlMusic(body)), ...extra,
  }, icon(path));
  const ratio = m.duration_ms ? Math.min(1, m.progress_ms / m.duration_ms) : 0;
  // The polled playback state is fresher than the device list: move the "active" mark with it.
  const listed = state.devices?.devices?.find((x) => x.name === m.device);
  if (listed) state.devices.devices.forEach((x) => { x.active = x === listed; });
  renderDevices();
  box.replaceChildren(
    h('span', { class: 'eyebrow' }, m.playing ? h('span', { class: 'eq', 'aria-hidden': 'true' }, h('i'), h('i'), h('i'), h('i')) : null, m.playing ? 'Tocando agora' : 'Pausado'),
    item ? h('h2', {}, item.name) : h('h2', { class: 'idle' }, 'Nada tocando'),
    h('p', { class: 'sub' }, item ? [item.artist, KINDS[item.kind], m.device].filter(Boolean).join(' · ') : 'Toque para retomar ou escolha algo na busca.'),
    h('div', { class: 'prog', 'aria-hidden': 'true' },
      h('span', { id: 'music-pos' }, mmss(m.progress_ms)),
      h('div', { class: 'bar' }, h('i', { id: 'music-bar', style: `width:${ratio * 100}%` })),
      h('span', {}, mmss(m.duration_ms))),
    h('div', { class: 'transport' },
      ctl('Modo aleatório', MUSIC_ICON.shuffle, { shuffle: !m.shuffle }, { 'aria-pressed': String(m.shuffle) }),
      ctl('Faixa anterior', MUSIC_ICON.prev, { skip: 'previous' }),
      h('button', {
        class: 'play', type: 'button', 'aria-label': m.playing ? 'Pausar' : 'Tocar',
        onclick: () => runAction('music', () => (m.playing ? api.controlMusic({ paused: true }) : api.play({}))),
      }, icon(m.playing ? MUSIC_ICON.pause : MUSIC_ICON.play)),
      ctl('Próxima faixa', MUSIC_ICON.next, { skip: 'next' }),
      h('div', { class: 'volume' }, icon(MUSIC_ICON.vol), vol, out)),
  );
}

// Spotify Connect devices: `state.devices` is {devices, default} | {error} | null (not loaded).
const NO_DEVICES = 'Nenhum dispositivo online. Abra o Spotify no BatCaverna (Chromecast) e toque Atualizar.';
let devicesAt = 0;

async function loadDevices() {
  devicesAt = Date.now();
  if (!state.devices) $('#music-devices').replaceChildren(h('span', { class: 'muted' }, 'procurando aparelhos…'));
  const btn = $('#devices-refresh');
  btn.setAttribute('aria-busy', 'true');
  try {
    state.devices = await api.musicDevices();
  } catch (err) {
    if (err.status === 401) return handleError('music', err);
    state.devices = { error: err.status >= 500 || !err.status ? 'Não consegui listar os aparelhos do Spotify.' : err.message };
  } finally {
    btn.removeAttribute('aria-busy');
  }
  if (token.get()) renderDevices(true); // a reply landing after sign-out must not repaint names
}

function renderDevices(force = false) {
  const box = $('#music-devices');
  const d = state.devices;
  if (!d || (!force && inUse(box))) return;
  if (d.error) return box.replaceChildren(h('span', { class: 'devices-msg error' }, d.error));
  if (!d.devices.length) return box.replaceChildren(h('span', { class: 'devices-msg' }, NO_DEVICES));
  const playing = state.music?.playing;
  const shown = [...d.devices];
  if (d.default && !shown.some((x) => x.name === d.default)) shown.push({ name: d.default, offline: true });
  box.replaceChildren(...shown.map((x) => h('button', {
    type: 'button', class: x.active ? 'on' : x.offline ? 'off' : '', 'aria-pressed': String(Boolean(x.active)), disabled: x.offline,
    title: x.offline ? 'Aparelho padrão offline' : x.volume == null ? '' : `volume ${x.volume}`,
    onclick: () => !x.active && runAction('music', () => api.selectMusicDevice(x.name), loadDevices),
  }, x.active && playing ? h('span', { class: 'eq', 'aria-hidden': 'true' }, h('i'), h('i'), h('i'), h('i')) : null,
  x.offline ? `${x.name} · offline` : x.name)));
}

function tickMusic() {
  const m = state.music;
  if (!m?.playing || !m.duration_ms) return;
  m.progress_ms = Math.min(m.duration_ms, m.progress_ms + 1000);
  const bar = $('#music-bar');
  if (bar) bar.style.width = `${(m.progress_ms / m.duration_ms) * 100}%`;
  const pos = $('#music-pos');
  if (pos) pos.textContent = mmss(m.progress_ms);
}

async function loadResults(fetcher, emptyText) {
  const list = $('#music-results');
  list.replaceChildren(skeleton());
  try {
    const { items } = await withAgent(fetcher());
    if (!items.length) return list.replaceChildren(empty(emptyText, 'Tente outro termo ou outro tipo.'));
    list.replaceChildren(...items.map((it) => h('div', { class: 'track' },
      (() => { const a = h('div', { class: 'art' }); paintArt(a, it); return a; })(),
      h('div', { style: 'min-width:0' }, h('b', {}, it.name), h('span', { class: 'muted' }, [it.artist, KINDS[it.kind]].filter(Boolean).join(' · '))),
      h('button', {
        class: 'pl', type: 'button', 'aria-label': `Tocar ${it.name}`,
        onclick: () => runAction('music', () => api.play({ uri: it.uri })),
      }, icon(MUSIC_ICON.play)))));
  } catch (err) {
    list.replaceChildren();
    handleError('music', err);
  }
}

// ---------------------------------------------------------------- today

const SOURCE_WORD = { calendar: 'agenda', reminders: 'lembretes', actions: 'ações', bills: 'contas', notion: 'tarefas do Notion' };

const KIND_RGB = { event: '103,160,255', task: '94,224,160', reminder: '0,221,249', alarm: '150,88,255', action: '150,88,255', alert: '255,122,138', bill: '255,196,107' };
const isDone = (i) => i.status === 'Feita' || i.status === 'Mínima';

function taskSeg(item) {
  const select = h('select', { 'aria-label': `Status de ${item.title}` }, TASK_STATUSES.map((st) => h('option', { value: st }, st)));
  select.selectedIndex = TASK_STATUSES.indexOf(item.status); // -1: no status yet, no button lit
  const wrap = h('div', { class: 'task-seg' }, select);
  mountSeg(select);
  select.addEventListener('change', async () => {
    try {
      await withAgent(api.setTaskStatus(item.id, select.value));
      note('today', `${item.title}: ${select.value}.`);
    } catch (err) {
      handleError('today', err);
    }
    loadToday(true);
  });
  return wrap;
}

function todayRow(item, past, i) {
  const kind = KIND[item.kind] || { icon: 'dot', word: item.kind };
  const right = item.kind === 'task' && item.id ? taskSeg(item)
    : item.status ? h('span', { class: `chip${item.kind === 'bill' ? ' warn' : ''}` }, item.status) : null;
  return h('div', { class: `ev rise${past ? ' past' : ''}${isDone(item) ? ' done' : ''}`, role: 'listitem', style: `--i:${i};--c:${KIND_RGB[item.kind] ?? '0,221,249'}` },
    h('span', { class: 't' }, item.time || 'dia todo'),
    h('div', { style: 'min-width:0' },
      h('h4', {}, h('i', { 'aria-hidden': 'true' }), h('span', { class: 'sr-only' }, `${kind.word}: `), item.title),
      h('small', {}, [kind.word, item.detail].filter(Boolean).join(' · '))),
    right);
}

function renderProgress(items, now) {
  const total = items.length;
  const done = items.filter((i) => isDone(i) || (i.kind !== 'task' && isPast(i, now))).length;
  const pct = total ? Math.round((done / total) * 100) : 0;
  $('#today-ring').style.setProperty('--p', pct);
  $('#today-done').textContent = total ? `${done}/${total}` : '–';
  $('#today-pct').textContent = total ? `${pct}% do dia` : '';
  $('#today-mood').textContent = !total ? 'Dia livre' : pct >= 70 ? 'Bom ritmo' : pct >= 35 ? 'No caminho' : 'Começando o dia';
  const left = items.filter((i) => !isDone(i) && !(i.kind !== 'task' && isPast(i, now))).slice(0, 3).map((i) => i.title.toLowerCase());
  $('#today-left').textContent = left.length ? `Falta: ${left.length > 1 ? `${left.slice(0, -1).join(', ')} e ${left.at(-1)}` : left[0]}.` : total ? 'Tudo feito por hoje.' : 'Nada marcado.';
}

function renderToday(data) {
  const list = $('#today-list');
  if (list.matches(':active')) return; // mid-click on a status: the next read draws it
  const now = clockText(new Date());
  const at = markerIndex(data.items, now);
  const rows = data.items.map((item, i) => todayRow(item, isPast(item, now), i));
  if (!data.items.length) rows.push(empty('Dia livre.', 'Nada marcado para hoje. Aproveite, ou peça ao Byte para planejar algo.'));
  else rows.splice(at, 0, h('div', { class: 'now', role: 'listitem', 'aria-label': `Agora, ${now}` }, `${now} · agora`));
  if (data.unavailable.length) {
    rows.push(h('p', { class: 'muted unavailable-line', role: 'status' },
      `Indisponível agora: ${data.unavailable.map((src) => SOURCE_WORD[src] || src).join(', ')}.`));
  }
  list.classList.toggle('settled', list.childElementCount > 0);
  list.replaceChildren(...rows);
  $('#today-sub').textContent = `${new Date().toLocaleDateString('pt-BR', { weekday: 'long', day: 'numeric', month: 'long' }).replace(/^./, (c) => c.toUpperCase())} · ${data.items.length} ite${data.items.length === 1 ? 'm' : 'ns'}`;
  setCount('today', data.items.length ? String(data.items.filter((i) => !isDone(i) && !isPast(i, now)).length || '') : '');
  renderProgress(data.items, now);
  state.todayItems = data.items;
  renderPreviews();
}

let weekRead = false;
async function loadToday(quiet = false) {
  const list = $('#today-list');
  if (!quiet && !list.children.length) list.replaceChildren(skeleton());
  if (!weekRead) { weekRead = true; showWeek(); }
  try {
    renderToday(await api.today());
  } catch (err) {
    if (err.status === 401) return handleError('today', err);
    if (!quiet) list.replaceChildren(sectionError('Não consegui ler o dia.', () => loadToday()));
  }
}

async function showWeek() {
  const box = $('#today-week-text');
  box.textContent = 'Lendo a semana…';
  try {
    box.textContent = (await api.weeklyReport()).text.replace(/^Semana:\s*/, '');
  } catch {
    box.textContent = 'Não consegui ler a semana agora.';
  }
}

async function showDayCard(front) {
  const box = $('#today-card');
  box.hidden = front === 'day';
  if (front === 'day') return;
  box.textContent = 'Lendo o card…';
  try {
    box.textContent = `${front === 'go' ? 'Go' : 'Corrida'}: ${(await api.dayCard(front)).text}`;
  } catch (err) {
    box.textContent = err.status === 503 ? 'Planos não configurados no servidor.' : 'Não consegui ler o card agora.';
  }
}

// ---------------------------------------------------------------- agenda
// One day as an hour column (56 px per hour) beside a month calendar.

const HOUR_PX = 56;
const EVENT_RGB = ['103,160,255', '150,88,255', '94,224,160', '255,196,107', '0,221,249', '255,122,138'];
const minutesOf = (d) => d.getHours() * 60 + d.getMinutes();

function eventBlock(e, first, i) {
  const start = new Date(e.start);
  const end = new Date(start.getTime() + e.duration_minutes * 60_000);
  const top = ((minutesOf(start) - first * 60) / 60) * HOUR_PX + 8;
  const height = Math.max(26, (e.duration_minutes / 60) * HOUR_PX - 6);
  return h('div', { class: `blk${height < 50 ? ' row1' : ''}`, style: `top:${top}px;height:${height}px;--c:${EVENT_RGB[i % EVENT_RGB.length]}` },
    h('b', {}, e.title),
    h('small', {}, `${hm(start)} – ${hm(end)}`),
    h('button', {
      class: 'icon-btn del', type: 'button', 'aria-label': `Apagar ${e.title} (pede confirmação)`,
      onclick: () => runAction('agenda', () => api.deleteEvent(e.id)),
    }, icon('<path d="M3 6h18M8 6V4h8v2M19 6l-1 14H6L5 6"/>')));
}

function dayColumn(events, date) {
  const starts = events.map((e) => new Date(e.start));
  const ends = events.map((e, i) => minutesOf(starts[i]) + e.duration_minutes);
  const first = Math.min(8, ...starts.map((d) => d.getHours()));
  const last = Math.min(24, Math.max(20, ...ends.map((m) => Math.ceil(m / 60))));
  const hours = [];
  for (let hr = first; hr < last; hr++) hours.push(h('div', { class: 'hr' }, h('span', {}, `${String(hr).padStart(2, '0')}:00`)));
  const nodes = [...hours, ...events.map((e, i) => eventBlock(e, first, i))];
  const nowMin = minutesOf(new Date());
  if (date === localDate() && nowMin >= first * 60 && nowMin < last * 60) {
    nodes.push(h('div', { class: 'nowline', style: `top:${((nowMin - first * 60) / 60) * HOUR_PX + 8}px`, 'aria-hidden': 'true' }));
  }
  if (!events.length) nodes.push(h('div', { class: 'day-empty' }, empty(`Nada marcado para ${date === localDate() ? 'hoje' : 'este dia'}.`, 'Crie um evento ao lado ou peça ao Byte.')));
  return { nodes, first };
}

const calView = { y: 0, m: 0 };
function paintCalendar() {
  const date = $('#agenda-date').value;
  const { y, m } = calView;
  $('#cal-title').textContent = new Date(y, m, 1).toLocaleDateString('pt-BR', { month: 'long', year: 'numeric' }).replace(' de ', ' ');
  const today = localDate();
  const cells = monthCells(y, m).map((c) => {
    const iso = localDate(c);
    return h('button', {
      type: 'button', class: [c.getMonth() !== m ? 'o' : '', iso === date ? 't' : '', iso === today ? 'today' : ''].filter(Boolean).join(' '),
      'aria-label': c.toLocaleDateString('pt-BR', { weekday: 'long', day: 'numeric', month: 'long' }), 'aria-pressed': String(iso === date),
      onclick: () => { $('#agenda-date').value = iso; loadAgenda(); },
    }, String(c.getDate()));
  });
  $('#agenda-cal').replaceChildren(...['D', 'S', 'T', 'Q', 'Q', 'S', 'S'].map((d) => h('span', { class: 'wd', 'aria-hidden': 'true' }, d)), ...cells);
}

async function loadAgenda(quiet = false) {
  const list = $('#agenda-list');
  const date = $('#agenda-date').value;
  const d = new Date(`${date}T12:00`);
  calView.y = d.getFullYear();
  calView.m = d.getMonth();
  paintCalendar();
  if (quiet && list.matches(':hover')) return;
  if (!quiet) list.replaceChildren(skeleton());
  try {
    const { events } = await api.events(date);
    if (date !== $('#agenda-date').value) return; // the owner moved on to another day
    if (date === localDate()) state.events = events;
    const sorted = [...events].sort((a, b) => a.start.localeCompare(b.start));
    const { nodes, first } = dayColumn(sorted, date);
    list.style.height = '';
    list.replaceChildren(...nodes);
    $('#agenda-sub').textContent = `Google Calendar · ${events.length || 'nenhum'} evento${events.length === 1 ? '' : 's'} ${date === localDate() ? 'hoje' : 'no dia'}`;
    if (date === localDate()) setCount('agenda', events.length ? String(events.length) : '');
    if (!quiet) {
      const focusMin = sorted.length ? minutesOf(new Date(sorted[0].start)) : date === localDate() ? minutesOf(new Date()) : first * 60;
      $('#agenda-scroll').scrollTop = Math.max(0, ((focusMin - first * 60) / 60) * HOUR_PX - HOUR_PX);
    }
  } catch (err) {
    if (err.status === 401) return handleError('agenda', err);
    list.replaceChildren(sectionError('Não consegui ler a agenda.', () => loadAgenda()));
  }
}

function shiftDay(delta) {
  const input = $('#agenda-date');
  const d = new Date(`${input.value}T12:00`);
  d.setDate(d.getDate() + delta);
  input.value = localDate(d);
  loadAgenda();
}

function shiftMonth(delta) {
  const d = new Date(calView.y, calView.m + delta, 1);
  calView.y = d.getFullYear();
  calView.m = d.getMonth();
  paintCalendar();
}

// ---------------------------------------------------------------- finance

function parseCents(raw) {
  let s = raw.replace(/[R$\s]/g, '');
  if (s.includes(',')) s = s.replace(/\./g, '').replace(',', '.');
  if (!/^\d+(\.\d{1,2})?$/.test(s)) return NaN;
  return Math.round(parseFloat(s) * 100);
}

const CAT_RGB = ['150,88,255', '0,221,249', '255,196,107', '94,224,160', '255,122,138'];

// Counts from the shown value to the new one, so a month switch reads as a change.
function countTo(el, cents) {
  const from = Number(el.dataset.cents ?? 0);
  el.dataset.cents = cents;
  if (reducedMotion.matches || from === cents) { el.textContent = brl(cents); return; }
  const t0 = performance.now();
  const step = (t) => {
    const p = Math.min(1, (t - t0) / 900);
    el.textContent = brl(Math.round(from + (cents - from) * (1 - (1 - p) ** 4)));
    if (p < 1 && el.dataset.cents === String(cents)) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}

function renderDaily(expenses, year, month) {
  const days = new Date(year, month, 0).getDate();
  const per = Array(days).fill(0);
  expenses.forEach((e) => { per[Number(e.date.slice(8, 10)) - 1] += e.amount_cents; });
  const max = Math.max(...per, 1);
  const spent = per.filter(Boolean);
  const avg = spent.length ? spent.reduce((a, b) => a + b, 0) / days : 0;
  $('#fin-avg').textContent = avg ? `média ${brl(Math.round(avg))}/dia` : '';
  $('#fin-chart').replaceChildren(
    ...per.map((v, k) => h('i', { style: `--k:${k};height:${v ? Math.max(3, (v / max) * 100) : 1}%`, 'data-v': `${k + 1}: ${brl(v)}`, title: `${k + 1}: ${brl(v)}` })),
    avg ? h('div', { class: 'avg', style: `bottom:${(avg / max) * 100}%` }, h('span', {}, 'média')) : null);
  $('#fin-axis').replaceChildren(...[1, 8, 15, 22, days].map((d) => h('span', {}, String(d))));
}

function renderCats(expenses) {
  const by = new Map();
  expenses.forEach((e) => by.set(e.category, (by.get(e.category) ?? 0) + e.amount_cents));
  let rows = [...by].sort((a, b) => b[1] - a[1]);
  if (rows.length > 5) rows = [...rows.slice(0, 4), ['Outros', rows.slice(4).reduce((t, r) => t + r[1], 0)]];
  const max = rows[0]?.[1] ?? 1;
  $('#fin-cats').replaceChildren(...(rows.length ? rows.map(([name, cents], i) => h('div', { class: 'cat', style: `--c:${CAT_RGB[i % CAT_RGB.length]}` },
    h('span', {}, name), h('div', { class: 'bar' }, h('i', { style: `--w:${(cents / max) * 100}%` })), h('b', {}, brl(cents))))
    : [h('p', { class: 'muted' }, 'Sem gastos no mês.')]));
}

async function loadFinance(quiet = false) {
  const list = $('#finance-list');
  const [year, month] = $('#finance-month').value.split('-').map(Number);
  if (quiet && inUse(list)) return;
  if (!quiet) list.replaceChildren(skeleton());
  const monthName = new Date(year, month - 1, 1).toLocaleDateString('pt-BR', { month: 'long', year: 'numeric' });
  $('#finance-sub').textContent = `${monthName.replace(/^./, (c) => c.toUpperCase())} · FinFlow`;
  try {
    const { expenses, total_cents: total } = await api.expenses(year, month);
    countTo($('#finance-total'), total);
    $('#kpi-out-sub').textContent = `${expenses.length} lançamento${expenses.length === 1 ? '' : 's'}`;
    $('#finance-count').textContent = expenses.length ? `${expenses.length} no mês` : '';
    if (year === new Date().getFullYear() && month === new Date().getMonth() + 1) state.financeTotal = total;
    $('#ex-cats').replaceChildren(...[...new Set(expenses.map((e) => e.category))].map((c) => h('option', { value: c })));
    renderDaily(expenses, year, month);
    renderCats(expenses);
    const sorted = [...expenses].sort((a, b) => b.date.localeCompare(a.date));
    list.replaceChildren(...(sorted.length ? sorted.map((e, i) => h('div', { class: 'row' },
      h('div', { class: 'ico', style: `--c:${CAT_RGB[i % CAT_RGB.length]}` }, h('span', { class: 'mono day' }, dueText(e.date))),
      h('div', { class: 'grow' }, h('b', {}, e.description), h('span', { class: 'muted' }, e.category)),
      h('b', { class: 'mono' }, brl(e.amount_cents))))
      : [empty(`Nenhum gasto em ${monthName}.`, 'Registre um em “+ Novo gasto”; ele vai para a planilha depois da confirmação.')]));
  } catch (err) {
    if (err.status === 401) return handleError('finance', err);
    $('#finance-total').textContent = '—';
    list.replaceChildren(sectionError('Não consegui ler a planilha.', () => loadFinance()));
  }
  loadMoney(year, month);
}

// A box hides on 404 (integration off) and shows its own error on any other failure.
async function loadBox(box, fetcher, render, errorText, retry) {
  try {
    render(await fetcher());
    box.hidden = false;
  } catch (err) {
    if (err.status === 401) return handleError('finance', err);
    if (err.status === 404) { box.hidden = true; return; }
    box.hidden = false;
    box.querySelector('.box-body').replaceChildren(sectionError(errorText, retry));
  }
}

const dueText = (iso) => `${iso.slice(8, 10)}/${iso.slice(5, 7)}`;

function renderSummary({ income_cents: inc, balance_cents: bal, pending_count: pend }) {
  state.money = { balance_cents: bal };
  countTo($('#kpi-in'), inc);
  countTo($('#kpi-bal'), bal);
  $('#kpi-bal').classList.toggle('neg', bal < 0);
  $('#kpi-bal-sub').textContent = pend ? `${pend} conta${pend > 1 ? 's' : ''} pendente${pend > 1 ? 's' : ''}` : 'sem contas pendentes';
}

function renderBills({ bills }) {
  state.bills = bills;
  renderAttention();
  renderPreviews();
  const sorted = [...bills].sort((a, b) => a.due.localeCompare(b.due));
  const soon = billsSoon(bills, localDate()).length;
  $('#bills-chip').hidden = !soon;
  $('#bills-chip').textContent = `${soon} esta semana`;
  $('#bills-list').replaceChildren(...(sorted.length ? sorted.map((b) => h('div', { class: 'row' },
    h('div', { class: 'ico', style: '--c:255,196,107' }, icon('<path d="M13 2 3 14h9l-1 8 10-12h-9z"/>')),
    h('div', { class: 'grow' }, h('b', {}, b.description), h('span', { class: 'muted' }, `vence ${dueText(b.due)}`)),
    h('b', { class: 'mono' }, brl(b.amount_cents)),
    h('button', {
      class: 'btn sm', type: 'button', 'aria-label': `Pagar ${b.description}`,
      onclick: () => runAction('finance', () => api.payBill(b.id)),
    }, 'Pagar')))
    : [empty('Nenhuma conta a pagar.', 'Tudo pago neste mês.')]));
}

const BRAND = [[/nubank|nu\b/i, '130,10,209'], [/inter\b/i, '255,122,0'], [/itau|itaú/i, '236,112,0'], [/c6/i, '60,60,60'], [/santander/i, '204,0,0']];

function renderCards({ cards }) {
  $('#cards-list').replaceChildren(...(cards.length ? cards.map((c) => {
    const pct = c.used_pct == null ? null : Math.min(100, Math.round(c.used_pct));
    const rgb = BRAND.find(([re]) => re.test(c.name))?.[1];
    return h('div', { class: `cc${rgb ? '' : ' plain'}`, style: rgb ? `--c:${rgb}` : '' },
      h('div', { class: 'cc-top' }, h('b', {}, c.name), h('span', { class: 'cc-chip', 'aria-hidden': 'true' })),
      h('div', { class: 'cc-mid' }, h('small', {}, 'fatura atual'), h('strong', { class: 'mono' }, brl(c.invoice_cents))),
      h('div', { class: 'cc-bot' },
        h('div', { class: 'cc-line' }, h('span', {}, c.due ? `vence ${dueText(c.due)}` : 'sem vencimento'), h('span', { class: 'mono' }, pct == null ? 'sem limite' : `${pct}% do limite`)),
        h('div', { class: 'lim', role: pct == null ? null : 'img', 'aria-label': pct == null ? null : `${pct}% do limite usado` }, h('i', { style: `--w:${pct ?? 0}%` }))));
  }) : [empty('Nenhum cartão.', 'Cadastre os cartões no FinFlow.')]));
}

function loadMoney(year, month) {
  const retry = () => loadMoney(year, month);
  loadBox($('#fin-summary'), () => api.financeSummary(year, month), renderSummary, 'Não consegui ler o resumo.', retry);
  loadBox($('#fin-bills'), () => api.bills(year, month), renderBills, 'Não consegui ler as contas.', retry);
  loadBox($('#fin-cards'), () => api.cards(year, month), renderCards, 'Não consegui ler os cartões.', retry);
}

// ---------------------------------------------------------------- health

const refText = (e) => {
  if (e.ref_min != null && e.ref_max != null) return `${e.ref_min} – ${e.ref_max}`;
  if (e.ref_max != null) return `até ${e.ref_max}`;
  return e.ref_min != null ? `a partir de ${e.ref_min}` : 'sem referência';
};

const FLAG_LOOK = { alto: ['bad', '255,61,110'], baixo: ['warn', '255,181,71'] };
// Where the reference band and the value sit on one bar, padded so both fit with room around.
function refScale(e) {
  const lo = e.ref_min ?? 0;
  const hi = e.ref_max ?? Math.max(lo * 2, e.value * 1.2);
  const pad = (hi - lo || hi || 1) * 0.5;
  const min = Math.max(0, Math.min(lo - (e.ref_min == null ? 0 : pad), e.value - pad * 0.3));
  const max = Math.max(e.ref_max == null ? hi : hi + pad, e.value + pad * 0.3);
  const at = (v) => ((v - min) / (max - min)) * 100;
  return { lo: e.ref_min == null ? 0 : at(lo), hi: e.ref_max == null ? 100 : at(hi), m: Math.min(97, Math.max(3, at(e.value))) };
}

function renderHealth({ items }) {
  const out = items.filter((e) => FLAG_LOOK[e.flag]).length;
  $('#health-chip').hidden = !out;
  $('#health-chip').textContent = `${out} fora da referência`;
  setCount('health', out ? String(out) : '');
  $('#health-list').replaceChildren(...(items.length ? items.map((e, i) => {
    const [chip, rgb] = FLAG_LOOK[e.flag] ?? ['ok', '0,229,160'];
    const r = refScale(e);
    return h('article', { class: 'card ex s6 rise', style: `--i:${i};--c:${rgb}` },
      h('div', { class: 'top-r' },
        h('div', {}, h('b', { class: 'ex-name' }, e.name), h('div', { class: 'muted' }, `coletado ${e.day.slice(8, 10)}/${e.day.slice(5, 7)}/${e.day.slice(0, 4)}`)),
        h('span', { class: `chip ${chip}` }, e.flag || 'normal')),
      h('div', { class: 'val' }, e.value.toLocaleString('pt-BR'), h('small', {}, e.unit)),
      h('div', { class: 'refbar', style: `--lo:${r.lo}%;--hi:${r.hi}%;--m:${r.m}%`, role: 'img', 'aria-label': `${e.value.toLocaleString('pt-BR')} ${e.unit}, referência ${refText(e)} ${e.unit}` }, h('span', { class: 'mk' })),
      h('div', { class: 'refl' }, `referência ${refText(e)} ${e.unit}`));
  }) : [h('div', { class: 's12' }, empty('Nenhum exame fora da referência.', 'Tudo dentro do esperado nos últimos exames.'))]));
}

const loadHealth = () => loadBox($('#sec-health'), () => api.examAlerts(), renderHealth, 'Não consegui ler os exames.', loadHealth);

// ---------------------------------------------------------------- reminders and alarms

// Ids already announced as due, so the terminal says "tocando" once per reminder.
const announced = new Set();
const whenText = (d) => d.toLocaleString('pt-BR', { weekday: 'short', day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });
const dueWord = (r) => (r.kind === 'alarme' ? 'tocando' : 'agora');

const TRASH = '<path d="M3 6h18M8 6V4h8v2M19 6l-1 14H6L5 6"/>';
const REM_LOOK = {
  lembrete: { rgb: '0,221,249', path: '<path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9M10.3 21a1.9 1.9 0 0 0 3.4 0"/>' },
  alarme: { rgb: '150,88,255', path: '<circle cx="12" cy="13" r="8"/><path d="M12 9v4l2 2M5 3 2 6M22 6l-3-3"/>' },
};

function alRow({ id, rgb, path, title, sub, chip, chipClass = '', actions }) {
  return h('div', { class: 'al', 'data-id': id ?? '' },
    h('div', { class: 'ico', style: `--c:${rgb}` }, icon(path)),
    h('div', { style: 'min-width:0' }, h('b', {}, title), h('span', { class: 'muted' }, ...sub)),
    h('span', { class: `chip ${chipClass}` }, chip),
    h('div', { class: 'al-acts' }, ...actions));
}

const trashBtn = (label, onclick) => h('button', { class: 'icon-btn', type: 'button', 'aria-label': label, onclick }, icon(TRASH));

function reminderRow(r) {
  const at = new Date(r.at);
  const look = REM_LOOK[r.kind] ?? REM_LOOK.lembrete;
  return alRow({
    id: r.id, rgb: look.rgb, path: look.path, title: r.text,
    sub: [`${whenText(at)} · `, h('span', { class: 'left', 'data-at': at.getTime() }, countdown(at - Date.now()))],
    chip: r.kind, chipClass: r.kind === 'alarme' ? 'vi' : '',
    actions: [trashBtn(`Cancelar ${r.kind} ${r.text}`, () => runAction('alerts', () => api.cancelReminder(r.id)))],
  });
}

// Bills due within two days, beside reminders already ringing.
function renderAttention() {
  const today = localDate();
  const bills = state.bills ? billsSoon(state.bills, today, 2) : [];
  const rows = bills.map((b) => alRow({
    rgb: '255,196,107', path: '<path d="M13 2 3 14h9l-1 8 10-12h-9z"/>', title: b.description,
    sub: [`${brl(b.amount_cents)} · vence ${dueText(b.due)}`], chip: 'conta', chipClass: 'warn',
    actions: [h('button', { class: 'btn sm', type: 'button', onclick: () => showScreen('finance') }, 'Ver')],
  }));
  $('#attention-list').replaceChildren(...rows);
  $('#attention-sect').hidden = !rows.length;
}

async function loadReminders(quiet = false) {
  const list = $('#alerts-list');
  if (!quiet) list.replaceChildren(skeleton());
  try {
    const { reminders } = await api.reminders();
    if (!token.get()) return;
    const ids = new Set(reminders.map((r) => r.id));
    for (const old of state.reminders || []) {
      // Gone after its time = the device played it and acked; gone before = cancelled elsewhere.
      if (!ids.has(old.id) && new Date(old.at) <= Date.now()) term.log(old.kind, `${old.text}: concluído`, 'alert');
    }
    const sorted = reminders.sort((a, b) => new Date(a.at) - new Date(b.at));
    // An unchanged list is left alone: re-rendering would restart a bell mid-swing.
    const same = JSON.stringify(sorted) === JSON.stringify(state.reminders);
    state.reminders = sorted;
    renderAttention();
    setCount('alerts', reminders.length ? String(reminders.length) : '');
    if (quiet && (same || inUse(list))) {
      loadActions();
      return tickAlerts();
    }
    list.replaceChildren(...(reminders.length ? state.reminders.map(reminderRow)
      : [empty('Nenhum lembrete ou alarme.', 'Crie um ao lado ou peça ao Byte: “me lembra às 18h de ligar pro João”.')]));
  } catch (err) {
    if (err.status === 401) return handleError('alerts', err);
    if (!quiet || !state.reminders) list.replaceChildren(sectionError('Não consegui ler os lembretes.', () => loadReminders()));
  }
  tickAlerts();
  loadActions();
}

const REPEAT_TEXT = { daily: 'todo dia', weekdays: 'dias úteis', weekends: 'fins de semana' };

// Scheduled device actions ("desliga a luz em 30 minutos"), listed under the reminders.
async function loadActions() {
  const list = $('#actions-list');
  try {
    const { actions } = await api.actions();
    if (!token.get() || inUse(list)) return;
    $('#actions-sect').hidden = !actions.length;
    list.replaceChildren(...actions.sort((a, b) => new Date(a.at) - new Date(b.at)).map((a) => alRow({
      id: a.id, rgb: '94,224,160', path: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/>',
      title: a.label, sub: [`${whenText(new Date(a.at))}${REPEAT_TEXT[a.repeat] ? ` · ${REPEAT_TEXT[a.repeat]}` : ''}`],
      chip: 'ação', chipClass: 'ok',
      actions: [trashBtn(`Cancelar ação ${a.label}`, () => runAction('alerts', () => api.cancelAction(a.id)))],
    })));
  } catch {
    // the reminders above already report an unreachable server; this list just stays as it was
  }
}

const LIST_LOOK = [
  [/compra|mercado|feira/i, '94,224,160', '<circle cx="9" cy="21" r="1"/><circle cx="20" cy="21" r="1"/><path d="M1 1h4l2.7 13.4a2 2 0 0 0 2 1.6h9.7a2 2 0 0 0 2-1.6L23 6H6"/>'],
  [/./, '0,221,249', '<path d="M9 11l3 3L22 4M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11"/>'],
];

// Google Tasks keeps only open items: checking one completes it and it leaves the list.
function listCard(l, i) {
  const [, rgb, path] = LIST_LOOK.find(([re]) => re.test(l.title));
  const input = h('input', { class: 'in', name: 'item', maxlength: 200, placeholder: 'Adicionar item…', 'aria-label': `Adicionar a ${l.title}` });
  return h('article', { class: 'card s6 rise list-card', style: `--i:${i};--c:${rgb}`, 'data-list': l.title },
    h('div', { class: 'card-h' }, h('span', { class: 'eyebrow' }, icon(path), l.title), h('span', { class: 'muted mono' }, `${l.items.length} ite${l.items.length === 1 ? 'm' : 'ns'}`)),
    h('div', { class: 'card-b' },
      h('form', {
        class: 'addrow',
        onsubmit: (ev) => {
          ev.preventDefault();
          const text = input.value.trim();
          if (!text) return;
          input.value = '';
          runAction('lists', () => api.addToList(l.title, text));
        },
      }, input, h('button', { class: 'btn pri', type: 'submit' }, 'Adicionar')),
      ...(l.items.length ? l.items.map((it) => h('div', { class: 'li' },
        h('button', {
          class: 'ck', type: 'button', 'aria-label': `Riscar ${it.title}`,
          onclick: (e) => { e.currentTarget.parentElement.classList.add('done'); runAction('lists', () => api.checkItem(l.title, it.id)); },
        }, icon('<path d="M20 6 9 17l-5-5"/>')),
        h('span', {}, it.title)))
        : [h('p', { class: 'muted list-empty' }, 'Vazia. Adicione acima ou peça ao Byte.')])));
}

async function loadLists(quiet = false) {
  const box = $('#lists-box');
  if (!quiet) box.replaceChildren(skeleton());
  try {
    const { lists } = await api.lists();
    if (!token.get()) return;
    if (quiet && inUse(box)) return;
    setCount('lists', String(lists.reduce((n, l) => n + l.items.length, 0) || ''));
    box.replaceChildren(...(lists.length ? lists.map(listCard) : [empty('Nenhuma lista.', 'Crie listas no Google Tasks.')]));
  } catch (err) {
    if (err.status === 401) return handleError('lists', err);
    if (!quiet) box.replaceChildren(sectionError('Não consegui ler as listas.', () => loadLists()));
  }
}

const BRAIN = '<path d="M12 5a3 3 0 1 0-6 .1 4 4 0 0 0-2.5 5.8A4 4 0 1 0 12 18zM12 5a3 3 0 1 1 6 .1 4 4 0 0 1 2.5 5.8A4 4 0 1 1 12 18z"/>';
const mem = { all: [] };

function memGroup(d) {
  const days = Math.round((new Date(localDate(new Date())) - new Date(localDate(d))) / 864e5);
  return days <= 0 ? ['Hoje', hm(d)] : days === 1 ? ['Ontem', `ontem ${hm(d)}`]
    : ['Antes', d.toLocaleDateString('pt-BR', { day: '2-digit', month: '2-digit' })];
}

function renderMemories() {
  const list = $('#memory-list'), q = $('#mem-search').value.trim().toLowerCase();
  const shown = mem.all.filter((m) => m.text.toLowerCase().includes(q));
  const rows = [];
  let last = '';
  shown.forEach((m, i) => {
    const [group, when] = memGroup(new Date(m.created_at));
    if (group !== last) rows.push(h('div', { class: 'grp' }, (last = group)));
    rows.push(h('div', { class: 'fact rise', style: `--i:${i}`, 'data-id': m.id },
      h('span', { class: 'ico' }, icon(BRAIN)),
      h('div', { class: 'grow' }, h('b', {}, m.text), h('small', {}, when)),
      trashBtn(`Esquecer ${m.text}`, () => runAction('memory', () => api.forgetMemory(m.id)))));
  });
  list.replaceChildren(...(rows.length ? rows
    : [q ? empty('Nada encontrado.', 'Tente outra palavra.') : empty('Nada guardado ainda.', 'Diga ao Byte: “prefiro o ar em 23”, e ele lembra.')]));
  const week = mem.all.filter((m) => Date.now() - new Date(m.created_at) < 7 * 864e5).length;
  $('#mem-total').textContent = mem.all.length;
  $('#mem-week').textContent = week;
  setCount('memory', mem.all.length || '');
}

async function loadMemories(quiet = false) {
  const list = $('#memory-list');
  if (!quiet) list.replaceChildren(skeleton());
  try {
    const { memories } = await api.memories();
    if (!token.get()) return;
    if (quiet && inUse(list)) return;
    mem.all = [...memories].sort((a, b) => new Date(b.created_at) - new Date(a.created_at));
    renderMemories();
  } catch (err) {
    if (err.status === 401) return handleError('memory', err);
    if (!quiet) list.replaceChildren(sectionError('Não consegui ler a memória.', () => loadMemories()));
  }
}

async function openDocument(doc, opener) {
  try {
    const html = await (await api.documentFile(doc.id, 'html')).text();
    if (!token.get()) return;
    const frame = h('iframe', { title: doc.title, sandbox: VIEWER_SANDBOX });
    frame.srcdoc = wrapForViewer(html);
    const dialog = $('#doc-viewer');
    $('#doc-viewer-title').textContent = doc.title;
    $('#doc-viewer-frame').replaceChildren(frame);
    dialog.addEventListener('close', () => {
      $('#doc-viewer-frame').replaceChildren();
      opener?.focus();
    }, { once: true });
    dialog.showModal();
  } catch (err) {
    if (err.status === 401) return handleError('docs', err);
    note('docs', 'Não consegui abrir o documento.', true);
  }
}

async function downloadDocument(doc) {
  try {
    const url = URL.createObjectURL(await api.documentFile(doc.id, 'pdf'));
    const a = h('a', { href: url, download: `${doc.title}.pdf` });
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10_000);
  } catch (err) {
    if (err.status === 401) return handleError('docs', err);
    note('docs', 'Não consegui baixar o PDF.', true);
  }
}

const DOC_LOOK = { ready: ['ok', '0,221,249'], working: ['work pulse', '150,88,255'], queued: ['work', '150,88,255'], failed: ['bad', '255,122,138'] };
const DOC_PATH = '<path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z"/><path d="M14 3v6h6"/>';

function docCard(d, i) {
  const [chip, rgb] = DOC_LOOK[d.status] ?? ['', '0,221,249'];
  const ready = d.status === 'ready';
  const busy = d.status === 'working' || d.status === 'queued';
  const open = h('button', { class: 'btn sm pri', type: 'button', 'aria-label': `Abrir ${d.title}` }, 'Abrir');
  open.onclick = () => openDocument(d, open);
  return h('article', { class: 'card s4 rise', style: `--i:${i};--c:${rgb}`, 'data-id': d.id },
    h('div', { class: 'doc' },
      h('div', { class: 'doc-top' }, h('div', { class: 'di' }, icon(DOC_PATH)), h('span', { class: `chip ${chip}` }, h('span', { class: 'd' }), DOC_STATUS[d.status] || d.status)),
      h('div', {}, h('h4', {}, d.title), h('span', { class: 'muted' }, [createdText(d.created), d.status === 'failed' && d.reason].filter(Boolean).join(' · '))),
      h('div', { class: 'foot' },
        ready ? open : null,
        ready && d.has_pdf ? h('button', { class: 'btn sm', type: 'button', 'aria-label': `Baixar PDF de ${d.title}`, onclick: () => downloadDocument(d) }, 'PDF') : null,
        busy ? h('div', { class: 'shimmer', 'aria-hidden': 'true' }) : null,
        busy ? null : h('button', {
          class: 'icon-btn', type: 'button', 'aria-label': `Apagar ${d.title}`,
          onclick: () => { if (confirm('Apagar o documento?')) runAction('docs', () => api.deleteDocument(d.id), () => loadDocuments(true)); },
        }, icon(TRASH)))));
}

const docs = { all: null };
function renderDocs() {
  const list = $('#docs-list');
  const filter = $('#docs-filter').value;
  const shown = (docs.all ?? []).filter((d) => filter === 'all' || (filter === 'ready' ? d.status === 'ready' : d.status === 'working' || d.status === 'queued'));
  const keep = $('#doc-ask')?.value || '';
  const topic = h('input', { class: 'in', id: 'doc-ask', maxlength: 300, required: true, placeholder: 'Ex.: um resumo sobre energia solar para eu ler amanhã', 'aria-label': 'Sobre o que é o documento' });
  topic.value = keep;
  const ask = h('form', {
    class: 'card s12 newdoc rise', style: `--i:${shown.length}`, autocomplete: 'off',
    onsubmit: async (e) => {
      e.preventDefault();
      const text = topic.value.trim();
      if (!text) return;
      if (await sendChat(`Escreve um documento: ${text}`) != null) topic.value = '';
    },
  },
    h('div', { class: 'ico' }, icon('<path d="M12 5v14M5 12h14"/>')),
    h('div', { class: 'grow' }, h('b', {}, 'Novo documento'), h('small', { class: 'muted' }, 'O Claude Code escreve em HTML e PDF; aparece aqui quando ficar pronto.')),
    topic,
    h('button', { class: 'btn pri', type: 'submit' }, 'Pedir ao Byte'));
  if (inUse($('#docs-list'))) return; // typing in the form: keep it
  list.replaceChildren(...shown.map(docCard), ask);
}

async function loadDocuments(quiet = false) {
  const list = $('#docs-list');
  if (!quiet) list.replaceChildren(skeleton());
  try {
    const { documents } = await api.documents();
    if (!token.get()) return;
    if (quiet && inUse(list)) return;
    docs.all = documents;
    setCount('docs', String(documents.filter((d) => d.status === 'working' || d.status === 'queued').length || ''));
    renderDocs();
  } catch (err) {
    if (err.status === 401) return handleError('docs', err);
    if (!quiet) list.replaceChildren(err.status === 503
      ? empty('Documentos não configurados no servidor.')
      : sectionError('Não consegui ler os documentos.', () => loadDocuments()));
  }
}

// Runs every second: countdowns, urgency, the bar's "next" chip and the Funções badge.
function tickAlerts() {
  const now = Date.now();
  let due = 0;
  for (const el of document.querySelectorAll('#alerts-list [data-at]')) {
    const ms = Number(el.dataset.at) - now;
    const level = urgency(ms);
    const row = el.closest('[data-id]');
    const r = state.reminders?.find((x) => x.id === row.dataset.id);
    el.textContent = level === 'due' ? dueWord(r || {}) : countdown(ms);
    row.classList.toggle('soon', level === 'soon');
    row.classList.toggle('due', level === 'due');
    if (level === 'due') {
      due++;
      if (r && !announced.has(r.id)) {
        announced.add(r.id);
        term.log(r.kind, `${r.text}: ${dueWord(r)}`, 'alert');
      }
    }
  }
  const next = state.reminders?.[0];
  const chip = $('#next-alert');
  chip.hidden = !next;
  if (next) {
    const ms = new Date(next.at) - now;
    const level = urgency(ms);
    chip.className = `st next-alert ${level}`;
    // Built once per kind and then only retexted, so its bell keeps swinging across ticks.
    if (chip.dataset.kind !== next.kind) {
      chip.dataset.kind = next.kind;
      chip.replaceChildren(icon(next.kind === 'alarme' ? ALARM : BELL), h('b', { class: 'na-text' }), h('span', { class: 'na-left mono' }));
    }
    $('.na-text', chip).textContent = next.text;
    $('.na-left', chip).textContent = level === 'due' ? dueWord(next) : countdown(ms);
    chip.setAttribute('aria-label', `Próximo ${next.kind}: ${next.text}, ${level === 'due' ? dueWord(next) : `em ${countdown(ms)}`}`);
  }
  const badge = $('#fn-badge');
  badge.hidden = !due;
  badge.textContent = due || '';
}

// A datetime-local value (local wall time) for `d`, minutes precision.
const localInput = (d) => `${localDate(d)}T${d.toTimeString().slice(0, 5)}`;

function submitAlert(e) {
  e.preventDefault();
  const form = e.currentTarget;
  const text = $('#al-text');
  const at = $('#al-at');
  const when = at.value ? new Date(at.value) : null;
  const bad = [!text.value.trim() && text, !(when > Date.now()) && at].filter(Boolean);
  if (formError(form, bad, bad.length ? 'Escreva o lembrete e escolha um horário no futuro.' : '')) return;
  runAction('alerts', () => api.createReminder({
    text: text.value.trim(), at: `${at.value}:00${tzOffset()}`, kind: $('#al-kind').value,
  }), () => { text.value = ''; at.value = localInput(new Date(Date.now() + 10 * 60_000)); });
}

// ---------------------------------------------------------------- refresh

const RENDER = { lights: renderLights, climate: renderClimate, music: renderMusic };
const BOX = { lights: '#lights-list', climate: '#climate-list', music: '#music-now' };

async function refreshAll(section, quiet = false) {
  if (section === 'alerts') return loadReminders(quiet);
  if (section === 'lists') return loadLists(quiet);
  if (section === 'memory') return loadMemories(quiet);
  if (section === 'docs') return loadDocuments(quiet);
  if (section === 'today') return loadToday(quiet);
  if (section === 'agenda') return loadAgenda(quiet);
  if (section === 'finance') return loadFinance(quiet);
  if (section === 'weather') return loadWeather(quiet);
  if (section === 'cameras') return loadCameras(quiet);
  if (section === 'speaker') return loadSpeaker();
  try {
    const s = await api.state();
    applyState(s, quiet);
    if (!section || section === 'lights') loadScenes(); // the owner may edit scenes.json
  } catch (err) {
    if (err.status === 401) return handleError(section || 'lights', err);
    if (!quiet) note(section || 'lights', 'Não consegui ler o estado da casa.', true);
  }
}

function applyState(s, quiet) {
  const map = { lights: s.lights, climate: s.climates, music: s.music };
  for (const [key, value] of Object.entries(map)) {
    const nudging = key === 'climate' && Object.keys(tempDebounce).length > 0;
    const slot = key === 'climate' ? 'climates' : key;
    // A poll that changed nothing leaves the section alone, so its objects keep their motion.
    const same = JSON.stringify(value) === JSON.stringify(state[slot]);
    if (quiet && (same || inUse($(BOX[key])) || nudging)) continue;
    state[slot] = value;
    RENDER[key]();
  }
  for (const failed of s.errors || []) note(failed === 'climates' ? 'climate' : failed, `${failed}: leitura falhou.`, true);
}

// ---------------------------------------------------------------- weather

const deg = (n) => `${Math.round(n)}°`;
let homeCity = '';

async function loadWeather(quiet = false) {
  try {
    const w = await api.weather();
    // An unchanged reading leaves the section alone, so its objects keep their motion.
    if (quiet && JSON.stringify(w) === JSON.stringify(state.weather)) return;
    state.weather = w;
    renderWeather(quiet);
  } catch (err) {
    if (err.status === 401) return handleError('weather', err);
    if (!quiet) note('weather', 'Não consegui ler o tempo.', true);
    if (!state.weather) $('#wx-body').replaceChildren(sectionError(withReason('Previsão indisponível agora.', state.diag.weather), () => loadWeather()));
  }
}

// Diagnóstico: one list, error / active / partial / off. Feeds the header chip, the
// Configurações section and the reason shown by a section that is unavailable.
const DIAG_RGB = { error: '255,122,138', ok: '94,224,160', degraded: '255,196,107', off: '147,173,187' };
const DIAG_CHIP = { error: 'bad', ok: 'ok', degraded: 'warn', off: '' };
const DIAG_ICON = {
  model: 'M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20zM8 12h8',
  lights: 'M9 18h6M10 21h4M12 3a6 6 0 0 0-4 10.5c.6.6 1 1.4 1 2.5h6c0-1.1.4-1.9 1-2.5A6 6 0 0 0 12 3z',
  climate: 'M14 14.8V4a2 2 0 0 0-4 0v10.8a4 4 0 1 0 4 0z',
  music: 'M11 18V5l10-2v13M8 21a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM18 19a3 3 0 1 0 0-6 3 3 0 0 0 0 6z',
  weather: 'M17.5 19H9a7 7 0 1 1 6.7-9h1.8a4.5 4.5 0 1 1 0 9z',
  calendar: 'M3 4h18v17H3zM3 9h18M8 2v4M16 2v4',
  notion: 'M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9zM14 3v6h6',
  health: 'M20.8 4.6a5.5 5.5 0 0 0-7.8 0L12 5.7l-1-1.1a5.5 5.5 0 0 0-7.8 7.8L12 21.2l8.8-8.8a5.5 5.5 0 0 0 0-7.8z',
  finance: 'M3 3v18h18M8 17v-4M13 17V8M18 17v-7',
  push: 'M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9',
  cameras: 'M23 7l-7 5 7 5zM1 5h15v14H1z',
  muse: 'M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9z',
};
const diagRow = (item, i) => h('div', { class: 'dg rise', style: `--i:${i};--c:${DIAG_RGB[item.status]}` },
  h('span', { class: 'ico' }, icon(`<path d="${DIAG_ICON[item.key] || 'M2 12h3l3-7 4 14 3-7h7'}"/>`)),
  h('div', { class: 'grow' },
    h('b', {}, item.label),
    h('small', {}, [item.area, item.reason].filter(Boolean).join(' · ')),
    item.hint && item.status !== 'ok' ? h('code', {}, item.hint) : null),
  h('span', { class: `chip ${DIAG_CHIP[item.status]}` }, h('span', { class: 'd' }), STATUS_WORD[item.status]));

function renderDiagnostics(report) {
  const items = sortItems(report.items);
  $('#diag-list').replaceChildren(...items.map(diagRow));
  $('#diag-counts').replaceChildren(...Object.keys(STATUS_WORD).map((st) => {
    const n = items.filter((i) => i.status === st).length;
    return n ? h('span', { style: `--c:${DIAG_RGB[st]}` }, h('i'), `${n} ${STATUS_WORD[st]}`) : null;
  }).filter(Boolean));
  const at = new Date(report.checked_at).toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' });
  $('#diag-when').textContent = ` · verificado às ${at}`;
}

// The server's own speaker: the voice client on the server sets the sound card and reports it.
async function loadSpeaker() {
  const input = $('#speaker-volume');
  let meta = 'Alto-falante do notebook do servidor.';
  try {
    const s = await api.speaker();
    input.disabled = !s.linked;
    if (s.volume != null) input.value = s.volume;
    if (!s.linked) meta = 'O cliente de voz do servidor está desligado.';
  } catch {
    input.disabled = true;
    meta = 'Não consegui ler o volume do servidor.';
  }
  $('#speaker-meta').textContent = meta;
  rangeFill(input, $('#speaker-out'));
}

async function loadDiagnostics(refresh = false) {
  const chip = $('#srv-chip');
  const button = $('#diag-refresh');
  button.disabled = true;
  try {
    const report = await api.diagnostics(refresh);
    state.diag = reasons(report.items);
    renderDiagnostics(report);
    const view = chipView(report.items);
    // Quiet when all is well; a compact count when something fails (the tooltip names them).
    chip.hidden = view.ok;
    chip.classList.toggle('bad', !view.ok);
    chip.replaceChildren(icon(WARN), h('b', {}, String(view.text.match(/\d+/)?.[0] ?? '!')));
    chip.setAttribute('aria-label', `Diagnóstico: ${view.text}`);
    chip.title = view.title;
  } catch {
    chip.hidden = true;
    if (!$('#diag-list').children.length) {
      $('#diag-list').replaceChildren((sectionError('Não consegui ler o diagnóstico.', () => loadDiagnostics(true))));
    }
  } finally {
    button.disabled = false;
  }
}

function renderChip(now) {
  const chip = $('#wx-chip');
  chip.hidden = !now;
  if (!now) return;
  const word = now.raining ? 'chovendo' : CONDITION_WORD[now.condition];
  chip.classList.toggle('raining', now.raining);
  chip.setAttribute('aria-label', `Tempo em ${homeCity || 'casa'}: ${deg(now.temperature)}, ${word}`);
  chip.replaceChildren(h('b', {}, deg(now.temperature)));
  if (now.raining) chip.append(h('span', { class: 'wet' }, 'chuva'));
}

const DROP = '<path d="M12 3s6 6.5 6 11a6 6 0 0 1-12 0c0-4.5 6-11 6-11z"/>';

function weatherHero(f) {
  const c = f.current;
  const today = f.days[0];
  const word = c.raining ? 'chovendo agora' : `${CONDITION_WORD[c.condition]} · ${c.is_day ? 'dia' : 'noite'}`;
  return h('div', { class: 'wx-hero' },
    h('div', { class: 'wx-ic' }, art.weather(c.condition, c.is_day)),
    h('div', {}, h('div', { class: 'wx-t' }, deg(c.temperature)), h('div', { class: `sub wx-word${c.raining ? ' wet' : ''}` }, word.replace(/^./, (x) => x.toUpperCase()))),
    today ? h('div', { class: 'wx-side' }, h('div', { class: 'hl' }, h('span', {}, `↑ ${deg(today.high)}`), h('span', {}, `↓ ${deg(today.low)}`)), h('div', { class: 'muted' }, `sensação ${deg(c.feels_like)}`)) : null);
}

// Twelve points two hours apart: the next day at a glance, temperature as an area, rain as bars.
function weatherHours(hours) {
  const pts = hours.filter((_, i) => i % 2 === 0).slice(0, 12);
  const g = chart(pts, 100, 80);
  const xs = g.line.split(' ').map((p) => p.split(',')[0]);
  const s = document.createElementNS(NS, 'svg');
  s.setAttribute('viewBox', '0 0 100 80');
  s.setAttribute('preserveAspectRatio', 'none');
  s.setAttribute('aria-hidden', 'true');
  s.innerHTML = '<defs><linearGradient id="tg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#ffb36b" stop-opacity=".35"/><stop offset="1" stop-color="#ffb36b" stop-opacity="0"/></linearGradient></defs>'
    + g.bars.map((b) => `<rect class="wx-bar" x="${b.x}" y="${b.y}" width="${b.w}" height="${b.h}" rx="1"/>`).join('')
    + `<polygon fill="url(#tg)" points="${g.line} ${xs.at(-1)},80 ${xs[0]},80"/>`
    + `<polyline fill="none" stroke="#ffb36b" stroke-width="2" vector-effect="non-scaling-stroke" points="${g.line}"/>`;
  const summary = `Próximas 24 horas: máxima de ${g.peak.label} às ${g.peak.hour}, chuva até ${Math.max(...hours.map((x) => x.rain_chance))}%.`;
  return h('div', { class: 'hours', role: 'img', 'aria-label': summary },
    h('div', { class: 'tv' }, ...pts.map((x) => h('span', {}, deg(x.temperature)))),
    s,
    h('div', { class: 'hl2' }, ...pts.map((x, i) => h('span', {}, i === 0 ? 'agora' : hourLabel(x.time)))));
}

function weatherTiles(f) {
  const c = f.current;
  const today = f.days[0];
  const tile = (label, value, sub) => h('div', { class: 'tile card' }, h('small', {}, label), h('b', {}, value), h('small', {}, sub));
  return h('div', { class: 's4 tiles rise', style: '--i:1' },
    tile('Umidade', `${c.humidity}%`, c.humidity >= 80 ? 'abafado' : c.humidity <= 30 ? 'ar seco' : 'confortável'),
    tile('Vento', `${Math.round(c.wind_kmh)} km/h`, c.wind_kmh >= 30 ? 'forte' : c.wind_kmh >= 12 ? 'moderado' : 'fraco'),
    tile('Chuva hoje', today ? `${today.rain_chance}%` : '–', c.raining ? 'chovendo agora' : 'chance'),
    tile('Sensação', deg(c.feels_like), `real ${deg(c.temperature)}`));
}

function weatherDays(days) {
  return h('article', { class: 'card s12 rise', style: '--i:2' },
    h('div', { class: 'card-h' }, h('span', { class: 'eyebrow' }, `Próximos ${days.length} dias`)),
    h('div', { class: 'card-b' }, h('div', { class: 'fc7' }, ...days.map((d, i) => {
      const label = dayLabel(d.day, days[0].day);
      const span = rangeBar(d, days);
      return h('div', { class: `fd${i === 0 ? ' t' : ''}`, 'aria-label': `${label}: mínima ${deg(d.low)}, máxima ${deg(d.high)}, chuva ${d.rain_chance}%, ${CONDITION_WORD[d.condition]}` },
        h('span', { class: 'd' }, label),
        art.weather(d.condition, true),
        h('span', { class: 'mx' }, deg(d.high)),
        h('div', { class: 'rbar', 'aria-hidden': 'true' }, h('i', { style: `--t:${span.right}%;--b:${span.left}%` })),
        h('span', { class: 'mn' }, deg(d.low)),
        h('span', { class: `rain${d.rain_chance < 20 ? ' dry' : ''}` }, icon(DROP), ` ${d.rain_chance}%`));
    }))));
}

function renderWeather() {
  const w = state.weather;
  const f = w.forecast;
  if (w.home) homeCity = w.home.name;
  renderChip(w.home_now);
  $('#wx-place').textContent = f ? `Open-Meteo · ${f.place.label}` : 'Open-Meteo';
  const back = $('#wx-home');
  back.hidden = w.is_home;
  back.textContent = `Voltar para ${homeCity || 'casa'}`;
  setCount('weather', w.home_now ? deg(w.home_now.temperature) : '');
  const box = $('#wx-body');
  if (!f) return box.replaceChildren(sectionError(withReason('Previsão indisponível agora.', state.diag.weather), () => loadWeather()));
  box.replaceChildren(
    h('article', { class: 'card beam s8 rise', style: '--i:0' }, weatherHero(f), weatherHours(f.hours)),
    weatherTiles(f),
    weatherDays(f.days));
}

async function weatherHome() {
  const back = $('#wx-home');
  back.disabled = true;
  try {
    state.weather = await api.weatherHome();
    renderWeather();
  } catch (err) {
    handleError('weather', err);
  } finally {
    back.disabled = false;
  }
}

// ---------------------------------------------------------------- cameras
// A snapshot exists only after the owner asks Byte (camera_snapshot); the server then pushes
// {"type":"camera"} and the panel rereads the list and every latest frame.

const camUrls = new Map(); // camera name -> object URL of the frame on screen

const cam = { pick: null };

function dropCameras() {
  camUrls.forEach((url) => URL.revokeObjectURL(url));
  camUrls.clear();
  $('#cameras-list').replaceChildren();
  $('#cam-shots').replaceChildren();
}

// The stage shows the live video, else the latest frame of the picked camera.
function paintStage() {
  const stage = $('#cam-live');
  const on = Boolean(live.name);
  stage.classList.toggle('on', on);
  const url = !on && cam.pick ? camUrls.get(cam.pick) : null;
  const still = $('#cam-still');
  still.hidden = !url;
  if (url) { still.src = url; still.alt = `Última foto da câmera ${cam.pick}`; }
  $('#cam-idle').hidden = on || Boolean(url);
  if (!on) $('#cam-live-name').textContent = url ? cam.pick : '';
  stage.classList.toggle('still', Boolean(url));
  $('#cam-shot').disabled = !state.cameras?.length;
  renderCamList();
}

function renderCamList() {
  const box = $('#cameras-list');
  const names = state.cameras ?? [];
  if (!names.length) return;
  box.replaceChildren(...names.map((name) => {
    const url = camUrls.get(name);
    const isLive = live.name === name;
    return h('div', {
      class: `thumb${isLive || cam.pick === name ? ' on' : ''}${url || isLive ? '' : ' off'}`,
      onclick: (e) => { if (!e.target.closest('button')) { cam.pick = name; paintStage(); } },
    },
    h('div', { class: 'tv' }, url ? h('img', { src: url, alt: '' }) : h('div', { class: 'feed' }, h('div', { class: 'room' }))),
    h('div', { class: 'grow' },
      h('b', {}, name),
      isLive ? h('span', { class: 'chip ok pulse' }, h('span', { class: 'd' }), 'ao vivo')
        : h('span', { class: 'cam-acts' },
          h('button', { class: 'btn sm', type: 'button', onclick: () => { cam.pick = name; startLive(name, 'hd'); } }, 'ao vivo'),
          h('button', { class: 'btn sm ghost', type: 'button', onclick: (e) => snapshot(name, e.currentTarget) }, 'foto'))));
  }));
}

let camRun = 0;
async function loadCameras(quiet = false) {
  const box = $('#cameras-list');
  const run = ++camRun;
  if (!quiet) box.replaceChildren(skeleton());
  try {
    const { cameras } = await api.cameras();
    state.cameras = cameras;
    // One camera failing leaves only its own frame empty.
    const blobs = await Promise.all(cameras.map((n) => api.cameraImage(n).catch(() => null)));
    if (run !== camRun) return; // a newer load won
    const old = [...camUrls.values()];
    camUrls.clear();
    cameras.forEach((name, i) => { if (blobs[i]) camUrls.set(name, URL.createObjectURL(blobs[i])); });
    if (!cameras.includes(cam.pick)) cam.pick = cameras.find((n) => camUrls.has(n)) ?? cameras[0] ?? null;
    const frames = cameras.filter((n) => camUrls.has(n));
    $('#cam-shots').replaceChildren(...(frames.length
      ? frames.map((name) => h('a', { class: 'shot', href: camUrls.get(name), target: '_blank', rel: 'noopener', title: `Abrir ${name} em tamanho real` },
        h('img', { src: camUrls.get(name), alt: `Última foto da câmera ${name}`, decoding: 'async' }), h('span', {}, name)))
      : [h('p', { class: 'muted shots-empty' }, 'Sem fotos ainda. Toque em “Foto agora” ou peça ao Byte.')]));
    $('#sec-cameras .head p').textContent = cameras.length ? `${cameras.length} câmera${cameras.length === 1 ? '' : 's'}` : 'Fotos e ao vivo';
    if (!cameras.length) box.replaceChildren(empty('Nenhuma câmera configurada.', 'Configure BYTE_CAMERAS no servidor.'));
    paintStage();
    old.forEach((url) => URL.revokeObjectURL(url));
  } catch (err) {
    if (err.status === 401) return handleError('cameras', err);
    if (run === camRun && !quiet) box.replaceChildren(sectionError('Não consegui ler as câmeras.', () => loadCameras()));
  }
}

async function snapshot(name, button) {
  button.setAttribute('aria-busy', 'true');
  try {
    const { message } = await api.snapshotCamera(name);
    note('cameras', message || `Foto pedida: ${name}.`);
  } catch (err) {
    handleError('cameras', err);
  } finally {
    button.removeAttribute('aria-busy');
  }
}

// ---------------------------------------------------------------- live camera (Spec 11)
// One WebRTC view. The server holds "the" live view (opened by voice or chat) and pushes
// {"type":"camera_live"}; "ao vivo" on a card opens one here without touching that state.

const live = { pc: null, name: null, run: 0, fromServer: false, moving: null };

function liveStatus(text, isError = false) {
  const el = $('#cam-live-status');
  el.textContent = text;
  el.classList.toggle('error', isError);
}

function stopLive() {
  live.run++;
  holdStop();
  live.pc?.close();
  live.pc = null;
  live.name = null;
  live.fromServer = false;
  $('#cam-live-video').srcObject = null;
  liveStatus('');
  paintStage();
}

// Non-trickle: the offer goes out with every local candidate (host only, so this is quick).
function gathered(pc) {
  if (pc.iceGatheringState === 'complete') return Promise.resolve();
  return new Promise((resolve) => {
    const done = () => { if (pc.iceGatheringState === 'complete') resolve(); };
    pc.addEventListener('icegatheringstatechange', done);
    setTimeout(resolve, 2000);
  });
}

function mockStream(name) {
  const c = h('canvas', { width: 640, height: 360 });
  const g = c.getContext('2d');
  const draw = () => {
    if (!c.isConnected && live.name !== name) return;
    g.fillStyle = '#0a1018'; g.fillRect(0, 0, 640, 360);
    g.fillStyle = '#e8e2d0'; g.font = '20px monospace';
    g.fillText(`${name}  ${new Date().toLocaleTimeString('pt-BR')}`, 16, 32);
    requestAnimationFrame(draw);
  };
  draw();
  return c.captureStream(15);
}

async function startLive(name, quality, fromServer = false) {
  if (live.name === name && live.pc) { live.fromServer ||= fromServer; return; }
  stopLive();
  const run = live.run;
  live.name = name;
  live.fromServer = fromServer;
  cam.pick = name;
  paintStage();
  $('#cam-live-name').textContent = name;
  liveStatus('Conectando…');
  const video = $('#cam-live-video');
  if (MOCK) { video.srcObject = mockStream(name); liveStatus(''); return; }
  const pc = new RTCPeerConnection();
  live.pc = pc;
  pc.addTransceiver('video', { direction: 'recvonly' });
  pc.ontrack = (e) => { video.srcObject = e.streams[0] || new MediaStream([e.track]); };
  pc.onconnectionstatechange = () => {
    if (run !== live.run) return;
    if (pc.connectionState === 'connected') { liveStatus(''); setTimeout(() => checkFrames(pc, run), 5000); }
    else if (pc.connectionState === 'failed') liveStatus('Sem vídeo: a conexão com a câmera caiu.', true);
  };
  try {
    await pc.setLocalDescription(await pc.createOffer());
    await gathered(pc);
    if (run !== live.run) return;
    const { sdp } = await api.cameraWebrtc(name, pc.localDescription.sdp, quality);
    if (run !== live.run) return;
    await pc.setRemoteDescription({ type: 'answer', sdp });
  } catch (err) {
    if (run !== live.run) return;
    if (err.status === 401) return handleError('cameras', err);
    liveStatus(err.status === 404 ? 'Vídeo ao vivo desligado no servidor.'
      : err.status === 503 && !hevc() ? H265_HELP
      : err.status === 503 ? 'Câmera fora do ar.' : err.message || 'Não consegui abrir o vídeo.', true);
  }
}

// The cameras stream H.265; Edge and Firefox offer no H.265 over WebRTC, so the server finds no
// common codec and answers 503.
const hevc = () => RTCRtpReceiver.getCapabilities?.('video')?.codecs.some((c) => c.mimeType === 'video/H265') ?? false;
const H265_HELP = 'Sem imagem: a câmera envia H.265 e este navegador não decodifica. Use o Chrome ou mude a câmera para H.264.';

// Connected but no picture: usually a codec the browser cannot decode (H.265 on Edge and Firefox).
async function checkFrames(pc, run) {
  if (run !== live.run || $('#cam-live-video').videoWidth) return;
  let codec = '';
  (await pc.getStats()).forEach((s, _, all) => {
    if (s.type === 'inbound-rtp' && s.kind === 'video') codec = all.get(s.codecId)?.mimeType?.split('/')[1] || '';
  });
  if (run !== live.run || $('#cam-live-video').videoWidth) return;
  liveStatus(codec === 'H265' ? H265_HELP : `Conectado, mas sem imagem${codec ? ` (${codec})` : ''}.`, true);
}

// Reads the server's live view; a view opened from a card stays until closed here.
async function syncLive() {
  try {
    const { live: view } = await api.cameraLive();
    if (view) startLive(view.camera, view.quality === 'sd' ? 'sd' : 'hd', true);
    else if (live.fromServer) stopLive();
  } catch (err) {
    if (err.status === 401) handleError('cameras', err);
  }
}

function closeLive() {
  const wasServer = live.fromServer;
  stopLive();
  if (wasServer) api.closeCameraLive().catch((err) => handleError('cameras', err));
}

// The camera stops a move by itself after ~1 s: resend while the button is held.
function holdMove(move) {
  holdStop();
  const name = live.name;
  const [pan, tilt, zoom] = move.split(',').map(Number);
  const send = () => api.moveCamera(name, { pan, tilt, zoom }).catch((err) => { holdStop(); handleError('cameras', err); });
  send();
  live.moving = { name, timer: setInterval(send, 500) };
}

function holdStop() {
  if (!live.moving) return;
  clearInterval(live.moving.timer);
  api.stopCamera(live.moving.name).catch(() => {});
  live.moving = null;
}

function wireLive() {
  $('#cam-live-close').addEventListener('click', closeLive);
  $('#cam-shot').addEventListener('click', (e) => { const n = live.name || cam.pick; if (n) snapshot(n, e.currentTarget); });
  const pad = $('#cam-ptz');
  pad.addEventListener('pointerdown', (e) => {
    const b = e.target.closest('[data-move]');
    if (!b) return;
    b.setPointerCapture(e.pointerId);
    holdMove(b.dataset.move);
  });
  ['pointerup', 'pointercancel', 'lostpointercapture'].forEach((t) => pad.addEventListener(t, holdStop));
  window.addEventListener('blur', holdStop);
}

let panelLink = null;
function startPanelLink() {
  if (MOCK || panelLink) return;
  // Browsers cannot set Authorization on a WebSocket: the token rides as a subprotocol.
  panelLink = panelSocket({
    open: () => new WebSocket(wsUrl('/ws/panel'), ['bearer', token.get() || '']),
    onWeather: () => loadWeather(true),
    onLynus: loadLynus,
    onCamera: () => loadCameras(true),
    onCameraLive: syncLive,
    onDocuments: () => loadDocuments(true),
    onOpen: () => { loadWeather(true); loadLynus(); loadDocuments(true); loadCameras(true); syncLive(); },
  });
}

// ---------------------------------------------------------------- chat

// Off home the transcript is hidden: the latest reply shows as a toast above the compact bar.
let toastTimer = 0;
const onHome = () => $('#app').dataset.view === 'home';
function toast(text, error = false) {
  if (onHome() || !text) return;
  const box = $('#toast');
  $('.toast-text', box).textContent = text;
  box.classList.toggle('error', error);
  box.hidden = false;
  armToast();
}
function armToast() {
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { if (!$('#toast').matches(':hover')) $('#toast').hidden = true; }, 8000);
}
function wireToast() {
  const box = $('#toast');
  $('.toast-x', box).addEventListener('click', () => { box.hidden = true; });
  box.addEventListener('mouseleave', armToast);
}

// Only typed chat lands here; speech goes to the terminal.
function addMsg(kind, text) {
  if (kind === 'error' || kind === 'system') toast(text, kind === 'error');
  const box = $('#transcript');
  box.hidden = false;
  const who = { me: 'você', agent: 'byte', error: 'erro', system: 'sys' }[kind];
  const body = h('span', { class: 'body' }, text);
  const msg = h('p', { class: `msg ${kind}` }, h('span', { class: 'who' }, who), body);
  box.append(msg);
  box.scrollTop = box.scrollHeight;
  return body;
}

// Drives the atom's speaking re-measurement from the rhythm of the text being typed out.
async function speak(text) {
  const body = addMsg('agent', '');
  toast(text);
  if (reducedMotion.matches) { body.textContent = text; return; }
  speaking++;
  setAgent('speaking');
  const caret = h('span', { class: 'caret', 'aria-hidden': 'true' });
  body.append(caret);
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    caret.before(ch);
    atom?.setLevel(/[aeiouáéíóúâêôãõ]/i.test(ch) ? 0.75 + Math.random() * 0.25 : /\s/.test(ch) ? 0.1 : 0.45);
    await new Promise((r) => setTimeout(r, /[.,;:!?]/.test(ch) ? 140 : 22));
    $('#transcript').scrollTop = $('#transcript').scrollHeight;
  }
  caret.remove();
  speaking--;
  if (!speaking) atom?.setLevel(0);
  idleOrListening();
}

/** Sends `text` to Byte (optionally limited to one tool segment); returns the reply, or null. */
async function sendChat(text, segment) {
  const box = $('#transcript');
  clearPending(document); // any new utterance drops the agent's pending action
  addMsg('me', text);
  try {
    const res = await withAgent(api.chat(text, state.conversationId, segment));
    state.conversationId = res.conversation_id;
    await speak(res.content);
    if (res.pending_confirmation) {
      showPending(res.pending_confirmation.summary, onHome() ? box : $('#global-pending'), {
        onConfirm: () => sendChat('sim'),
        onCancel: () => addMsg('system', 'Cancelado. Nada foi executado.'),
      });
      box.scrollTop = box.scrollHeight;
    }
    refreshAll(null, true);
    return res.content;
  } catch (err) {
    if (err.status === 401) {
      if (!token.get()) return null;
      signOut('Token recusado. Entre de novo.');
      return null;
    }
    addMsg('error', err.status === 502 ? 'O modelo não respondeu. Tente de novo.' : err.message);
    return null;
  }
}

// ---------------------------------------------------------------- muse
// Muse (Spec 12) has no direct route: the panel asks Byte with segment "muse". Each click costs
// one model call, so nothing here polls.

async function museSend(e) {
  e.preventDefault();
  const input = $('#muse-task'), text = input.value.trim(), btn = $('#muse-send');
  if (!text || btn.disabled) return;
  btn.disabled = true;
  const reply = await sendChat(text, 'muse');
  btn.disabled = false;
  if (reply == null) return;
  input.value = '';
  $('#muse-reply').textContent = reply;
  $('#muse-last').hidden = false;
}

async function museStatus() {
  const btn = $('#muse-status-btn');
  if (btn.disabled) return;
  btn.disabled = true;
  const reply = await sendChat('Como estão as tarefas do Muse?', 'muse');
  btn.disabled = false;
  if (reply == null) return;
  const out = $('#muse-status');
  out.textContent = reply;
  out.classList.remove('muted');
}

// ---------------------------------------------------------------- lynus
// Lynus drives Claude Code on its own (Spec 5). Byte takes the project and the task, then the
// chat belongs to Lynus while it is active. The server pushes "changed"; GET /lynus is the truth.

let lynusCore = null;
const lynus = { target: 'byte', handoff: false, view: null, thinking: false, drawn: 0, first: '' };

const lynusRoute = () => route({ target: lynus.target, phase: lynus.view?.phase ?? 'off', handoff: lynus.handoff });

function renderLynus() {
  const r = lynusRoute();
  const phase = lynus.view?.phase;
  $('#to-byte').setAttribute('aria-pressed', String(lynus.target === 'byte'));
  $('#to-lynus').setAttribute('aria-pressed', String(lynus.target === 'lynus'));
  $('#to-lynus').toggleAttribute('data-waiting', lynus.handoff);
  const chip = phaseText(lynus.view);
  $('#lynus-phase').textContent = chip && lynus.thinking && isActive(phase) ? `${chip} · pensando…` : chip;
  $('#lynus-stop').hidden = !isActive(phase);
  $('#lynus-log').hidden = r.shown !== 'lynus';
  // The panel wears the name and colour of the agent on screen (style.css :root[data-persona]).
  const name = r.shown === 'lynus' ? 'Lynus' : 'Byte';
  $('#brand-name').textContent = name;
  document.title = name;
  if (r.shown === 'lynus') document.documentElement.dataset.persona = 'lynus';
  else delete document.documentElement.dataset.persona;
  projectTerm?.setAccent(r.shown === 'lynus' ? getComputedStyle(document.documentElement).getPropertyValue('--accent-rgb').trim() : null);
  // Lynus has its own core: the iron atom stays Byte's.
  $('#orb').hidden = r.shown === 'lynus';
  $('#lynus-orb').hidden = r.shown !== 'lynus';
  if (r.shown === 'lynus') {
    lynusCore ??= createLynusCore($('#lynus-orb'));
    lynusCore.setState(coreState(phase, lynus.thinking));
  }
  $('#transcript').hidden = r.shown === 'lynus' || !$('#transcript').childElementCount;
  $('#chat-input').placeholder = placeholder(r, lynus.handoff);
  $('#chat-label').textContent = r.sendTo === 'lynus' ? 'Mensagem para o Lynus' : 'Mensagem para o Byte';
}

// Appends only new notes, so earlier ones do not replay their entrance; a new task redraws.
function renderLynusNotes() {
  const notes = lynus.view?.notes ?? [];
  const log = $('#lynus-log');
  const first = notes.length ? `${notes[0].at}|${notes[0].text}` : '';
  if (first !== lynus.first || notes.length < lynus.drawn) {
    log.replaceChildren();
    lynus.drawn = 0;
    lynus.first = first;
  }
  const fresh = notes.slice(lynus.drawn);
  if (!fresh.length) return;
  if (fresh.some((n) => n.role !== 'owner')) lynus.thinking = false;
  log.append(...fresh.map((n) => {
    const look = noteLook(n.role);
    return h('p', { class: `msg ${look.kind}` }, h('span', { class: 'who' }, look.who), h('span', { class: 'body' }, n.text));
  }));
  lynus.drawn = notes.length;
  log.scrollTop = log.scrollHeight;
  const said = fresh.filter((n) => n.role !== 'owner').at(-1);
  if (said) toast(said.text);
}

async function loadLynus() {
  if (MOCK) return;
  try {
    const view = await api.lynus();
    const before = lynus.view?.phase;
    lynus.view = view;
    if (lynus.handoff && isActive(view.phase)) Object.assign(lynus, { handoff: false, target: 'lynus' });
    if (before !== undefined && before !== view.phase) term.log('lynus', phaseText(view) || 'livre');
    if (!isActive(view.phase)) lynus.thinking = false;
    renderLynusNotes();
    renderLynus();
  } catch (err) {
    if (err.status === 503) {
      $('#to-lynus').disabled = true;
      $('#to-lynus').title = err.message;
      return;
    }
    if (err.status === 401) return handleError('lynus', err);
    term.log('lynus', err.message, 'error');
  }
}

function chooseLynus() {
  lynus.target = 'lynus';
  lynus.handoff = !isActive(lynus.view?.phase);
  renderLynus();
  if (lynus.handoff) sendChat(HANDOFF); // Byte asks for the project and the task
}

function chooseByte() {
  Object.assign(lynus, { target: 'byte', handoff: false });
  renderLynus();
}

async function sendLynus(text) {
  lynus.thinking = true;
  renderLynus();
  try {
    await api.lynusSay(text);
  } catch (err) {
    lynus.thinking = false;
    if (err.status === 401) return handleError('lynus', err);
    term.log('lynus', err.status === 409 ? 'O Lynus não está com uma tarefa ativa.' : err.message, 'error');
    loadLynus();
  }
}

async function stopLynus() {
  $('#lynus-stop').disabled = true;
  try {
    await api.lynusStop();
  } catch (err) {
    if (err.status === 401) return handleError('lynus', err);
    term.log('lynus', err.message, 'error');
  } finally {
    $('#lynus-stop').disabled = false;
    loadLynus();
  }
}

function sendTyped(text) {
  const r = lynusRoute();
  if (r.sendTo === 'lynus') return sendLynus(text);
  if (r.shown === 'lynus') chooseByte(); // Lynus finished: the owner is talking to Byte again
  return sendChat(text);
}

// ---------------------------------------------------------------- voice

const WAKE_KEY = 'byte.wake';
const TALK_WORD = { off: 'Falar', wake: 'Falar', connecting: 'Conectando', listening: 'Ouvindo', thinking: 'Pensando', speaking: 'Falando' };
const storedWake = {
  get: () => { try { return localStorage.getItem(WAKE_KEY) === '1'; } catch { return false; } },
  set: (on) => { try { localStorage.setItem(WAKE_KEY, on ? '1' : '0'); } catch { /* private mode */ } },
};

function voiceNote(text, isError = false) {
  const el = $('#voice-note');
  el.textContent = text;
  el.classList.toggle('error', isError);
}

const voice = createVoice({
  getToken: () => token.get(),
  getConversationId: () => state.conversationId,
  onConversation: (id) => { state.conversationId = id; },
  onLevel: (x) => atom?.setLevel(x),
  onNotice: (text, isError) => {
    voiceNote(text, isError);
    if (isError && text) term.log('voz', text, 'error');
  },
  onClosing: (on) => {
    $('#voice').style.setProperty('--closing', `${IDLE_WARN_SECONDS}s`);
    $('#voice').toggleAttribute('data-closing', on);
  },
  onTranscript: (role, text) => {
    if (role === 'user') clearPending($('#transcript')); // a spoken utterance drops it server-side too
    term.log('voz', `${role === 'user' ? 'você' : 'byte'}: ${text}`, 'voice');
  },
  onState: (next) => {
    const wasLive = Boolean(VOICE_AGENT[voiceState]);
    voiceState = next;
    $('#voice').dataset.voice = next;
    $('#talk-word').textContent = TALK_WORD[next];
    $('#talk').setAttribute('aria-label', VOICE_AGENT[next] ? `${TALK_WORD[next]}. Parar a conversa por voz` : 'Falar com o Byte');
    if (!wasLive && VOICE_AGENT[next]) term.log('voz', 'conversa por voz aberta', 'voice');
    if (wasLive && !VOICE_AGENT[next]) {
      term.log('voz', 'conversa por voz encerrada', 'voice');
      refreshAll(null, true); // tools may have changed the house
      loadReminders(true);
    }
    idleOrListening();
  },
});

function renderAgent() {
  const set = (id, text) => { const el = $(id); if (el.textContent !== text) el.textContent = text; };
  set('#ag-state', $('#agent-state').textContent);
  set('#ag-voice', VOICE_LABEL[voiceState] || voiceState);
  set('#ag-wake', $('#wake-toggle').getAttribute('aria-pressed') === 'true' ? 'ligada' : 'desligada');
  set('#ag-conv', state.conversationId || 'nova');
  set('#ag-pending', $('.pending .summary')?.textContent || 'nenhuma');
  set('#ag-uptime', elapsed(Date.now() - state.since));
}

function newConversation() {
  state.conversationId = null;
  clearPending($('#transcript'));
  $('#transcript').replaceChildren();
  $('#transcript').hidden = true;
  term.log('chat', 'nova conversa');
}

function setWakeUi(on) {
  $('#wake-toggle').setAttribute('aria-pressed', String(on));
}

async function toggleWake() {
  const on = $('#wake-toggle').getAttribute('aria-pressed') !== 'true';
  setWakeUi(on);
  storedWake.set(on);
  if (!on) voiceNote('');
  const ok = await voice.setWake(on);
  if (on && !ok) { setWakeUi(false); storedWake.set(false); }
}

// Audio may only start after a user gesture, so a remembered "escuta ativa" waits for the first one.
function armStoredWake() {
  if (!storedWake.get()) return;
  voiceNote('Escuta ativa: toque em qualquer lugar da página para ligar o microfone.');
  const go = (e) => {
    removeEventListener('pointerdown', go, true);
    removeEventListener('keydown', go, true);
    if (e.target.closest?.('#wake-toggle') || !token.get()) return; // its own click decides
    setWakeUi(true);
    voice.setWake(true).then((ok) => { if (!ok) setWakeUi(false); });
  };
  addEventListener('pointerdown', go, true);
  addEventListener('keydown', go, true);
}

// ---------------------------------------------------------------- session

let gateAtom = null;
function showGate(message = '') {
  $('#app').hidden = true;
  $('#gate').hidden = false;
  gateAtom ??= createAtom($('#gate-orb'));
  $('#gate-error').textContent = message;
  $('#gate-token').setAttribute('aria-invalid', String(Boolean(message)));
  $('#gate-token').focus();
}

// Nothing the owner saw may stay in the DOM after signing out.
function wipePanel() {
  Object.assign(state, { lights: null, climates: null, music: null, devices: null, conversationId: null });
  devicesAt = 0;
  $('#music-devices').replaceChildren();
  $('#transcript').replaceChildren();
  $('#transcript').hidden = true;
  Object.assign(lynus, { target: 'byte', handoff: false, view: null, thinking: false, drawn: 0, first: '' });
  $('#lynus-log').replaceChildren();
  renderLynus();
  state.reminders = null;
  announced.clear();
  term.wipe();
  $('#next-alert').hidden = true;
  state.weather = null;
  $('#wx-chip').hidden = true;
  $('#srv-chip').hidden = true;
  state.diag = {};
  $('#diag-list').replaceChildren();
  $('#diag-counts').replaceChildren();
  $('#diag-when').textContent = '';
  $('#wx-body').replaceChildren();
  $('#wx-place').textContent = '';
  $('#wx-home').hidden = true;
  $('#next-alert').replaceChildren();
  delete $('#next-alert').dataset.kind;
  $('#fn-badge').hidden = true;
  [...Object.values(BOX), '#agenda-list', '#finance-list', '#alerts-list'].forEach((sel) => $(sel).replaceChildren());
  $('#music-results').replaceChildren(h('div', { class: 'empty-state' }, 'Busque uma faixa ou abra suas playlists.'));
  $('#finance-total').textContent = '—';
  $('#ex-cats').replaceChildren();
  $('#chat-input').value = '';
  dropCameras();
  stopLive();
  document.querySelectorAll('.pending').forEach((p) => p.remove());
  document.querySelectorAll('.note').forEach((n) => { n.textContent = ''; });
}

// ---------------------------------------------------------------- project terminal

let projectTerm = null;

function showProject(project) {
  const view = paneView(project);
  const xterm = view.mode === 'xterm';
  $('#term-out').hidden = xterm;
  $('#term-form').hidden = xterm;
  $('#term-clear').hidden = xterm;
  $('#term-xterm').hidden = !xterm;
  const opened = xterm && !$('#app').hasAttribute('data-project');
  $('#app').toggleAttribute('data-project', xterm);
  $('#term-title').textContent = view.title;
  if (opened) showView('memory', '#pane-term'); // a project opened by voice shows its claude
  if (xterm) projectTerm?.focus();
}

function startProjectTerm() {
  if (MOCK || projectTerm) return;
  let shown = null;
  projectTerm = connectProjectTerm({
    getToken: () => token.get(),
    el: $('#term-xterm'),
    onState: (project) => {
      if (project !== shown) term.log('dev', project ? `projeto aberto: ${project}` : 'projeto fechado');
      shown = project;
      showProject(project);
    },
  });
}

function signOut(message = '') {
  projectTerm?.close();
  projectTerm = null;
  panelLink?.close();
  panelLink = null;
  showProject(null);
  token.clear();
  voice.shutdown();
  setWakeUi(false);
  voiceNote('');
  timers.forEach(clearInterval);
  timers = [];
  clearTimeout(pendingExpiry);
  wipePanel();
  showGate(message);
}

async function signIn(e) {
  e.preventDefault();
  const input = $('#gate-token');
  const value = input.value.trim();
  if (value.length < 32) return showGate('O token precisa ter pelo menos 32 caracteres.');
  const btn = $('button[type="submit"]', e.currentTarget);
  btn.setAttribute('aria-busy', 'true');
  btn.disabled = true;
  try {
    await signInDevice(value);
    const s = await api.state();
    input.value = '';
    enter(s);
  } catch (err) {
    token.clear();
    showGate(err.status === 401 ? 'Token recusado pelo servidor.'
      : err.status ? err.message
      : 'Servidor fora do ar, ou o certificado dele ainda não é confiável neste aparelho.');
  } finally {
    btn.removeAttribute('aria-busy');
    btn.disabled = false;
  }
}

function enter(initial) {
  $('#gate').hidden = true;
  $('#app').hidden = false;
  if (!atom) atom = createAtom($('#orb'));
  if (!agentAtom) agentAtom = createAtom($('#ag-atom'), { points: 2500 });
  if (!talkAtom) talkAtom = createAtom($('#talk-atom'), { points: 700 });
  state.since = Date.now();
  term.log('sys', `painel conectado${MOCK ? ' (mock)' : ''}. Digite help para ver os comandos.`);
  setAgent('idle');
  applyState(initial, false);
  if (initial.pending_confirmation) showPanelPending(initial.pending_confirmation.summary, null);
  loadScenes();
  loadReminders();
  loadMemories();
  loadDocuments();
  loadLists();
  loadToday();
  loadAgenda();
  loadFinance();
  loadHealth();
  loadWeather();
  loadCameras();
  loadDiagnostics();
  loadSpeaker();
  armStoredWake();
  startProjectTerm();
  startPanelLink();
  const tick = () => {
    $('#clock').textContent = hm(new Date());
    // Hands as angles since local midnight: they only ever turn forward (except once at midnight).
    const t = (Date.now() / 1000 - new Date().getTimezoneOffset() * 60) % 86_400;
    const hands = $('#clock-art').style;
    hands.setProperty('--s', `${Math.floor(t) * 6}deg`);
    hands.setProperty('--m', `${t / 10}deg`);
    hands.setProperty('--h', `${t / 120}deg`);
    tickMusic();
    tickAlerts();
    renderAgent();
    renderPreviews();
  };
  tick();
  timers.push(
    setInterval(tick, 1000),
    // ponytail: polling; /ws/notifications has one listener and it belongs to the device.
    setInterval(() => { if (!document.hidden && busy === 0) refreshAll(null, true); }, 20_000),
    setInterval(() => { if (!document.hidden) loadReminders(true); }, 10_000),
    setInterval(() => { if (!document.hidden) loadToday(true); }, 60_000),
    setInterval(() => { if (!document.hidden) loadWeather(true); }, 10 * 60_000),
    setInterval(() => { if (!document.hidden) { loadDiagnostics(); loadSpeaker(); } }, 60_000),
  );
}

// ---------------------------------------------------------------- wiring

// The nav opens one area in the sheet; "home" closes it. Screens stay mounted (voice and timers
// keep running), only the one on shows.
function showView(name, target = null) {
  const app = $('#app');
  app.dataset.view = name;
  document.querySelectorAll('#holo-nav a').forEach((a) => {
    if (a.dataset.view === name) a.setAttribute('aria-current', 'page');
    else a.removeAttribute('aria-current');
  });
  placePill();
  if (name === 'home') return;
  const el = target && $(target);
  const screen = screenOf(target, name, el?.closest('.view')?.id);
  app.dataset.screen = screen;
  document.querySelectorAll('#rail [data-area]').forEach((g) => { g.hidden = g.dataset.area !== name; });
  document.querySelectorAll('#rail .item').forEach((b) => b.classList.toggle('on', b.dataset.screen === screen));
  const view = $(`#${SCREEN_EL[screen]}`);
  const changed = !view.classList.contains('on');
  document.querySelectorAll('#console .view').forEach((v) => v.classList.toggle('on', v === view));
  if (changed) {
    $('.vb', view).scrollTop = 0;
    view.querySelectorAll('.rise').forEach((r) => { r.style.animation = 'none'; void r.offsetHeight; r.style.animation = ''; });
  }
  if (el && el !== view) el.scrollIntoView({ block: 'start' });
  if (screen === 'music' && token.get() && Date.now() - devicesAt > 15_000) loadDevices();
  if (screen === 'term' && matchMedia('(pointer: fine)').matches) $('#term-input').focus({ preventScroll: true });
}

const showScreen = (screen) => showView(areaOf(screen), `#${SCREEN_EL[screen]}`);

// The glass pill under the current nav item.
function placePill() {
  const on = $('#holo-nav a[aria-current]');
  const pill = $('#holo-nav .pill');
  if (!on || !pill) return;
  pill.style.left = `${on.offsetLeft}px`;
  pill.style.width = `${on.offsetWidth}px`;
}

// ---------------------------------------------------------------- home orbit

// One preview row: optional time, title and detail, optional right-hand control.
const prow = ({ tm, title, sub, right, done, onclick }) => h(onclick ? 'button' : 'div', { class: 'row', type: onclick ? 'button' : null, onclick },
  tm ? h('span', { class: 'tm' }, tm) : null,
  h('span', { class: 'grow' }, h('b', { class: done ? 'd' : null }, title), sub ? h('small', {}, sub) : null),
  right || null);
const go = (screen) => () => { closeOrbit(); showScreen(screen); };
const nothing = (text) => h('div', { class: 'row' }, h('span', { class: 'grow' }, h('small', {}, text)));

// What each shortcut shows: the small line under its icon, the preview's subtitle and body.
const PREVIEW = {
  today() {
    const items = state.todayItems;
    if (!items) return { small: '—', body: [nothing('carregando…')] };
    const done = items.filter((i) => i.status === 'Feita' || i.status === 'Mínima').length;
    const now = clockText(new Date());
    const rows = items.filter((i) => !isPast(i, now)).slice(0, 4).map((i) => prow({ tm: i.time || 'dia todo', title: i.title, sub: KIND[i.kind]?.word, done: i.status === 'Feita', onclick: go('today') }));
    return { small: `${done} de ${items.length} feitos`, body: rows.length ? rows : [nothing('nada mais hoje')] };
  },
  lights() {
    const lights = state.lights || [];
    const acs = state.climates || [];
    const lit = lights.filter((l) => l.power && l.available !== false).length;
    const rows = lights.map((l) => prow({
      title: l.name, sub: l.available === false ? 'indisponível' : l.power ? `${l.mode === 'colour' ? l.color.brightness : l.brightness}%` : 'desligada',
      right: h('button', { class: `sw2${l.power ? ' on' : ''}`, type: 'button', disabled: l.available === false, 'aria-pressed': String(l.power), 'aria-label': `${l.name}: alternar`,
        onclick: () => runAction('lights', () => api.setLight(l.name, { power: !l.power })) }),
    }));
    rows.push(...acs.map((c) => prow({
      title: c.name, sub: c.available === false ? 'indisponível' : c.power ? `ligado · ${deg(c.target_temperature)}` : 'desligado',
      right: h('button', { class: `sw2${c.power ? ' on' : ''}`, type: 'button', disabled: c.available === false, 'aria-pressed': String(c.power), 'aria-label': `${c.name}: alternar`,
        onclick: () => runAction('climate', () => api.setClimate(c.name, { power: !c.power })) }),
    })));
    return { small: lights.length ? `${lit} de ${lights.length} acesas` : '—', body: rows.length ? rows : [nothing('nenhum aparelho')] };
  },
  music() {
    const m = state.music;
    if (!m?.item) return { small: m === null ? 'indisponível' : 'nada tocando', body: [nothing('Nada tocando agora.'), h('button', { class: 'add', type: 'button', onclick: go('music') }, 'Abrir música')] };
    return { small: m.playing ? m.item.name : 'pausado', sub: m.device || 'Spotify', body: [
      h('div', { class: 'np' }, (() => { const a = h('div', { class: 'cv' }); paintArt(a, m.item); return a; })(), h('div', {}, h('b', {}, m.item.name), h('small', {}, m.item.artist || ''))),
      h('div', { class: 'ctl' },
        h('button', { type: 'button', 'aria-label': 'Faixa anterior', onclick: () => runAction('music', () => api.controlMusic({ skip: 'previous' })) }, icon(MUSIC_ICON.prev)),
        h('button', { class: 'pp', type: 'button', 'aria-label': m.playing ? 'Pausar' : 'Tocar',
          onclick: () => runAction('music', () => (m.playing ? api.controlMusic({ paused: true }) : api.play({}))) }, icon(m.playing ? MUSIC_ICON.pause : MUSIC_ICON.play)),
        h('button', { type: 'button', 'aria-label': 'Próxima faixa', onclick: () => runAction('music', () => api.controlMusic({ skip: 'next' })) }, icon(MUSIC_ICON.next))),
    ] };
  },
  agenda() {
    const ev = state.events;
    if (!ev) return { small: '—', body: [nothing('carregando…')] };
    const rows = ev.slice(0, 4).map((e) => { const s0 = new Date(e.start); return prow({ tm: hm(s0), title: e.title, sub: `${e.duration_minutes} min`, onclick: go('agenda') }); });
    return { small: `${ev.length} evento${ev.length === 1 ? '' : 's'} hoje`, body: rows.length ? rows : [nothing('Nada marcado hoje.')] };
  },
  finance() {
    const total = state.financeTotal;
    const m = state.money;
    const body = [h('div', { class: 'kpi mono' }, total == null ? '—' : brl(total))];
    if (state.bills) body.push(...billsSoon(state.bills, localDate()).slice(0, 2).map((b) => prow({ title: b.description, sub: `vence ${dueText(b.due)}`, right: h('b', { class: 'mono warn' }, brl(b.amount_cents)), onclick: go('finance') })));
    if (m) body.push(prow({ title: 'Saldo', sub: 'no mês', right: h('b', { class: 'mono' }, brl(m.balance_cents)), onclick: go('finance') }));
    return { small: total == null ? '—' : `${brl(total)} no mês`, sub: 'gasto no mês', body };
  },
  cameras() {
    const cams = state.cameras;
    if (!cams) return { small: '—', body: [nothing('carregando…')] };
    return { small: `${cams.length} câmera${cams.length === 1 ? '' : 's'}`, body: [
      h('div', { class: 'cams' }, ...cams.map((name) => h('button', { class: 'cam', type: 'button', onclick: () => { closeOrbit(); showScreen('cameras'); startLive(name, 'hd'); } }, h('span', {}, name), h('em', {}, 'ver ao vivo')))),
    ] };
  },
  alerts() {
    const rs = state.reminders;
    if (!rs) return { small: '—', body: [nothing('carregando…')] };
    const rows = rs.slice(0, 4).map((r) => prow({ title: r.text, sub: `${r.kind} · ${whenText(new Date(r.at))}`, onclick: go('alerts') }));
    return { small: `${rs.length} pendente${rs.length === 1 ? '' : 's'}`, badge: rs.length, body: rows.length ? rows : [nothing('Nenhum lembrete.')] };
  },
  weather() {
    const w = state.weather;
    const now = w?.home_now;
    if (!now) return { small: '—', body: [nothing('Previsão indisponível.')] };
    const days = w.forecast?.days?.slice(1, 5) || [];
    return { small: `${deg(now.temperature)} · ${now.raining ? 'chuva' : CONDITION_WORD[now.condition]}`, title: homeCity || 'Tempo', sub: now.raining ? 'chovendo' : CONDITION_WORD[now.condition], body: [
      h('div', { class: 'wx2' }, h('b', { class: 'kpi' }, deg(now.temperature)), h('small', {}, w.forecast ? `sensação ${deg(w.forecast.current.feels_like)} · umidade ${w.forecast.current.humidity}%` : '')),
      days.length ? h('div', { class: 'fc' }, ...days.map((d) => h('span', {}, dayLabel(d.day, w.forecast.days[0].day), h('b', {}, deg(d.high)), h('small', {}, deg(d.low))))) : null,
    ].filter(Boolean) };
  },
};

// Rebuilt only when what it shows changed, so a hovered preview never flickers under the pointer.
const previewSeen = new Map();
function renderPreviews() {
  for (const opt of document.querySelectorAll('#orbit .opt')) {
    const screen = opt.dataset.screen;
    let view;
    try { view = PREVIEW[screen](); } catch { continue; }
    const pop = $(`#pops .pop[data-n="${opt.dataset.n}"]`);
    const key = JSON.stringify([view.small, view.sub, view.title, view.badge, view.body.map((n) => n.textContent + (n.querySelector?.('.on') ? '1' : ''))]);
    if (previewSeen.get(screen) === key) continue;
    previewSeen.set(screen, key);
    $('[data-sub]', opt).textContent = view.small;
    const badge = $('.fl>i>b', opt);
    badge.hidden = !view.badge;
    if (view.title) $('header b', pop).textContent = view.title;
    $('header small', pop).textContent = view.sub ?? view.small;
    $('.pb', pop).replaceChildren(...view.body);
  }
}

// The open preview: shown on hover beside the ring, kept while the pointer travels into it.
let openPop = null;
let popTimer = 0;
function showPop(opt) {
  clearTimeout(popTimer);
  const pop = $(`#pops .pop[data-n="${opt.dataset.n}"]`);
  document.querySelectorAll('#orbit .opt.act').forEach((o) => o !== opt && o.classList.remove('act'));
  document.querySelectorAll('.beams line.on').forEach((l) => l.classList.remove('on'));
  $(`.beams line[data-n="${opt.dataset.n}"]`)?.classList.add('on');
  opt.classList.add('act');
  if (openPop === pop) return;
  openPop?.classList.remove('on');
  openPop = pop;
  const ic = $('.fl>i', opt).getBoundingClientRect();
  const cx = innerWidth / 2;
  const gap = 380;
  const y = Math.min(Math.max(ic.top + ic.height / 2 - pop.offsetHeight / 2, 84), innerHeight - pop.offsetHeight - 120);
  pop.style.top = `${y}px`;
  pop.style.left = `${pop.classList.contains('r') ? cx + gap : cx - gap - pop.offsetWidth}px`;
  pop.classList.add('on');
}
function hidePop(now = false) {
  clearTimeout(popTimer);
  const run = () => {
    openPop?.classList.remove('on');
    openPop = null;
    document.querySelectorAll('#orbit .opt.act').forEach((o) => o.classList.remove('act'));
    document.querySelectorAll('.beams line.on').forEach((l) => l.classList.remove('on'));
  };
  if (now) run(); else popTimer = setTimeout(run, 260);
}
function closeOrbit() {
  hidePop(true);
  $('#app').classList.remove('open');
  $('#orb-btn').setAttribute('aria-expanded', 'false');
}
function wireOrbit() {
  $('#orb-btn').addEventListener('click', () => {
    const open = !$('#app').classList.contains('open');
    if (!open) return closeOrbit();
    renderPreviews();
    $('#app').classList.add('open');
    $('#orb-btn').setAttribute('aria-expanded', 'true');
  });
  for (const opt of document.querySelectorAll('#orbit .opt')) {
    opt.addEventListener('mouseenter', () => showPop(opt));
    opt.addEventListener('focus', () => showPop(opt));
    opt.addEventListener('mouseleave', () => hidePop());
    opt.addEventListener('click', go(opt.dataset.screen));
  }
  for (const pop of document.querySelectorAll('#pops .pop')) {
    pop.addEventListener('mouseenter', () => clearTimeout(popTimer));
    pop.addEventListener('mouseleave', () => hidePop());
    $('[data-open]', pop).addEventListener('click', (e) => { e.preventDefault(); go(pop.dataset.screen)(); });
  }
  // Capture: Escape closes the ring before it would close anything else.
  addEventListener('keydown', (e) => {
    if (e.key !== 'Escape' || !$('#app').classList.contains('open')) return;
    closeOrbit();
    e.stopImmediatePropagation();
  }, true);
}

function wire() {
  wireLive();
  $('#devices-refresh').addEventListener('click', loadDevices);
  $('#briefing-btn').addEventListener('click', async () => {
    try { note('alerts', (await api.briefing()).text); } catch (err) { handleError('alerts', err); }
  });
  $('#wx-home').addEventListener('click', weatherHome);
  $('#gate-form').addEventListener('submit', signIn);
  $('#logout').addEventListener('click', () => signOut());
  const speaker = $('#speaker-volume');
  speaker.addEventListener('input', () => rangeFill(speaker, $('#speaker-out')));
  speaker.addEventListener('change', () => runAction('speaker', () => api.setSpeaker(Number(speaker.value))));

  document.querySelectorAll('#holo-nav a').forEach((a) => a.addEventListener('click', (e) => {
    e.preventDefault();
    const view = a.dataset.view;
    showView($('#app').dataset.view === view ? 'home' : view); // the open item closes it again
  }));
  document.querySelectorAll('#rail .item').forEach((b) => b.addEventListener('click', () => showScreen(b.dataset.screen)));
  wireOrbit();
  wireToast();
  $('#lights-off').addEventListener('click', lightsOff);
  addEventListener('resize', placePill);
  document.fonts?.ready.then(placePill);
  $('#next-alert').addEventListener('click', (e) => { e.preventDefault(); showScreen('alerts'); });
  $('#wx-chip').addEventListener('click', (e) => { e.preventDefault(); showScreen('weather'); });
  $('#srv-chip').addEventListener('click', () => showView('settings', '#sec-diag'));
  $('#diag-refresh').addEventListener('click', () => loadDiagnostics(true));
  $('#drawer-close').addEventListener('click', () => showView('home'));
  addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && $('#app').dataset.view !== 'home' && !e.target.closest('.term-xterm')) showView('home');
  });
  $('#term-clear').addEventListener('click', () => term.clear());
  $('#new-conv').addEventListener('click', newConversation);
  $('#alert-form').addEventListener('submit', submitAlert);
  $('#today-week').addEventListener('click', showWeek);
  mountSeg($('#today-card-pick'));
  $('#today-card-pick').addEventListener('change', (e) => showDayCard(e.target.value));
  $('#al-at').value = localInput(new Date(Date.now() + 10 * 60_000));
  mountPicker($('#al-at'), 'datetime');
  mountSeg($('#al-kind'));
  $('#al-kind').nextElementSibling.classList.add('full');

  document.querySelectorAll('[data-refresh]').forEach((b) => b.addEventListener('click', () => {
    const key = b.dataset.refresh;
    if (key === 'alerts') return loadReminders();
    if (key === 'today') return loadToday();
    if (key === 'lists') return loadLists();
    if (key === 'memory') return loadMemories();
    if (key === 'docs') return loadDocuments();
    if (!BOX[key]) return refreshAll(key); // sections with their own loader and skeleton
    const box = $(BOX[key]);
    box.replaceChildren(box.tagName === 'UL' ? h('li', {}, skeleton()) : skeleton());
    refreshAll(key);
    if (key === 'music') loadDevices();
  }));

  const chatInput = $('#chat-input');
  $('#chat-form').addEventListener('submit', (e) => {
    e.preventDefault();
    const text = chatInput.value.trim();
    if (!text) return;
    chatInput.value = '';
    sendTyped(text);
  });
  $('#talk').addEventListener('click', () => voice.toggle());
  $('#to-byte').addEventListener('click', chooseByte);
  $('#to-lynus').addEventListener('click', chooseLynus);
  $('#lynus-stop').addEventListener('click', stopLynus);
  $('#wake-toggle').addEventListener('click', toggleWake);
  chatInput.addEventListener('input', idleOrListening);
  chatInput.addEventListener('blur', idleOrListening);

  $('#music-search').addEventListener('submit', (e) => {
    e.preventDefault();
    const q = $('#music-q').value.trim();
    if (q) loadResults(() => api.searchMusic(q, $('#music-kind').value), `Nada encontrado para "${q}".`);
  });
  $('#music-playlists').addEventListener('click', () => loadResults(api.playlists, 'Você ainda não tem playlists.'));
  mountSeg($('#music-kind'));
  mountSeg($('#docs-filter'));
  $('#docs-filter').addEventListener('change', renderDocs);
  $('#mem-search').addEventListener('input', renderMemories);
  $('#muse-form').addEventListener('submit', museSend);
  $('#muse-status-btn').addEventListener('click', museStatus);
  document.querySelectorAll('[data-muse]').forEach((b) => b.addEventListener('click', () => {
    const input = $('#muse-task');
    input.value = b.dataset.muse;
    input.focus();
    input.setSelectionRange(input.value.length, input.value.length);
  }));
  $('#music-kind').addEventListener('change', () => { if ($('#music-q').value.trim()) $('#music-search').requestSubmit(); });

  $('#agenda-date').value = localDate();
  mountPicker($('#agenda-date'), 'date');
  mountPicker($('#ev-time'), 'time');
  $('#agenda-date').addEventListener('change', () => loadAgenda());
  $('#day-prev').addEventListener('click', () => shiftDay(-1));
  $('#day-next').addEventListener('click', () => shiftDay(1));
  $('#cal-prev').addEventListener('click', () => shiftMonth(-1));
  $('#cal-next').addEventListener('click', () => shiftMonth(1));
  $('#agenda-today').addEventListener('click', () => {
    $('#agenda-date').value = localDate();
    loadAgenda();
  });
  $('#agenda-new').addEventListener('click', () => $('#ev-title').focus());
  $('#event-form').addEventListener('submit', submitEvent);

  const now = new Date();
  const ym = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`;
  const short = (d) => d.toLocaleDateString('pt-BR', { month: 'short' }).replace('.', '').replace(/^./, (c) => c.toUpperCase());
  const prev = new Date(now.getFullYear(), now.getMonth() - 1, 1);
  const pick = $('#fin-month-pick');
  pick.append(h('option', { value: ym(prev) }, short(prev)), h('option', { value: ym(now) }, short(now)));
  pick.value = ym(now);
  mountSeg(pick);
  $('#finance-month').value = ym(now);
  mountPicker($('#finance-month'), 'month');
  pick.addEventListener('change', () => { $('#finance-month').value = pick.value; loadFinance(); });
  $('#finance-month').addEventListener('change', () => {
    const v = $('#finance-month').value;
    if ([...pick.options].some((o) => o.value === v)) pick.value = v;
    else pick.selectedIndex = -1;
    loadFinance();
  });
  const pop = $('#expense-pop');
  const toggleExpense = (open) => {
    pop.hidden = !open;
    $('#expense-new').setAttribute('aria-expanded', String(open));
    if (open) $('#ex-amount').focus();
  };
  $('#expense-new').addEventListener('click', () => toggleExpense(pop.hidden));
  $('#expense-close').addEventListener('click', () => toggleExpense(false));
  pop.addEventListener('keydown', (e) => { if (e.key === 'Escape') { e.stopPropagation(); toggleExpense(false); $('#expense-new').focus(); } });
  $('#ex-date').value = localDate();
  mountPicker($('#ex-date'), 'date');
  $('#expense-form').addEventListener('submit', submitExpense);
}

function formError(form, fields, message) {
  form.querySelectorAll('input').forEach((i) => i.removeAttribute('aria-invalid'));
  fields.forEach((f) => f.setAttribute('aria-invalid', 'true'));
  $('[data-form-error]', form).textContent = message;
  fields[0]?.focus();
  return Boolean(message);
}

function submitEvent(e) {
  e.preventDefault();
  const form = e.currentTarget;
  const title = $('#ev-title');
  const time = $('#ev-time');
  const dur = $('#ev-dur');
  const bad = [!title.value.trim() && title, !time.value && time, !(Number(dur.value) > 0) && dur].filter(Boolean);
  if (formError(form, bad, bad.length ? 'Preencha título, início e uma duração maior que zero.' : '')) return;
  const date = $('#agenda-date').value;
  runAction('agenda', () => api.createEvent({
    title: title.value.trim(), start: `${date}T${time.value}:00${tzOffset()}`, duration_minutes: Number(dur.value),
  }), () => { title.value = ''; });
}

function submitExpense(e) {
  e.preventDefault();
  const form = e.currentTarget;
  const amount = $('#ex-amount');
  const cat = $('#ex-cat');
  const desc = $('#ex-desc');
  const date = $('#ex-date');
  const cents = parseCents(amount.value);
  const bad = [!(cents > 0) && amount, !cat.value.trim() && cat, !date.value && date, !desc.value.trim() && desc].filter(Boolean);
  if (formError(form, bad, bad.length ? 'Confira o valor (ex.: 54,30), a categoria, a data e a descrição.' : '')) return;
  runAction('finance', () => api.addExpense({
    amount_cents: cents, category: cat.value.trim(), description: desc.value.trim(), date: date.value,
  }), () => { amount.value = ''; desc.value = ''; $('#expense-pop').hidden = true; $('#expense-new').setAttribute('aria-expanded', 'false'); });
}

// ---------------------------------------------------------------- boot

wire();
if (MOCK) document.querySelectorAll('.mock-only').forEach((el) => { el.hidden = false; });
if (signedIn()) {
  $('#app').hidden = false;
  Object.values(BOX).forEach((sel) => $(sel).replaceChildren(skeleton()));
  api.state().then(enter).catch((err) => (err.status === 401
    ? signOut('Sessão expirada. Entre de novo.')
    // offline is not signed out: keep this device's session and let a reload retry
    : showGate(err.status ? err.message : 'Servidor fora do ar. Recarregue quando ele voltar.')));
} else {
  showGate();
}
