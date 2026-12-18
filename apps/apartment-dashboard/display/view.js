import { icon } from '../shared/ui.js';
import { createPages, element, label, link } from './pages.js';

export function createView(root, roster, planUrl = '/plan.svg', widgets) {
  const listeners = new AbortController();
  const { signal } = listeners;
  const pages = createPages(roster, planUrl, signal, widgets);
  const { routes, firstRoom, panel, strip } = pages;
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
  back.dataset.back = '';
  const previous = element('span', '');
  back.append(previous);
  const clock = link('overview', 'clock', 'clock');
  const time = element('time', '');
  const date = element('span', 'date');
  clock.append(time);
  const navigation = element('nav', 'destinations');
  navigation.setAttribute('aria-label', 'Display');
  const rooms = link(firstRoom.path, '', 'home', 'Rooms');
  const devices = link('devices', '', 'list', 'All devices');
  navigation.append(rooms, devices);
  bar.append(back, clock, date, navigation);
  const page = element('div', 'page');
  page.tabIndex = -1;
  const announcement = element('p', 'visually-hidden');
  announcement.setAttribute('role', 'status');
  root.replaceChildren(page, announcement);

  const day = new Intl.DateTimeFormat(undefined, { dateStyle: 'full' });
  const hour = new Intl.DateTimeFormat(undefined, { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' });
  let tick, idle;
  function updateClock() {
    clearTimeout(tick);
    const now = new Date();
    label(time, hour.format(now));
    clock.setAttribute('aria-label', `Return to overview, ${time.textContent}`);
    label(pages.time, time.textContent);
    label(date, day.format(now));
    label(pages.date, date.textContent);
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
    if (!signal.aborted) pages.render(current);
  }
  function remember(focus) {
    const visit = visits[index];
    visit.focus = focus;
    visit.top = root.scrollTop;
    if (current.view === 'plan') {
      visit.panel = panel.scrollTop;
      visit.strip = strip.scrollTop;
    }
  }
  function show(position) {
    const saved = visits[position];
    const switching = current?.view === 'plan' && saved.target.view === 'plan';
    index = position;
    current = saved.target;
    const { view, node, name } = current;
    root.dataset.view = view;
    theme.scheme = view === 'overview' ? 'daylight' : 'atlas';
    pages.select(current);
    widgets?.select(current);
    if (view === 'overview') {
      document.title = originalTitle;
      pages.tools.append(toggle);
      if (widgets) pages.tools.append(widgets.scenarios);
      page.replaceChildren(node);
    } else {
      const parent = visits[index - 1].target;
      const from = parent.view === 'plan' ? 'Rooms' : parent.view === 'device' ? 'Device' : parent.name;
      previous.textContent = from;
      back.setAttribute('aria-label', `Back to ${from}`);
      back.href = '#' + parent.path;
      if (view === 'plan') rooms.href = '#' + current.path;
      navigation.querySelector('[aria-current]')?.removeAttribute('aria-current');
      if (view === 'plan') rooms.setAttribute('aria-current', 'page');
      if (view === 'devices') devices.setAttribute('aria-current', 'page');
      // Browser history can retain titles: don't put household labels there.
      document.title = `${view === 'device' ? 'Device' : view === 'plan' ? 'Rooms' : 'All devices'} · ${originalTitle}`;
      if (!switching) {
        if (widgets) bar.append(widgets.scenarios);
        bar.append(toggle);
        page.replaceChildren(bar, node);
      }
    }
    render();
    root.scrollTop = saved.top ?? 0;
    if (view === 'plan') {
      panel.scrollTop = saved.panel ?? 0;
      strip.scrollTop = saved.strip ?? current.tab.offsetTop - (strip.clientHeight - current.tab.offsetHeight) / 2;
    }
    const focus = saved.focus?.isConnected && !saved.focus.hidden ? saved.focus : switching ? current.tab : page;
    focus.focus({ preventScroll: true });
    label(announcement, view === 'device' ? `${current.group.name} · ${name}` : name);
    activity();
  }
  function reset() {
    widgets?.cancel();
    session = crypto.randomUUID();
    visits.length = 0;
    visits.push({ target: routes.get('overview') });
    rooms.href = '#' + firstRoom.path;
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
  root.addEventListener('click', event => {
    const anchor = event.target.closest('a');
    if (!anchor || event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    if (anchor === back) return history.back();
    if (anchor === clock) return reset();
    const target = routes.get(anchor.hash.slice(1));
    if (target === current) {
      root.scrollTop = panel.scrollTop = 0;
      return;
    }
    const switching = current.view === 'plan' && target.view === 'plan';
    if (!switching) remember(anchor);
    visit(target, switching);
  }, { signal });
  window.addEventListener('popstate', ({ state }) => {
    if (document.hidden || state?.session !== session || !visits[state.index]) return reset();
    remember(document.activeElement);
    show(state.index);
  }, { signal });
  window.addEventListener('keydown', event => {
    if (event.key === 'Escape' && index > 0 && !event.repeat) history.back();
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
