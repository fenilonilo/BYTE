// Areas of the panel and the screens inside each, in rail order. Area keys are the `data-view`
// values app.js already uses.

export const AREAS = {
  apps: { label: 'Aplicativos', screens: ['today', 'agenda', 'finance', 'alerts', 'music', 'weather', 'lists', 'docs', 'health', 'muse'] },
  devices: { label: 'Casa', screens: ['lights', 'climate', 'cameras'] },
  memory: { label: 'Memória', screens: ['memory', 'agent', 'term'] },
  settings: { label: 'Ajustes', screens: ['diag', 'settings'] },
};

/** The section element id of each screen. */
export const SCREEN_EL = {
  today: 'sec-today', agenda: 'sec-agenda', finance: 'sec-finance', alerts: 'sec-alerts',
  music: 'sec-music', weather: 'sec-weather', lists: 'sec-lists', docs: 'sec-docs',
  health: 'sec-health', lights: 'sec-lights', climate: 'sec-climate', cameras: 'sec-cameras',
  memory: 'sec-memory', agent: 'sec-agent', term: 'pane-term', diag: 'sec-diag',
  settings: 'sec-settings', muse: 'sec-muse',
};

const BY_EL = Object.fromEntries(Object.entries(SCREEN_EL).map(([s, id]) => [id, s]));

export const areaOf = (screen) => Object.keys(AREAS).find((a) => AREAS[a].screens.includes(screen)) ?? null;

/**
 * The screen a target opens: a section id (`#sec-lights`), or an element inside one, resolved
 * through `sectionId` (the id of the section that contains it). Anything else opens the area's
 * first screen.
 */
export function screenOf(target, area, sectionId) {
  const screen = BY_EL[target?.slice(1)] ?? BY_EL[sectionId];
  return screen && areaOf(screen) === area ? screen : AREAS[area].screens[0];
}
