// The only module that talks to the network. Contract: docs/web-api-contract.md.
// `?mock=1` swaps fetch for an in-browser fake that implements the same routes.

import { apiUrl } from './server.js';
import { createSession } from './session.js';

const TOKEN_KEY = 'byte.token';
export const MOCK = new URLSearchParams(location.search).get('mock') === '1';

export class ApiError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

// ?mock=1 keeps the old tab-only token: the fake server has no sessions.
const mockToken = {
  get: () => { try { return sessionStorage.getItem(TOKEN_KEY); } catch { return null; } },
  set: (t) => { try { sessionStorage.setItem(TOKEN_KEY, t); } catch { /* private mode */ } },
  clear: () => { try { sessionStorage.removeItem(TOKEN_KEY); } catch { /* private mode */ } },
};

const session = createSession({ storage: localStorage, post: (path, body, bearer) => send('POST', path, body, bearer) });

// The live access token (WebSockets offer it as a subprotocol). Truthy = signed in.
export const token = MOCK ? mockToken : { get: () => session.access(), clear: () => { session.logout(); } };

export const signedIn = () => (MOCK ? Boolean(mockToken.get()) : session.signedIn());

// Once per device: the master token is used here and never stored.
export async function signIn(master) {
  if (MOCK) return mockToken.set(master);
  const status = await session.login(master);
  if (status !== 200) throw new ApiError(status, status === 401 ? 'Token recusado pelo servidor.' : `Erro ${status}`);
}

async function request(method, path, body) {
  if (!MOCK && !session.access() && session.signedIn()) await session.renew();
  let res = MOCK ? await mockRoute(method, path, body) : await send(method, path, body);
  if (!MOCK && res.status === 401 && await session.renew()) res = await send(method, path, body);
  if (res.status >= 400) {
    // FastAPI validation errors (422) carry a list of {msg}; domain errors carry a string.
    const d = res.json?.detail;
    const detail = typeof d === 'string' ? d : Array.isArray(d) ? d.map((e) => e.msg).join('; ') : null;
    throw new ApiError(res.status, detail || `Erro ${res.status}`);
  }
  return res.json;
}

// Raw bytes (HTML or PDF) with the bearer; renews once on 401 like `request`.
async function fetchBlob(path) {
  if (MOCK) {
    const res = await mockRoute('GET', path);
    if (res.status >= 400) throw new ApiError(res.status, `Erro ${res.status}`);
    return new Blob([res.json.body], { type: res.json.type });
  }
  if (!session.access() && session.signedIn()) await session.renew();
  const get = async () => {
    try {
      return await fetch(apiUrl(path), { headers: { Authorization: `Bearer ${session.access() || ''}` } });
    } catch {
      throw new ApiError(0, 'Sem conexão com o servidor.');
    }
  };
  let res = await get();
  if (res.status === 401 && await session.renew()) res = await get();
  if (!res.ok) throw new ApiError(res.status, `Erro ${res.status}`);
  return res.blob();
}

async function send(method, path, body, bearer = session.access()) {
  const headers = { Authorization: `Bearer ${bearer || ''}` };
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  let res;
  try {
    res = await fetch(apiUrl(path), {
      method, headers, body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, 'Sem conexão com o servidor.');
  }
  const json = await res.json().catch(() => null);
  return { status: res.status, json };
}

// A camera snapshot: raw JPEG behind the bearer header, so never an <img src> URL.
// null = unknown camera or no frame captured yet (404).
async function image(path) {
  if (MOCK) return mockImage(path);
  if (!session.access() && session.signedIn()) await session.renew();
  const get = () => fetch(apiUrl(path), { headers: { Authorization: `Bearer ${session.access() || ''}` } });
  let res;
  try {
    res = await get();
    if (res.status === 401 && await session.renew()) res = await get();
  } catch {
    throw new ApiError(0, 'Sem conexão com o servidor.');
  }
  if (res.status === 404) return null;
  if (!res.ok) throw new ApiError(res.status, `Erro ${res.status}`);
  return res.blob();
}

const q = (params) => '?' + new URLSearchParams(params).toString();
const seg = encodeURIComponent;

export const api = {
  state: () => request('GET', '/state'),
  lights: () => request('GET', '/lights'),
  setLight: (name, change) => request('PATCH', `/lights/${seg(name)}`, change),
  scenes: () => request('GET', '/scenes'),
  runScene: (name) => request('POST', `/scenes/${seg(name)}/run`),
  climates: () => request('GET', '/climate'),
  setClimate: (name, change) => request('PATCH', `/climate/${seg(name)}`, change),
  music: () => request('GET', '/music/state'),
  searchMusic: (query, kind) => request('GET', '/music/search' + q({ q: query, kind })),
  playlists: () => request('GET', '/music/playlists'),
  musicDevices: () => request('GET', '/music/devices'),
  selectMusicDevice: (name) => request('POST', '/music/device', { name }),
  play: (body) => request('POST', '/music/play', body),
  controlMusic: (change) => request('POST', '/music/control', change),
  events: (date) => request('GET', '/agenda' + q({ date })),
  createEvent: (event) => request('POST', '/agenda', event),
  deleteEvent: (id) => request('DELETE', `/agenda/${seg(id)}`),
  expenses: (year, month) => request('GET', '/finance/expenses' + q({ year, month })),
  financeSummary: (year, month) => request('GET', '/finance/summary' + q({ year, month })),
  bills: (year, month) => request('GET', '/finance/bills' + q({ year, month })),
  payBill: (id) => request('POST', `/finance/bills/${seg(id)}/pay`),
  cards: (year, month) => request('GET', '/finance/cards' + q({ year, month })),
  examAlerts: () => request('GET', '/health-exams/alerts'),
  weeklyReport: () => request('GET', '/weekly-report'),
  addExpense: (expense) => request('POST', '/finance/expenses', expense),
  weather: () => request('GET', '/weather'),
  weatherHome: () => request('DELETE', '/weather/display'),
  briefing: () => request('GET', '/briefing'),
  server: () => request('GET', '/server'),
  speaker: () => request('GET', '/speaker'),
  setSpeaker: (volume) => request('POST', '/speaker', { volume }),
  diagnostics: (refresh = false) => request('GET', '/diagnostics' + (refresh ? '?refresh=1' : '')),
  today: () => request('GET', '/today'),
  setTaskStatus: (id, status) => request('POST', `/today/tasks/${seg(id)}/status`, { status }),
  dayCard: (front) => request('GET', '/today/card' + q({ front })),
  reminders: () => request('GET', '/reminders'),
  createReminder: (reminder) => request('POST', '/reminders', reminder),
  cancelReminder: (id) => request('DELETE', `/reminders/${seg(id)}`),
  cameras: () => request('GET', '/cameras'),
  cameraImage: (name) => image(`/cameras/${seg(name)}/latest.jpg`),
  cameraLive: () => request('GET', '/cameras/live'),
  closeCameraLive: () => request('DELETE', '/cameras/live'),
  cameraWebrtc: (name, sdp, quality) => request('POST', `/cameras/${seg(name)}/webrtc`, { sdp, quality }),
  moveCamera: (name, move) => request('POST', `/cameras/${seg(name)}/move`, move),
  stopCamera: (name) => request('POST', `/cameras/${seg(name)}/stop`),
  snapshotCamera: (name) => request('POST', `/cameras/${seg(name)}/snapshot`),
  lists: () => request('GET', '/lists'),
  addToList: (title, items) => request('POST', `/lists/${seg(title)}/items`, { items }),
  checkItem: (title, id) => request('POST', `/lists/${seg(title)}/items/${seg(id)}/done`),
  actions: () => request('GET', '/actions'),
  cancelAction: (id) => request('DELETE', `/actions/${seg(id)}`),
  memories: () => request('GET', '/memories'),
  // 204 has no body: runAction wants an Action
  forgetMemory: async (id) => {
    await request('DELETE', `/memories/${seg(id)}`);
    return { status: 'done', message: 'Esquecido.', pending_confirmation: null };
  },
  documents: () => request('GET', '/documents'),
  // 204 has no body: runAction wants an Action
  deleteDocument: async (id) => {
    await request('DELETE', `/documents/${seg(id)}`);
    return { status: 'done', message: 'Documento apagado.', pending_confirmation: null };
  },
  documentFile: (id, kind) => fetchBlob(`/documents/${seg(id)}/${kind === 'pdf' ? 'pdf' : 'html'}`),
  confirm: (approve) => request('POST', '/confirm', { approve }),
  lynus: () => request('GET', '/lynus'),
  lynusSay: (content) => request('POST', '/lynus/messages', { content }),
  lynusStop: () => request('POST', '/lynus/stop'),
  chat: (content, conversationId, segment) => request('POST', '/messages', {
    content, client: 'panel', ...(conversationId ? { conversation_id: conversationId } : {}),
    ...(segment ? { segment } : {}),
  }),
};

// ---------------------------------------------------------------------------
// Mock adapter. Mirrors the server's rules: one pending action, 60 s expiry,
// any other action drops it, lamp toggle guard, climate refuses changes when off.
// ---------------------------------------------------------------------------

const today = () => new Date().toLocaleDateString('sv-SE');
const ymd = (offsetDays) => {
  const d = new Date(); d.setDate(d.getDate() + offsetDays);
  return d.toLocaleDateString('sv-SE');
};
const monthDay = (d) => {
  const now = new Date();
  return new Date(now.getFullYear(), now.getMonth(), Math.min(d, now.getDate())).toLocaleDateString('sv-SE');
};
const tz = () => {
  const m = -new Date().getTimezoneOffset();
  const s = m >= 0 ? '+' : '-';
  const a = Math.abs(m);
  return `${s}${String(Math.floor(a / 60)).padStart(2, '0')}:${String(a % 60).padStart(2, '0')}`;
};

const inMinutes = (m) => new Date(Date.now() + m * 60_000).toISOString();

const db = {
  lists: [{ title: 'compras', items: [{ id: 'i1', title: 'leite' }] }, { title: 'tarefas', items: [] }],
  lights: [
    { name: 'Sala', power: true, mode: 'white', brightness: 72, color_temperature: 28,
      color: { hue: 0, saturation: 0, brightness: 72 }, timer_seconds: 0, do_not_disturb: false },
    { name: 'Quarto', power: false, mode: 'white', brightness: 40, color_temperature: 10,
      color: { hue: 0, saturation: 0, brightness: 40 }, timer_seconds: 0, do_not_disturb: false },
    { name: 'Escritório', power: true, mode: 'colour', brightness: 64, color_temperature: 50,
      color: { hue: 34, saturation: 82, brightness: 64 }, timer_seconds: 0, do_not_disturb: false },
  ],
  climates: [
    { name: 'Ar do quarto', power: false, mode: 'cool', target_temperature: 23,
      current_temperature: 26.5, fan_speed: 'auto', swing: false, power_save: false,
      display_light: true, has_error: false },
  ],
  music: {
    playing: true, progress_ms: 84_000, duration_ms: 241_000, volume: 38, shuffle: false,
    repeat: 'off', device: 'Echo da sala',
    item: { uri: 'spotify:playlist:7xQm', name: 'Foco noturno', kind: 'playlist', artist: 'Byte' },
  },
  // `?mock=1&devices=0` starts with every Connect device asleep (the empty state).
  devices: new URLSearchParams(location.search).get('devices') === '0' ? [] : [
    { name: 'Echo da sala', active: true, volume: 38 },
    { name: 'BatCaverna', active: false, volume: 64 },
    { name: 'Notebook do Felipe', active: false, volume: null },
  ],
  defaultDevice: 'BatCaverna',
  catalog: [
    { uri: 'spotify:track:4aN1', name: 'Clair de Lune', kind: 'track', artist: 'Claude Debussy' },
    { uri: 'spotify:track:9kLe', name: 'Águas de Março', kind: 'track', artist: 'Elis Regina' },
    { uri: 'spotify:track:2bTr', name: 'Teardrop', kind: 'track', artist: 'Massive Attack' },
    { uri: 'spotify:album:5hZu', name: 'Clube da Esquina', kind: 'album', artist: 'Milton Nascimento' },
    { uri: 'spotify:artist:1mVp', name: 'Tim Maia', kind: 'artist', artist: 'Tim Maia' },
    { uri: 'spotify:playlist:3lof', name: 'Lo-fi para programar', kind: 'playlist', artist: 'Spotify' },
  ],
  playlists: [
    { uri: 'spotify:playlist:7xQm', name: 'Foco noturno', kind: 'playlist', artist: 'Byte' },
    { uri: 'spotify:playlist:0dmn', name: 'Domingo devagar', kind: 'playlist', artist: 'Felipe' },
    { uri: 'spotify:playlist:8trn', name: 'Treino 140 bpm', kind: 'playlist', artist: 'Felipe' },
  ],
  events: [
    { id: 'evt_7f3a', title: 'Dentista, Dra. Lívia Okada', start: `${today()}T09:30:00${tz()}`, duration_minutes: 45 },
    { id: 'evt_b21c', title: 'Revisão do contrato do apartamento', start: `${today()}T14:00:00${tz()}`, duration_minutes: 60 },
    { id: 'evt_c904', title: 'Futsal com o pessoal', start: `${today()}T19:15:00${tz()}`, duration_minutes: 90 },
    { id: 'evt_d55e', title: 'Pagar IPVA', start: `${ymd(1)}T10:00:00${tz()}`, duration_minutes: 15 },
  ],
  bills: [
    { id: 'bill-unimed', description: 'Unimed', amount_cents: 38000, due: ymd(5) },
    { id: 'bill-net', description: 'Internet fibra', amount_cents: 11999, due: ymd(2) },
  ],
  expenses: [
    { amount_cents: 31247, category: 'mercado', description: 'Compra do mês, Pão de Açúcar', date: monthDay(1) },
    { amount_cents: 18690, category: 'contas', description: 'Conta de luz', date: monthDay(2) },
    { amount_cents: 11999, category: 'contas', description: 'Internet fibra', date: monthDay(3) },
    { amount_cents: 5430, category: 'saúde', description: 'Farmácia', date: monthDay(5) },
    { amount_cents: 21864, category: 'transporte', description: 'Gasolina', date: monthDay(6) },
  ],
  // Due ones vanish 20 s after their time, as if the device had played them and acked.
  reminders: [
    { id: 'a1b2c3', text: 'Tomar o remédio', at: inMinutes(1.5), kind: 'lembrete' },
    { id: '9f8e7d', text: 'Tirar a roupa da máquina', at: inMinutes(38), kind: 'lembrete' },
    { id: 'd4e5f6', text: 'Acordar', at: `${ymd(1)}T07:00:00${tz()}`, kind: 'alarme' },
  ],
  tasks: [
    { id: 'page-1', time: '07:30', title: 'Corrida C1', detail: '10 min caminhando', status: 'Planejada' },
    { id: 'page-2', time: '19:00', title: 'Go: Dia 7, contapalavras', detail: '1 teste passando', status: 'Planejada' },
    { id: 'page-3', time: null, title: 'Ler 10 páginas', detail: null, status: 'Mínima' },
  ],
  actions: [
    { id: 'c7d8e9', tool: 'set_light', label: 'desligar luz da sala', at: inMinutes(25), repeat: 'none' },
    { id: 'f0a1b2', tool: 'set_light', label: 'ligar luz do quarto', at: `${ymd(1)}T06:50:00${tz()}`, repeat: 'weekdays' },
  ],
  memories: [
    { id: 'm1a2b3', text: 'prefere o ar em 23', created_at: new Date().toISOString() },
    { id: 'm4c5d6', text: 'academia é segunda, quarta e sexta', created_at: new Date(Date.now() - 864e5).toISOString() },
  ],
  documents: [
    { id: 'a1b2c3d4e5f6', title: 'História do Brasil', status: 'ready', created: new Date().toISOString(), reason: '', has_pdf: true },
    { id: '0123456789ab', title: 'Comparativo de roteadores', status: 'working', created: new Date(Date.now() - 6e4).toISOString(), reason: '', has_pdf: false },
    { id: 'fedcba987654', title: 'Resumo do artigo', status: 'failed', created: new Date(Date.now() - 36e5).toISOString(), reason: 'tempo esgotado', has_pdf: false },
  ],
  // `?mock=1&wx=away` previews another city on the panel; `wx=rain` makes it rain at home.
  wxAway: new URLSearchParams(location.search).get('wx') === 'away',
  pending: null,
  chatPending: null,
  lastToggle: {},
  seq: 100,
  museTasks: [],
};
if (!db.devices.length) Object.assign(db.music, { device: null, playing: false });

const ok = (json) => ({ status: 200, json });
const fail = (status, detail) => ({ status, json: { detail } });
const done = (message) => ok({ status: 'done', message, pending_confirmation: null });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const clone = (x) => JSON.parse(JSON.stringify(x));

const WX = new URLSearchParams(location.search).get('wx');
const HOME = { name: 'Goiânia', region: 'Goiás', country: 'Brasil', label: 'Goiânia, Goiás' };
const AWAY = { name: 'Florianópolis', region: 'Santa Catarina', country: 'Brasil', label: 'Florianópolis, Santa Catarina' };

function mockForecast(place, rain) {
  const now = new Date();
  const pad = (n) => String(n).padStart(2, '0');
  const local = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
  const hours = Array.from({ length: 24 }, (_, i) => {
    const d = new Date(now.getTime() + i * 3600_000);
    const h = d.getHours();
    return {
      time: `${local(d)}T${pad(h)}:00:00${tz()}`,
      temperature: 19 + 8 * Math.sin(((h - 9) / 24) * 2 * Math.PI) + (rain ? -2 : 0),
      rain_chance: rain ? Math.max(0, 85 - i * 6) : (h >= 15 && h <= 19 ? 35 : 5),
      condition: rain && i < 4 ? 'rain' : h >= 15 && h <= 19 ? 'partly_cloudy' : 'clear',
      is_day: h >= 6 && h < 18,
    };
  });
  const conditions = rain ? ['rain', 'storm', 'cloudy', 'partly_cloudy', 'clear', 'drizzle', 'clear'] : ['partly_cloudy', 'clear', 'clear', 'cloudy', 'rain', 'partly_cloudy', 'clear'];
  const days = conditions.map((condition, i) => ({
    day: local(new Date(now.getTime() + i * 86400_000)), condition,
    low: 17 + (i % 3), high: 27 + ((i * 2) % 5), rain_chance: [80, 60, 20, 10, 0, 40, 5][i],
  }));
  const h0 = now.getHours();
  const current = {
    temperature: hours[0].temperature, feels_like: hours[0].temperature + 1, humidity: rain ? 88 : 54,
    wind_kmh: 12, condition: rain ? 'rain' : hours[0].condition, raining: rain, is_day: h0 >= 6 && h0 < 18,
  };
  return { place, current, hours, days };
}

function mockWeather() {
  const home = mockForecast(HOME, WX === 'rain');
  const forecast = db.wxAway ? mockForecast(AWAY, false) : home;
  return ok({ is_home: !db.wxAway, home: HOME, forecast, home_now: home.current, errors: [] });
}

function ask(summary, run) {
  db.pending = { summary, run, expires: Date.now() + 60_000 };
  return ok({ status: 'pending_confirmation', message: summary, pending_confirmation: { summary } });
}
const livePending = () => (db.pending && db.pending.expires > Date.now() ? db.pending : null);

function describeLight(l) {
  return `${l.name}: ${l.power ? 'ligada' : 'desligada'}, brilho ${l.brightness}%`;
}

const MOCK_CAMERAS = ['Sala', 'Garagem', 'Portão'];

// A drawn frame per camera; the last one has no snapshot yet, like a fresh install.
async function mockImage(path) {
  await sleep(300);
  const name = decodeURIComponent(path.split('/')[2]);
  if (name === MOCK_CAMERAS.at(-1) || !MOCK_CAMERAS.includes(name)) return null;
  const c = document.createElement('canvas');
  c.width = 640; c.height = 360;
  const g = c.getContext('2d');
  const sky = g.createLinearGradient(0, 0, 0, 360);
  sky.addColorStop(0, '#1d2b3a'); sky.addColorStop(1, '#0a1018');
  g.fillStyle = sky; g.fillRect(0, 0, 640, 360);
  g.fillStyle = '#2c3a48'; g.fillRect(60, 160, 220, 200); g.fillRect(360, 120, 200, 240);
  g.fillStyle = '#e8e2d0'; g.font = '20px monospace';
  g.fillText(`${name}  ${new Date().toLocaleString('pt-BR')}`, 16, 32);
  return new Promise((resolve) => c.toBlob(resolve, 'image/jpeg', 0.8));
}

async function mockRoute(method, path, body) {
  await sleep(220 + Math.random() * 380);
  const [route, query] = path.split('?');
  const params = new URLSearchParams(query || '');
  const parts = route.split('/').filter(Boolean).map(decodeURIComponent);
  if ((token.get() || '').length < 32) return fail(401, 'Invalid token');
  if (method !== 'GET' && route !== '/confirm' && route !== '/messages') db.pending = null;

  const [head, sub] = parts;
  if (head === 'cameras' && sub === 'live') return method === 'GET' ? ok({ live: null }) : ok(null);
  if (method === 'POST' && head === 'cameras') return ok({ message: `Foto pedida: ${sub}.` });
  if (method === 'GET' && head === 'cameras') return ok({ cameras: MOCK_CAMERAS });
  if (head === 'diagnostics') {
    const items = [
      ['model', 'Modelo (chat e voz)', 'Núcleo', 'ok', 'chat openai, voz openai', ''],
      ['lights', 'Luzes (Tuya)', 'Casa', 'degraded', '1 de 2 lâmpada(s) sem resposta', 'BYTE_TUYA_LIGHTS'],
      ['notion', 'Notion', 'Agenda', 'error', 'credencial recusada (401)', 'BYTE_NOTION_TOKEN, BYTE_NOTION_ROUTINE_PAGE, BYTE_NOTION_TASKS_DB'],
      ['health', 'Saúde', 'Dados', 'error', 'falta BYTE_SAUDE_PASSWORD', 'docs/jarvis/saude.md; BYTE_SAUDE_URL, BYTE_SAUDE_PASSWORD'],
      ['weather', 'Clima (Open-Meteo)', 'Dados', 'ok', '', ''],
      ['finance', 'FinFlow', 'Dados', 'off', 'não configurado', 'docs/jarvis/finflow.md'],
      ['push', 'Notificação no celular (ntfy)', 'Núcleo', 'off', 'não configurado', 'docs/jarvis/ntfy.md; BYTE_NTFY_URL'],
      ['muse', 'Muse (Meta)', 'Núcleo', 'ok', '', ''],
    ].map(([key, label, area, status, reason, hint]) => ({ key, label, area, status, reason, hint }));
    return ok({ checked_at: new Date().toISOString(), ok: false, items });
  }
  if (head === 'speaker') {
    if (method === 'POST') db.speaker = body.volume;
    return method === 'POST'
      ? ok({ status: 'done', message: `Volume do servidor em ${body.volume}%.` })
      : ok({ linked: true, volume: db.speaker ?? 70 });
  }
  if (head === 'server') return ok({ ok: true, summary: 'Servidor ok: 12 containers rodando, disco 41%, memória 63%, backup de hoje 03:30.', problems: [] });
  if (head === 'today') {
    if (sub === 'card') {
      const front = params.get('front');
      if (!['go', 'corrida'].includes(front)) return fail(422, 'front inválido');
      return ok({ front, text: front === 'go' ? 'Dia 7. Contapalavras. Mínimo: um teste passando.' : 'Semana 2. Trote de 1 minuto, caminhada de 2, repita 6 vezes.' });
    }
    if (method === 'POST') {
      const task = db.tasks.find((t) => t.id === parts[2]);
      if (!task) return fail(502, 'Notion indisponível');
      task.status = body.status;
      return { status: 204, json: null };
    }
    const at = (iso) => new Date(iso).toTimeString().slice(0, 5);
    const day = (iso) => iso.startsWith(today());
    const items = [
      ...db.events.filter((e) => day(e.start)).map((e) => ({ time: at(e.start), kind: 'event', title: e.title, detail: `${e.duration_minutes} min`, status: null, id: e.id })),
      ...db.tasks.map((t) => ({ ...t, kind: 'task' })),
      ...db.reminders.filter((r) => day(r.at)).map((r) => ({ time: at(r.at), kind: r.kind === 'alarme' ? 'alarm' : 'reminder', title: r.text, detail: null, status: null, id: r.id })),
      ...db.actions.filter((a) => day(a.at)).map((a) => ({ time: at(a.at), kind: 'action', title: a.label, detail: null, status: null, id: a.id })),
      { time: '18:55', kind: 'alert', title: 'Bloco de Go', detail: null, status: null, id: 'go' },
      { time: null, kind: 'bill', title: 'Conta de luz', detail: 'R$ 186,90', status: 'A pagar', id: 'bill-1' },
    ];
    return ok({ date: today(), items: items.sort((a, b) => (a.time ? 1 : 0) - (b.time ? 1 : 0) || (a.time || '').localeCompare(b.time || '')), unavailable: [] });
  }
  if (head === 'briefing') return ok({ text: 'Bom dia. Hoje é quinta-feira, 4 de dezembro. Nenhum compromisso na agenda.' });
  if (head === 'weather') {
    if (method === 'DELETE') db.wxAway = false;
    return mockWeather();
  }
  if (method === 'GET' && head === 'state') {
    const p = livePending();
    return ok({
      lights: clone(db.lights), climates: clone(db.climates), music: clone(db.music),
      pending_confirmation: p ? { summary: p.summary } : null, errors: [],
    });
  }
  if (head === 'lights') {
    if (method === 'GET') return ok({ lights: clone(db.lights) });
    const light = db.lights.find((l) => l.name === sub);
    if (!light) return fail(422, `luz desconhecida: ${sub}`);
    if ('power' in body) {
      const lastAt = db.lastToggle[light.name] || 0;
      if (Date.now() - lastAt < 5000) {
        return fail(422, 'aguarde alguns segundos antes de ligar ou desligar a mesma luz de novo');
      }
      db.lastToggle[light.name] = Date.now();
      light.power = body.power;
    }
    if ('brightness' in body) { light.brightness = body.brightness; light.mode = 'white'; light.power = true; }
    if ('hue' in body) { light.mode = 'colour'; light.color.hue = body.hue; light.power = true; }
    return done(describeLight(light));
  }
  if (head === 'climate') {
    if (method === 'GET') return ok({ climates: clone(db.climates) });
    const c = db.climates.find((x) => x.name === sub);
    if (!c) return fail(422, `ar-condicionado desconhecido: ${sub}`);
    const apply = () => {
      Object.assign(c, body);
      return `${c.name}: ${c.power ? 'ligado' : 'desligado'}, alvo ${c.target_temperature}°C`;
    };
    if ('power' in body) {
      return ask(`${body.power ? 'Ligar' : 'Desligar'} ${c.name}`, apply);
    }
    if (!c.power) return fail(422, 'o aparelho está desligado: ligue-o antes de ajustar');
    const t = body.target_temperature;
    if (t !== undefined && (t < 18 || t > 30 || (t * 2) % 1 !== 0)) {
      return fail(422, 'temperatura alvo deve ficar entre 18 e 30, de 0,5 em 0,5');
    }
    return done(apply());
  }
  if (head === 'music') {
    const m = db.music;
    if (method === 'GET' && sub === 'state') {
      if (m.playing) m.progress_ms += 4000;
      if (m.progress_ms >= m.duration_ms) nextTrack(m, m.progress_ms - m.duration_ms);
      return ok(clone(m));
    }
    if (method === 'GET' && sub === 'playlists') return ok({ items: clone(db.playlists) });
    if (method === 'GET' && sub === 'devices') return ok({ devices: clone(db.devices), default: db.defaultDevice });
    if (method === 'POST' && sub === 'device') {
      const target = db.devices.find((d) => d.name === body.name);
      if (!target) return fail(422, `Aparelho desconhecido: ${body.name}`);
      db.devices.forEach((d) => { d.active = d === target; });
      m.device = target.name;
      return done(`Reprodução movida para ${target.name}`);
    }
    if (method === 'GET' && sub === 'search') {
      const term = (params.get('q') || '').toLowerCase();
      const kind = params.get('kind') || 'track';
      const items = db.catalog.filter((i) => i.kind === kind &&
        (i.name.toLowerCase().includes(term) || i.artist.toLowerCase().includes(term)));
      return ok({ items: clone(items) });
    }
    if (method === 'POST' && sub === 'play') {
      if (body.uri) {
        const item = [...db.catalog, ...db.playlists].find((i) => i.uri === body.uri);
        if (!item) return fail(422, 'uri desconhecida: busque antes de tocar');
        m.item = clone(item); m.progress_ms = 0; m.duration_ms = 180_000 + (item.name.length * 7919) % 120_000;
      }
      m.playing = true;
      return done(`Tocando ${m.item?.name ?? ''}`.trim());
    }
    if (method === 'POST' && sub === 'control') {
      if ('paused' in body) m.playing = !body.paused;
      if ('volume' in body) m.volume = body.volume;
      if ('shuffle' in body) m.shuffle = body.shuffle;
      if ('repeat' in body) m.repeat = body.repeat;
      if (body.skip) { nextTrack(m, 0, body.skip === 'previous' ? -1 : 1); m.playing = true; }
      return done(m.playing ? 'Reproduzindo' : 'Pausado');
    }
  }
  if (head === 'agenda') {
    if (method === 'GET') {
      const date = params.get('date');
      const events = db.events.filter((e) => e.start.startsWith(date))
        .sort((a, b) => a.start.localeCompare(b.start));
      return ok({ events: clone(events) });
    }
    if (method === 'POST') {
      if (!body.title || !(body.duration_minutes > 0)) return fail(422, 'título e duração são obrigatórios');
      const e = { id: `evt_${(db.seq++).toString(16).padStart(4, '0')}`, ...body };
      db.events.push(e);
      return done(`Evento criado: ${e.title}`);
    }
    if (method === 'DELETE') {
      const e = db.events.find((x) => x.id === sub);
      if (!e) return fail(422, `evento desconhecido: ${sub}`);
      const when = new Date(e.start).toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' });
      return ask(`Apagar o evento "${e.title}" (${when})`, () => {
        db.events = db.events.filter((x) => x.id !== sub);
        return `Evento apagado: ${e.title}`;
      });
    }
  }
  if (head === 'finance' && sub === 'summary') {
    const paid = db.expenses.reduce((t, e) => t + e.amount_cents, 0);
    const owed = db.bills.reduce((t, b) => t + b.amount_cents, 0);
    return ok({ income_cents: 850000, expense_cents: paid + owed, balance_cents: 850000 - paid - owed, pending_count: db.bills.length,
      top: [{ category: 'mercado', cents: 31247 }, { category: 'transporte', cents: 21864 }, { category: 'contas', cents: 30689 }] });
  }
  if (head === 'finance' && sub === 'bills') {
    if (method === 'POST') {
      const bill = db.bills.find((b) => b.id === parts[2]);
      if (!bill) return fail(404, 'Conta não está pendente');
      return ask(`Marcar como paga a conta ${bill.description}`, () => {
        db.bills = db.bills.filter((b) => b.id !== bill.id);
        return `Conta paga: ${bill.description}`;
      });
    }
    return ok({ bills: clone([...db.bills].sort((a, b) => a.due.localeCompare(b.due))) });
  }
  if (head === 'finance' && sub === 'cards') {
    return ok({ cards: [
      { name: 'Nubank', invoice_cents: 120000, due: ymd(6), used_pct: 45.4 },
      { name: 'Itaú', invoice_cents: 0, due: null, used_pct: null },
    ] });
  }
  if (head === 'health-exams') {
    return ok({ items: [
      { name: 'Colesterol LDL', value: 142, unit: 'mg/dL', ref_min: null, ref_max: 130, day: ymd(-20), flag: 'alto' },
      { name: 'Vitamina D', value: 24, unit: 'ng/mL', ref_min: 30, ref_max: 100, day: ymd(-20), flag: 'baixo' },
    ] });
  }
  if (head === 'weekly-report') return ok({ text: 'Semana: 5 de 7 tarefas feitas, sequência de 3 dias em Go, 2 corridas, gastos em R$ 842. Segunda: dentista às 9h30.' });
  if (head === 'finance') {
    if (method === 'GET') {
      const prefix = `${params.get('year')}-${String(params.get('month')).padStart(2, '0')}`;
      const expenses = db.expenses.filter((e) => e.date.startsWith(prefix))
        .sort((a, b) => b.date.localeCompare(a.date));
      return ok({ expenses: clone(expenses), total_cents: expenses.reduce((s, e) => s + e.amount_cents, 0) });
    }
    if (!(body.amount_cents > 0)) return fail(422, 'valor deve ser positivo');
    const brl = (body.amount_cents / 100).toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' });
    return ask(`Registrar ${brl} em ${body.category}: ${body.description}`, () => {
      db.expenses.push({ ...body });
      return `Gasto registrado: ${brl}`;
    });
  }
  if (head === 'reminders') {
    if (method === 'GET') {
      db.reminders = db.reminders.filter((r) => new Date(r.at).getTime() + 20_000 > Date.now());
      return ok({ reminders: clone(db.reminders) });
    }
    if (method === 'DELETE') {
      if (!db.reminders.some((r) => r.id === sub)) return fail(422, `Unknown reminder: '${sub}'`);
      db.reminders = db.reminders.filter((r) => r.id !== sub);
      return done(`${sub} cancelado`);
    }
    if (!['lembrete', 'alarme'].includes(body.kind)) return fail(422, 'kind inválido');
    if (new Date(body.at) <= Date.now()) return fail(422, 'esse horário já passou');
    const r = { id: (db.seq++ * 0x9e3779b1 >>> 0).toString(16).slice(0, 6), ...body };
    db.reminders.push(r);
    return done(`${r.kind} ${r.id} ${new Date(r.at).toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' })}`);
  }
  if (head === 'lists') {
    if (method === 'GET') return ok({ lists: clone(db.lists) });
    const list = db.lists.find((l) => l.title === sub);
    if (!list) return fail(422, 'lista desconhecida');
    if (route.endsWith('/done')) {
      list.items = list.items.filter((i) => i.id !== parts[3]);
      return done(`${list.title}: riscado`);
    }
    for (const t of String(body.items || '').split(/\s*,\s*|\s+e\s+/).filter(Boolean)) {
      list.items.push({ id: `i${db.seq++}`, title: t });
    }
    return done(`${list.title}: +${body.items}`);
  }
  if (head === 'actions') {
    if (method === 'GET') return ok({ actions: clone(db.actions) });
    if (!db.actions.some((a) => a.id === sub)) return fail(422, `Unknown action: '${sub}'`);
    db.actions = db.actions.filter((a) => a.id !== sub);
    return done(`${sub} cancelado`);
  }
  if (head === 'documents') {
    if (method === 'GET' && !sub) return ok({ documents: clone(db.documents) });
    const doc = db.documents.find((d) => d.id === sub);
    if (!doc) return fail(404, 'Unknown document');
    if (method === 'DELETE') {
      if (doc.status === 'working') return fail(409, 'Document is being written');
      db.documents = db.documents.filter((d) => d.id !== sub);
      return ok(null);
    }
    if (parts[2] === 'pdf') return ok({ body: '%PDF-1.4 mock', type: 'application/pdf' });
    return ok({ body: `<html><head><title>${doc.title}</title></head><body><h1>${doc.title}</h1><p>Documento de exemplo.</p></body></html>`, type: 'text/html' });
  }
  if (head === 'memories') {
    if (method === 'GET') return ok({ memories: clone(db.memories) });
    if (!db.memories.some((m) => m.id === sub)) return fail(404, 'Unknown memory');
    db.memories = db.memories.filter((m) => m.id !== sub);
    return ok(null);
  }
  if (head === 'scenes') {
    if (method === 'GET') return ok({ scenes: ['boa noite', 'modo cinema'] });
    return done(`cena ${sub} executada`);
  }
  if (head === 'confirm') {
    const p = livePending();
    db.pending = null;
    if (!body.approve) return ok({ status: 'cancelled', message: 'Cancelado', pending_confirmation: null });
    if (!p) return fail(409, 'nada pendente para confirmar');
    return done(p.run());
  }
  if (head === 'messages') return mockChat(body);
  return fail(404, 'Not found');
}

// Loops through the track catalog, like a playlist on repeat.
function nextTrack(m, carryMs, step = 1) {
  const pool = db.catalog.filter((i) => i.kind === 'track');
  const at = pool.findIndex((i) => i.uri === m.item?.uri);
  const item = pool[(at + step + pool.length) % pool.length];
  m.item = clone(item);
  m.duration_ms = 180_000 + (item.name.length * 7919) % 120_000;
  m.progress_ms = Math.min(carryMs, m.duration_ms - 1);
}

function mockChat({ content, conversation_id: cid, segment }) {
  const text = content.toLowerCase();
  const reply = (msg, pending = null) => ok({
    id: `msg_${db.seq++}`, role: 'assistant', content: msg,
    conversation_id: cid || 'web_mock', pending_confirmation: pending,
  });
  if (segment === 'muse') {
    if (!/\b(como est|status)/.test(text)) {
      db.museTasks.unshift(content.slice(0, 80));
      return reply('Mandei para o Muse. Ele responde em alguns minutos; eu aviso por voz e no celular.');
    }
    if (!db.museTasks.length) return reply('Nenhuma tarefa com o Muse ainda.');
    return reply(db.museTasks.slice(0, 5).map((t) => `• ${t}: aguardando o Muse`).join('\n'));
  }
  const p = db.chatPending;
  db.chatPending = null;
  if (p && /\b(sim|pode|confirmo|confirma|isso)\b/.test(text)) return reply(p.run());
  if (/\b(apag|delet|remov)\w*\b.*\b(evento|compromisso)/.test(text)) {
    const e = db.events.find((x) => x.start.startsWith(today()));
    if (!e) return reply('Não há eventos hoje para apagar.');
    db.chatPending = { run: () => { db.events = db.events.filter((x) => x !== e); return `Pronto, apaguei "${e.title}".`; } };
    return reply(`Posso apagar "${e.title}"? Confirme para eu seguir.`, { summary: `Apagar o evento "${e.title}"` });
  }
  if (/\b(luz|lâmpada|lampada)\b/.test(text)) {
    const on = !/\b(apag|deslig)/.test(text);
    const plain = (x) => x.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '');
    const light = db.lights.find((l) => plain(text).includes(plain(l.name))) || db.lights[0];
    light.power = on;
    return reply(`${on ? 'Acendi' : 'Apaguei'} a luz ${light.name}.`);
  }
  if (/\b(gast|despes)/.test(text)) {
    const total = db.expenses.reduce((s, e) => s + e.amount_cents, 0) / 100;
    return reply(`Neste mês você gastou ${total.toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' })}.`);
  }
  if (/\b(agenda|hoje|compromisso)/.test(text)) {
    const n = db.events.filter((e) => e.start.startsWith(today())).length;
    return reply(`Você tem ${n} compromisso${n === 1 ? '' : 's'} hoje.`);
  }
  return reply('Modo de demonstração: posso acender a luz, falar da agenda, dos gastos ou apagar um evento.');
}
