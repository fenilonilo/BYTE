// Byte's face: the iron atom (Fe-56) from atomo-ferro-felipe.html. The electron cloud is the
// Kohn-Sham (LDA) radial density of the 26 electrons, sampled point by point; the nucleus holds
// its 56 nucleons at real scale, each one a bit of "FELIPE" + NUL in ASCII (7 bytes).
// Nothing physical moves with the agent's state: only the camera (a real log zoom from the whole
// atom down to the nucleus), brightness, and how often electron positions are re-measured.
import * as THREE from 'three';
import { OrbitControls } from './vendor/three/OrbitControls.js';
import { DATA } from './atom-data.js';

const COLORS = { '1s': '#ffffff', '2s': '#ffd27a', '2p': '#ffb347', '3s': '#5fe0c8', '3p': '#38b2d6',
  '3d': '#ff5a3c', '4s': '#7f8cff' };
const FM = 1e-3; // fm -> pm
const ATOM = 700, SHELLS = 160, K_SHELL = 14, NUCLEUS = 0.03; // camera distances in pm

// Thinking dives through the shells to the nucleus, reads FELIPE, and climbs back: [pm, seconds].
const DIVE = [[SHELLS, 1.0], [K_SHELL, 1.0], [NUCLEUS, 4.2], [K_SHELL, 0.8], [SHELLS, 0.8]];
const READ_AT = 0.7, BIT_S = 0.055; // reading starts once the camera settles; seconds per bit
const STATES = {
  idle: { dist: ATOM, rotate: 0.35, glow: 1, measure: 0.004 },
  listening: { dist: 420, rotate: 0.6, glow: 1.15, measure: 0.004 },
  thinking: { dist: null, rotate: 1.6, glow: 1.1, measure: 0.004 },
  speaking: { dist: 520, rotate: 0.8, glow: 1.1, measure: 0.004 },
};
const USER_HOLD_MS = 8000; // after a drag or pinch, the owner keeps the camera this long

const R = DATA.r_pm;
const ORBITALS = DATA.orbitals.map((o) => {
  const c = new Float64Array(R.length);
  for (let i = 1; i < R.length; i++) c[i] = c[i - 1] + 0.5 * (o.P[i] + o.P[i - 1]) * (R[i] - R[i - 1]);
  const tot = c[R.length - 1];
  return { ...o, cdf: c.map((v) => v / tot), color: new THREE.Color(COLORS[o.name]) };
});

function sampleR(cdf) {
  const u = Math.random();
  let lo = 0, hi = cdf.length - 1;
  while (hi - lo > 1) { const m = (lo + hi) >> 1; if (cdf[m] < u) lo = m; else hi = m; }
  const t = (u - cdf[lo]) / (cdf[hi] - cdf[lo] || 1);
  return R[lo] + t * (R[hi] - R[lo]);
}

// One measurement: a radius from the orbital's radial density, a direction uniform on the
// sphere (the spherical average, as in the source page). Physics z is screen up.
function measure(pos, i, o) {
  const z = 2 * Math.random() - 1, a = 2 * Math.PI * Math.random(), s = Math.sqrt(1 - z * z);
  const r = sampleR(o.cdf);
  pos[3 * i] = r * s * Math.cos(a); pos[3 * i + 1] = r * z; pos[3 * i + 2] = r * s * Math.sin(a);
}

// All electrons in one draw call. Points are shuffled across orbitals, so re-measuring any
// contiguous slice touches every subshell in proportion to its occupancy.
function buildCloud(perElectron) {
  const owner = [];
  ORBITALS.forEach((o, k) => { for (let i = 0; i < o.occ * perElectron; i++) owner.push(k); });
  for (let i = owner.length - 1; i > 0; i--) {
    const j = (Math.random() * (i + 1)) | 0;
    [owner[i], owner[j]] = [owner[j], owner[i]];
  }
  const n = owner.length, pos = new Float32Array(n * 3), col = new Float32Array(n * 3);
  for (let i = 0; i < n; i++) {
    const o = ORBITALS[owner[i]], k = 0.75 + 0.25 * Math.random();
    measure(pos, i, o);
    col[3 * i] = o.color.r * k; col[3 * i + 1] = o.color.g * k; col[3 * i + 2] = o.color.b * k;
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.BufferAttribute(pos, 3).setUsage(THREE.DynamicDrawUsage));
  g.setAttribute('color', new THREE.BufferAttribute(col, 3));
  return { geometry: g, owner };
}

function glyphTex(ch) {
  const S = 128, c = document.createElement('canvas');
  c.width = c.height = S;
  const g = c.getContext('2d');
  g.textAlign = 'center'; g.textBaseline = 'middle';
  g.font = `bold ${S * 0.86}px Consolas, "Courier New", monospace`;
  g.lineJoin = 'round'; g.lineWidth = S * 0.06; g.strokeStyle = '#000'; g.fillStyle = '#fff';
  g.strokeText(ch, S / 2, S * 0.54); g.fillText(ch, S / 2, S * 0.54);
  return new THREE.CanvasTexture(c);
}

const CODES = [...'FELIPE'].map((ch) => ch.charCodeAt(0)).concat(0);
const BYTES = CODES.map((c) => c.toString(2).padStart(8, '0'));

// Nucleons at their model positions; red = proton site, grey = neutron site. Reading order:
// top to bottom, 8 nucleons per horizontal slab, around the axis within a slab.
function buildNucleus() {
  const N = DATA.nucleus, tex = [glyphTex('0'), glyphTex('1')], group = new THREE.Group(), bits = [];
  const order = N.xyz_fm.map((_, i) => i).sort((i, j) => N.xyz_fm[j][1] - N.xyz_fm[i][1]);
  const angle = (i) => Math.atan2(N.xyz_fm[i][2], N.xyz_fm[i][0]);
  for (let k = 0; k < 7; k++) {
    order.slice(8 * k, 8 * k + 8).sort((i, j) => angle(i) - angle(j)).forEach((idx, j) => {
      const sp = new THREE.Sprite(new THREE.SpriteMaterial({ map: tex[+BYTES[k][j]],
        color: N.proton[idx] ? 0xe0473a : 0x9aa7b8, transparent: true }));
      const [x, y, z] = N.xyz_fm[idx];
      sp.position.set(x * FM, y * FM, z * FM);
      sp.scale.setScalar(2 * N.nucleon_r_fm * FM);
      group.add(sp); bits.push(sp);
    });
  }
  return { group, bits };
}

function makeCaption(host) {
  const el = document.createElement('div');
  el.className = 'atom-caption';
  el.setAttribute('aria-hidden', 'true');
  host.append(el);
  return el;
}

// The decoded bytes so far, while the camera sits in the nucleus.
function captionFor(bitsRead) {
  const done = Math.floor(bitsRead / 8), part = bitsRead % 8;
  const letters = CODES.slice(0, done).map((c) => (c ? String.fromCharCode(c) : '␀')).join('');
  const now = done < 7 ? `<span>${BYTES[done].slice(0, part)}</span>` : '';
  return `<b>${letters}</b>${now}`;
}

const NOOP = { setState() {}, setLevel() {} };

/** Mount the atom on `canvas` (`points` per electron for a small copy). Returns { setState(name), setLevel(0..1) }, like the old orb. */
export function createAtom(canvas, { points } = {}) {
  let renderer;
  try {
    renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true });
  } catch {
    return NOOP; // no WebGL: the panel works without a face
  }
  renderer.setPixelRatio(Math.min(devicePixelRatio || 1, 2));
  renderer.setClearColor(0x000000, 0);
  const motionQuery = matchMedia('(prefers-reduced-motion: reduce)');
  let reduced = motionQuery.matches;

  // ponytail: point count fixed by screen size at mount; fewer points = sparser drawing of the
  // same |psi|^2, never a different density. Tune here if a phone stutters.
  const perElectron = points ?? (Math.min(innerWidth, innerHeight) < 600 ? 2200 : 6000);
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(40, 1, 0.01, 1e5);
  camera.position.set(420, 260, 460).setLength(ATOM);
  const controls = new OrbitControls(camera, canvas);
  Object.assign(controls, { enableDamping: true, enablePan: false, minDistance: 0.004,
    maxDistance: 2000, zoomSpeed: 2.5 });
  let userUntil = 0;
  controls.addEventListener('start', () => { userUntil = Infinity; });
  controls.addEventListener('end', () => { userUntil = performance.now() + USER_HOLD_MS; });

  const cloud = buildCloud(perElectron);
  const baseOpacity = 0.22 * Math.sqrt(6000 / perElectron);
  const material = new THREE.PointsMaterial({ size: 1.3, sizeAttenuation: false, vertexColors: true,
    transparent: true, opacity: baseOpacity, blending: THREE.AdditiveBlending, depthWrite: false });
  scene.add(new THREE.Points(cloud.geometry, material));
  const nucleus = buildNucleus();
  scene.add(nucleus.group);
  const caption = makeCaption(canvas.parentElement);

  let stateName = 'idle', level = 0, levelSmooth = 0, glow = 1, rotate = 0.35;
  let diveStep = 0, diveT = 0, cursor = 0, measureDebt = 0, last = 0, running = false;
  const pos = cloud.geometry.attributes.position;

  function goalDistance(dt) {
    if (stateName !== 'thinking') return STATES[stateName].dist;
    diveT += dt;
    if (diveT > DIVE[diveStep][1]) { diveT = 0; diveStep = (diveStep + 1) % DIVE.length; }
    return DIVE[diveStep][0];
  }

  // Each frame re-measures a slice of electrons: new positions drawn from the same density.
  function remeasure(dt, rate) {
    measureDebt += pos.count * rate * dt;
    const n = Math.min(pos.count, Math.floor(measureDebt));
    if (!n) return;
    measureDebt -= n;
    const end = Math.min(pos.count, cursor + n);
    for (let i = cursor; i < end; i++) measure(pos.array, i, ORBITALS[cloud.owner[i]]);
    pos.clearUpdateRanges();
    pos.addUpdateRange(cursor * 3, (end - cursor) * 3);
    pos.needsUpdate = true;
    cursor = end % pos.count;
  }

  function readNucleus() {
    const reading = stateName === 'thinking' && DIVE[diveStep][0] === NUCLEUS;
    const read = reading ? Math.max(0, Math.floor((diveT - READ_AT) / BIT_S)) : nucleus.bits.length;
    nucleus.bits.forEach((sp, i) => { sp.material.opacity = i < read ? 1 : 0.18; });
    caption.classList.toggle('on', reading);
    if (reading) caption.innerHTML = captionFor(Math.min(read, 56));
  }

  function step(dt) {
    const st = STATES[stateName], now = performance.now();
    levelSmooth += (level - levelSmooth) * Math.min(1, dt * (level > levelSmooth ? 18 : 6));
    glow += (st.glow - glow) * Math.min(1, dt * 3);
    rotate += (st.rotate - rotate) * Math.min(1, dt * 2);
    const goal = goalDistance(dt);
    if (now > userUntil) {
      const d = camera.position.length();
      const k = reduced ? 1 : 1 - Math.exp(-3.5 * dt);
      camera.position.setLength(Math.exp(Math.log(d) + (Math.log(goal) - Math.log(d)) * k));
    }
    controls.autoRotate = !reduced;
    controls.autoRotateSpeed = rotate;
    controls.update();
    const listen = stateName === 'listening' ? levelSmooth * 1.6 : 0;
    material.opacity = baseOpacity * glow * (1 + listen);
    const talk = stateName === 'speaking' ? levelSmooth * 0.5 : 0;
    if (!reduced) remeasure(dt, st.measure + talk);
    readNucleus();
    const d = camera.position.length();
    camera.near = d * 1e-3; camera.far = d * 10 + 2000;
    camera.updateProjectionMatrix();
  }

  function frame(t) {
    const dt = Math.min(0.05, (t - (last || t)) / 1000);
    last = t;
    step(dt);
    renderer.render(scene, camera);
  }

  function start() {
    if (running || document.hidden || !canvas.clientWidth || !canvas.clientHeight) return;
    running = true; last = 0;
    renderer.setAnimationLoop(frame);
  }
  function stop() { running = false; renderer.setAnimationLoop(null); caption.classList.remove('on'); }

  function fit() {
    const W = canvas.clientWidth, H = canvas.clientHeight;
    // A hidden canvas (display:none collapses it to 0x0) gets no frames at all.
    if (!W || !H) return stop();
    renderer.setSize(W, H, false);
    camera.aspect = W / H;
    camera.updateProjectionMatrix();
    start();
  }

  document.addEventListener('visibilitychange', () => (document.hidden ? stop() : start()));
  motionQuery.addEventListener('change', (e) => { reduced = e.matches; });
  new ResizeObserver(fit).observe(canvas);
  fit();

  return {
    setState(name) {
      if (!STATES[name] || name === stateName) return;
      if (name === 'thinking') { diveStep = 0; diveT = 0; }
      stateName = name;
      if (name !== 'speaking' && name !== 'listening') level = 0;
    },
    setLevel(x) { level = Math.max(0, Math.min(1, Number(x) || 0)); },
  };
}
