// Themed replacements for the native date/time/month inputs and <select>s. The native element
// stays in the form as the value holder: the code that reads and writes `.value` is unchanged.

const MONTHS = ['janeiro', 'fevereiro', 'março', 'abril', 'maio', 'junho', 'julho', 'agosto',
  'setembro', 'outubro', 'novembro', 'dezembro'];
const p2 = (n) => String(n).padStart(2, '0');

/** Whole Sunday-first weeks covering the month: 28, 35 or 42 days. */
export function monthCells(year, month0) {
  const first = new Date(year, month0, 1);
  const days = new Date(year, month0 + 1, 0).getDate();
  const count = Math.ceil((first.getDay() + days) / 7) * 7;
  return Array.from({ length: count }, (_, i) => new Date(year, month0, 1 - first.getDay() + i));
}

/** The string the native input of that mode would hold. */
export function formatValue(d, mode) {
  const date = `${d.getFullYear()}-${p2(d.getMonth() + 1)}-${p2(d.getDate())}`;
  const time = `${p2(d.getHours())}:${p2(d.getMinutes())}`;
  if (mode === 'date') return date;
  if (mode === 'time') return time;
  if (mode === 'month') return date.slice(0, 7);
  return `${date}T${time}`;
}

export function parseValue(s, mode) {
  if (!s) return new Date();
  if (mode === 'time') {
    const d = new Date();
    d.setHours(+s.slice(0, 2), +s.slice(3, 5), 0, 0);
    return d;
  }
  const [y, m, day = 1] = s.slice(0, 10).split('-').map(Number);
  const [hh = 0, mm = 0] = mode === 'datetime' ? s.slice(11, 16).split(':').map(Number) : [];
  return new Date(y, m - 1, day, hh, mm);
}

/** Infinite columns hold three copies of their set; keep the scroll inside the middle one. */
export function wrapScroll(top, set) {
  if (!set) return top;
  if (top < set * 0.5) return top + set;
  if (top > set * 1.5) return top - set;
  return top;
}

// ---------------------------------------------------------------- DOM

const ICON = {
  cal: '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="4" width="18" height="17" rx="2"/><path d="M3 9h18M8 2v4M16 2v4"/></svg>',
  clock: '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>',
  prev: '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M15 6l-6 6 6 6"/></svg>',
  next: '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 6l6 6-6 6"/></svg>',
};

function shownText(d, mode) {
  const date = `${p2(d.getDate())}/${p2(d.getMonth() + 1)}/${d.getFullYear()}`;
  const time = `${p2(d.getHours())}:${p2(d.getMinutes())}`;
  if (mode === 'date') return date;
  if (mode === 'time') return time;
  if (mode === 'month') return `${MONTHS[d.getMonth()]} ${d.getFullYear()}`;
  return `${date}  ·  ${time}`;
}

// Writes from code (`el.value = x`, form reset) repaint the replacement.
function watchValue(el, proto, repaint) {
  const desc = Object.getOwnPropertyDescriptor(proto, 'value');
  Object.defineProperty(el, 'value', {
    configurable: true,
    get: () => desc.get.call(el),
    set: (v) => { desc.set.call(el, v); repaint(); },
  });
  el.form?.addEventListener('reset', () => setTimeout(repaint));
  return (v) => desc.set.call(el, v);
}

let globalsWired = false;
function wireGlobals() {
  if (globalsWired) return;
  globalsWired = true;
  const closeAll = () => document.querySelectorAll('.dt.open').forEach((x) => x.classList.remove('open'));
  document.addEventListener('click', (e) => { if (!e.target.closest('.dt')) closeAll(); });
  // Capture phase: an open popover takes Escape before the sheet does.
  document.addEventListener('keydown', (e) => {
    if (e.key !== 'Escape' || !document.querySelector('.dt.open')) return;
    closeAll();
    e.stopImmediatePropagation();
  }, true);
}

function column(kind, max, step, cur) {
  let h = '';
  for (let i = 0; i < max; i += step) h += `<button type="button" data-${kind}="${i}" class="${i === cur ? 't' : ''}">${p2(i)}</button>`;
  return `<div class="col" role="listbox">${h}${h}${h}</div>`;
}

/** Replace a native date/time/month input with the themed picker. */
export function mountPicker(input, mode) {
  wireGlobals();
  const dt = document.createElement('div');
  dt.className = 'dt';
  const field = document.createElement('button');
  field.type = 'button';
  field.className = 'dt-f';
  field.setAttribute('aria-haspopup', 'dialog');
  const label = input.id && document.querySelector(`label[for="${input.id}"]`);
  if (label) field.setAttribute('aria-label', label.textContent.trim());
  field.innerHTML = `<span></span>${mode === 'time' ? ICON.clock : ICON.cal}`;
  const pick = document.createElement('div');
  pick.className = `pick${mode === 'time' ? ' time' : ''}`;
  pick.setAttribute('role', 'dialog');
  dt.append(field, pick);
  input.hidden = true;
  input.after(dt);

  let d = parseValue(input.value, mode);
  let view = new Date(d.getFullYear(), d.getMonth(), 1);

  const paintField = () => {
    const span = field.firstElementChild;
    span.textContent = input.value ? shownText(parseValue(input.value, mode), mode) : 'escolher…';
    span.classList.toggle('muted', !input.value);
  };
  const write = watchValue(input, HTMLInputElement.prototype, () => {
    d = parseValue(input.value, mode);
    view = new Date(d.getFullYear(), d.getMonth(), 1);
    paintField();
    if (dt.classList.contains('open')) render();
  });

  function grid() {
    if (mode === 'time') return '';
    const nav = (title) => `<div class="ph"><b>${title}</b><div>`
      + `<button type="button" class="icon-btn sm" data-nav="-1" aria-label="Anterior">${ICON.prev}</button>`
      + `<button type="button" class="icon-btn sm" data-nav="1" aria-label="Próximo">${ICON.next}</button></div></div>`;
    const foot = '<div class="pf"><button type="button" data-act="clear">Limpar</button><button type="button" data-act="today">Hoje</button></div>';
    if (mode === 'month') {
      const cells = MONTHS.map((name, i) => `<button type="button" data-month="${i}" class="${view.getFullYear() === d.getFullYear() && i === d.getMonth() ? 't' : ''}">${name.slice(0, 3)}</button>`).join('');
      return `<div class="pc">${nav(view.getFullYear())}<div class="mgrid">${cells}</div>${foot}</div>`;
    }
    const wd = 'DSTQQSS'.split('').map((c) => `<span class="wd">${c}</span>`).join('');
    const days = monthCells(view.getFullYear(), view.getMonth()).map((x) => {
      const cls = [x.getMonth() !== view.getMonth() && 'o', x.toDateString() === d.toDateString() && 't'].filter(Boolean).join(' ');
      return `<button type="button" data-day="${formatValue(x, 'date')}" class="${cls}">${x.getDate()}</button>`;
    }).join('');
    return `<div class="pc">${nav(`${MONTHS[view.getMonth()]} ${view.getFullYear()}`)}<div class="cal">${wd}${days}</div>${foot}</div>`;
  }

  function render() {
    const keep = [...pick.querySelectorAll('.col')].map((c) => c.scrollTop);
    const times = mode === 'datetime' || mode === 'time'
      ? `<div class="tc">${column('h', 24, 1, d.getHours())}${column('mi', 60, 5, d.getMinutes())}</div>` : '';
    pick.innerHTML = grid() + times;
    pick.querySelectorAll('.col').forEach((c, i) => {
      if (keep[i] != null) c.scrollTop = keep[i];
      const n = c.children.length / 3;
      c.addEventListener('scroll', () => {
        const top = wrapScroll(c.scrollTop, c.children[n].offsetTop - c.children[0].offsetTop);
        if (top !== c.scrollTop) c.scrollTop = top;
      });
    });
  }

  // The copy of the selected value nearest the middle (or the middle copy when opening).
  function center(smooth) {
    pick.querySelectorAll('.col').forEach((c) => {
      const ts = [...c.querySelectorAll('button.t')];
      const mid = c.scrollTop + c.clientHeight / 2;
      const t = smooth ? ts.sort((a, b) => Math.abs(a.offsetTop - mid) - Math.abs(b.offsetTop - mid))[0] : ts[1];
      if (t) c.scrollTo({ top: t.offsetTop - c.clientHeight / 2 + t.offsetHeight / 2, behavior: smooth ? 'smooth' : 'auto' });
    });
  }

  const commit = () => {
    write(formatValue(d, mode));
    paintField();
    input.dispatchEvent(new Event('input', { bubbles: true }));
    input.dispatchEvent(new Event('change', { bubbles: true }));
  };

  dt.addEventListener('click', (e) => {
    const b = e.target.closest('button');
    if (!b) return;
    if (b === field) {
      const open = !dt.classList.contains('open');
      document.querySelectorAll('.dt.open').forEach((x) => x.classList.remove('open'));
      if (!open) return;
      render();
      const r = dt.getBoundingClientRect();
      dt.classList.toggle('right', r.left + pick.offsetWidth > innerWidth - 24);
      dt.classList.toggle('up', r.bottom + pick.offsetHeight > innerHeight - 24 && r.top > pick.offsetHeight + 24);
      dt.classList.add('open');
      requestAnimationFrame(() => center(false));
      return;
    }
    const { nav, day, month, h, mi, act } = b.dataset;
    if (nav) {
      if (mode === 'month') view.setFullYear(view.getFullYear() + +nav);
      else view.setMonth(view.getMonth() + +nav);
      render();
      return;
    }
    if (act === 'clear') {
      write('');
      paintField();
      input.dispatchEvent(new Event('change', { bubbles: true }));
      dt.classList.remove('open');
      return;
    }
    if (act === 'today') {
      const n = new Date();
      d.setFullYear(n.getFullYear(), n.getMonth(), n.getDate());
    }
    if (day) {
      const x = parseValue(day, 'date');
      d.setFullYear(x.getFullYear(), x.getMonth(), x.getDate());
    }
    if (month != null) d.setFullYear(view.getFullYear(), +month, 1);
    if (h != null) d.setHours(+h);
    if (mi != null) d.setMinutes(+mi);
    view = new Date(d.getFullYear(), d.getMonth(), 1);
    commit();
    render();
    if (h != null || mi != null) center(true);
    // A pure date choice is complete on one click.
    if ((mode === 'date' && (day || act)) || (mode === 'month' && (month != null || act))) dt.classList.remove('open');
  });

  paintField();
}

/** Replace a native <select> with a segmented control. */
export function mountSeg(select) {
  const seg = document.createElement('div');
  seg.className = 'seg';
  seg.setAttribute('role', 'radiogroup');
  const label = select.id && document.querySelector(`label[for="${select.id}"]`);
  if (label) seg.setAttribute('aria-label', label.textContent.trim());
  const ind = document.createElement('span');
  ind.className = 'ind';
  seg.append(ind, ...[...select.options].map((o) => {
    const b = document.createElement('button');
    b.type = 'button';
    b.dataset.value = o.value;
    b.textContent = o.textContent;
    b.setAttribute('role', 'radio');
    return b;
  }));
  select.hidden = true;
  select.after(seg);

  const paint = () => {
    for (const b of seg.querySelectorAll('button')) {
      const on = b.dataset.value === select.value;
      b.classList.toggle('on', on);
      b.setAttribute('aria-checked', String(on));
      if (on && b.offsetWidth) {
        ind.style.opacity = 1;
        ind.style.left = `${b.offsetLeft}px`;
        ind.style.width = `${b.offsetWidth}px`;
      }
    }
  };
  const write = watchValue(select, HTMLSelectElement.prototype, paint);
  seg.addEventListener('click', (e) => {
    const b = e.target.closest('button');
    if (!b || b.dataset.value === select.value) return;
    write(b.dataset.value);
    paint();
    select.dispatchEvent(new Event('change', { bubbles: true }));
  });
  // Hidden screens have no layout: place the indicator once it becomes visible.
  new ResizeObserver(paint).observe(seg);
  paint();
}
