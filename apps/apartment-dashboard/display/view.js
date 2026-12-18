import { symbol as icon } from './symbols.js';
import { createPages, element, label, link } from './pages.js';

export function createView(root, roster, planUrl = '/plan.svg', widgets) {
  const listeners = new AbortController();
  const { signal } = listeners;
  const pages = createPages(roster, planUrl, signal, widgets, navigate);
  const { routes, directory, card } = pages;
  const theme = document.documentElement.dataset;
  const toggle = element('button', 'theme');
  toggle.dataset.themeToggle = '';
  function setTheme(day) {
    theme.theme = day ? 'day' : 'night';
    toggle.innerHTML = icon(day ? 'moon' : 'sun');
    toggle.setAttribute('aria-label', day ? 'Switch to night' : 'Switch to day');
  }
  setTheme(theme.preference ? theme.preference === 'day' : !matchMedia('(prefers-color-scheme: dark)').matches);
  toggle.onclick = () => {
    setTheme(theme.theme !== 'day');
    theme.preference = theme.theme;
  };

  const bar = element('header', 'bar');
  const back = link('overview', 'back', 'back');
  back.title = 'Back';
  back.setAttribute('aria-label', back.title);
  back.dataset.back = '';
  const clock = link('overview', 'clock', 'clock');
  clock.setAttribute('aria-label', 'Clock');
  clock.title = 'Clock';
  const time = element('time', '');
  clock.append(time);
  const navigation = element('nav', 'destinations');
  navigation.setAttribute('aria-label', 'Display');
  const home = link(directory.path, 'primary', 'home', 'Home');
  const devices = link('devices', 'devices', 'devices');
  devices.title = 'All devices';
  devices.setAttribute('aria-label', devices.title);
  navigation.append(home, devices);
  const utilities = element('div', 'utilities');
  utilities.append(toggle);
  bar.append(back, clock, navigation, utilities);

  if (widgets?.frame) bar.append(widgets.frame);
  const page = element('div', 'page');
  page.tabIndex = -1;
  const announcement = element('p', 'visually-hidden');
  announcement.setAttribute('role', 'status');
  root.replaceChildren(bar, page, announcement);

  const day = new Intl.DateTimeFormat(undefined, { dateStyle: 'full' });
  const hour = new Intl.DateTimeFormat(undefined, { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' });
  let tick, idle;
  function updateClock() {
    clearTimeout(tick);
    const now = new Date();
    label(time, hour.format(now));
    label(pages.time, time.textContent);
    label(pages.date, day.format(now));
    if (!document.hidden) tick = setTimeout(updateClock, 60000 - now.getTime() % 60000);
  }

  // Only opaque route keys enter the URL. Keep scroll offsets and elements in
  // memory per visit, never in browser state; idle invalidates Forward too.
  let session, index, current;
  const visits = [];
  const originalTitle = document.title;
  const originalScroll = history.scrollRestoration;
  history.scrollRestoration = 'manual';
  function activity() {
    clearTimeout(idle);
    if (!document.hidden && visits.length > 1) idle = setTimeout(reset, 90000);
  }
  function render() {
    if (signal.aborted) return;

    if (current.view === 'device') pages.render(visits[index - 1].target);
    pages.render(current);
  }
  function remember(focus) {
    const visit = visits[index];
    visit.focus = focus;
    visit.top = root.scrollTop;

    if (current.view === 'plan') visit.panel = pages.panel.scrollTop;
  }
  function show(position) {
    const saved = visits[position];
    const leavingCard = current?.view === 'device';
    index = position;
    current = saved.target;
    const { view, node, name } = current;
    root.dataset.view = view;
    widgets?.select?.(current);

    if (view === 'device') {
      pages.select(current);
      root.append(card);

      widgets?.moveScenarios?.(card);
      pages.render(current);
      card.showModal();
      card.scrollTop = 0;
      document.title = `Device · ${originalTitle}`;
      label(announcement, `${current.group.name} · ${name}`);
      activity();

      return;
    }

    if (leavingCard) {
      card.close();

      widgets?.moveScenarios?.(null);
      card.remove();
    }

    const overview = view === 'overview';
    theme.scheme = overview ? 'daylight' : 'atlas';
    back.hidden = clock.hidden = overview;

    if (!overview) back.href = '#' + visits[index - 1].target.path;
    navigation.querySelector('[aria-current]')?.removeAttribute('aria-current');

    if (current === directory) home.setAttribute('aria-current', 'page');

    if (view === 'devices') devices.setAttribute('aria-current', 'page');
    // Browser history can retain titles: never put household labels there.
    document.title = overview ? originalTitle : `${view === 'plan' ? 'Home' : 'Devices'} · ${originalTitle}`;

    if (!leavingCard || page.firstElementChild !== node) pages.select(current);

    if (page.firstElementChild !== node) page.replaceChildren(node);
    render();
    root.scrollTop = saved.top ?? 0;

    if (view === 'plan') pages.panel.scrollTop = saved.panel ?? 0;
    const focus = saved.focus?.isConnected && !saved.focus.hidden ? saved.focus : page;
    focus.focus({ preventScroll: true });
    label(announcement, name);
    activity();
  }
  function reset() {
    widgets?.cancel?.();
    session = crypto.randomUUID();
    visits.length = 0;
    visits.push({ target: routes.get('overview') });
    history.replaceState({ session, index: 0 }, '', '#overview');
    show(0);
  }
  function visit(target, replace = false) {
    const next = replace ? index : index + 1;
    visits.length = next;
    visits.push({ target });
    const state = { session, index: next };
    if (replace) history.replaceState(state, '', '#' + target.path);
    else history.pushState(state, '', '#' + target.path);
    show(next);
  }

  function navigate(target, from) {
    if (target === current) {
      root.scrollTop = pages.panel.scrollTop = 0;

      return;
    }

    const switching = current.view === 'plan' && target.view === 'plan' &&
      current !== directory && target !== directory;

    if (!switching) remember(from);
    visit(target, switching);
  }

  card.addEventListener('close', () => {
    if (!card.open && current.view === 'device') history.back();
  }, { signal });
  root.addEventListener('click', event => {
    const anchor = event.target.closest('a');
    if (!anchor || event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    if (anchor === back) return history.back();
    if (anchor === clock) return reset();
    navigate(routes.get(anchor.hash.slice(1)), anchor);
  }, { signal });
  window.addEventListener('popstate', ({ state }) => {
    if (document.hidden || state?.session !== session || !visits[state.index]) return reset();
    remember(document.activeElement);
    show(state.index);
  }, { signal });
  window.addEventListener('keydown', event => {
    if (event.key === 'Escape' && index > 0 && !event.repeat && !document.querySelector('dialog[open]')) {
      history.back();
    }
  }, { signal });
  for (const type of ['keydown', 'pointerdown', 'wheel', 'touchmove']) {
    window.addEventListener(type, activity, { passive: true, signal });
  }
  window.addEventListener('pagehide', reset, { signal });
  window.addEventListener('pageshow', updateClock, { signal });
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) reset();
    updateClock();
  }, { signal });
  render.destroy = () => {
    listeners.abort();
    clearTimeout(idle);
    clearTimeout(tick);
    history.replaceState(null, '', '#overview');
    history.scrollRestoration = originalScroll;
    visits.length = 0;
    document.title = originalTitle;
    root.replaceChildren();
    delete root.dataset.view;
    delete theme.scheme;
  };
  // Only fresh links can open a private page, never a reload or restored tab.
  const initial = !history.state && !document.hidden && routes.get(location.hash.slice(1) || widgets?.start);
  updateClock();
  reset();
  if (initial && initial !== current) {
    if (initial.group) visit(initial.group);
    visit(initial);
  }
  return render;
}
