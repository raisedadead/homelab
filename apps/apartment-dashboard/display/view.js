import { symbol as icon } from './symbols.js';
import { createPages, element, label, link } from './pages.js';

export function createView(root, roster, planUrl = '/plan.svg', widgets) {
  const listeners = new AbortController();
  const { signal } = listeners;
  const pages = createPages(roster, planUrl, signal, widgets, navigate);
  const { routes, directory, card } = pages;
  const theme = document.documentElement.dataset;
  const toggle = element('div', 'theme');
  const indicator = element('span', '');
  const appearance = element('select', '');
  appearance.dataset.themeToggle = '';
  appearance.setAttribute('aria-label', 'Appearance');
  appearance.title = 'Appearance · Auto uses light from 07:00 to 22:00 local time';
  appearance.add(new Option('Light', 'light'));
  appearance.add(new Option('Dark', 'dark'));
  appearance.add(new Option('Auto', 'auto'));
  toggle.append(indicator, appearance);

  const preferenceKey = 'apartment-dashboard.appearance';

  if (!theme.preference) {
    try {
      theme.preference = localStorage.getItem(preferenceKey) ?? 'auto';
    } catch {
      theme.preference = 'auto';
    }
  }

  appearance.value = ['light', 'dark'].includes(theme.preference) ? theme.preference : 'auto';

  function setTheme(now) {
    const hour = now.getHours();
    const day = appearance.value === 'light' || (appearance.value === 'auto' && hour >= 7 && hour < 22);
    const next = day ? 'day' : 'night';

    if (theme.theme !== next || !indicator.firstChild) {
      theme.theme = next;
      indicator.innerHTML = icon(day ? 'sun' : 'moon');
    }
  }

  appearance.onchange = () => {
    theme.preference = appearance.value;
    setTheme(new Date());

    try {
      localStorage.setItem(preferenceKey, appearance.value);
    } catch {
      // Keep the choice for this document even when the browser blocks storage.
    }
  };

  const bar = element('header', 'bar');
  const cardClose = card.querySelector('.close-card');
  const screensaver = link('overview', 'clock', 'screensaver');
  screensaver.title = 'Back to screensaver';
  screensaver.setAttribute('aria-label', screensaver.title);
  const info = element('div', 'bar-info');
  const time = element('time', '');
  const date = element('span', 'date');
  info.append(time, date);
  if (widgets?.weather) info.append(widgets.weather);
  const navigation = element('nav', 'destinations');
  navigation.setAttribute('aria-label', 'Display');
  const home = link(directory.path, 'primary', 'home', 'Home');
  const devices = link('devices', 'devices', 'devices');
  devices.title = 'All devices';
  devices.setAttribute('aria-label', devices.title);
  navigation.append(home, devices);
  const utilities = element('div', 'utilities');
  utilities.append(toggle);
  bar.append(screensaver, info, navigation, utilities);

  if (widgets?.frame) bar.append(widgets.frame);
  const page = element('div', 'page');
  page.tabIndex = -1;
  const announcement = element('p', 'visually-hidden');
  announcement.setAttribute('role', 'status');
  root.replaceChildren(bar, page, announcement);

  let tick, idle;
  function updateClock() {
    clearTimeout(tick);
    const now = new Date();
    setTheme(now);
    // Resolve the local zone afresh after travel or a system time-zone change.
    label(time, now.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }));
    label(date, now.toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' }));
    label(pages.time, time.textContent);
    label(pages.date, now.toLocaleDateString(undefined, { dateStyle: 'full' }));
    if (!document.hidden) tick = setTimeout(updateClock, 60000 - now.getTime() % 60000);
  }

  // Only opaque route keys enter the URL. Keep scroll offsets and elements in
  // memory per visit, never in browser state; idle invalidates Forward too.
  let session, index, current, visiblePage;
  let press, tap;
  let dismissingCard = false;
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
    checkPress();
  }
  function remember(focus) {
    const visit = visits[index];
    visit.focus = focus;
    visit.top = root.scrollTop;

    if (current.view === 'plan') visit.panel = pages.panel.scrollTop;
  }

  function showPage({ target, top, panel }) {
    const { view, node } = target;

    if (visiblePage !== target) {
      visiblePage = target;
      const overview = view === 'overview';
      theme.scheme = overview ? 'daylight' : 'atlas';
      screensaver.hidden = overview;
      info.hidden = overview;
      navigation.querySelector('[aria-current]')?.removeAttribute('aria-current');

      if (target === directory) home.setAttribute('aria-current', 'page');

      if (view === 'devices') devices.setAttribute('aria-current', 'page');
      pages.select(target);

      if (page.firstElementChild !== node) page.replaceChildren(node);
    }

    pages.render(target);
    root.scrollTop = top ?? 0;

    if (view === 'plan') pages.panel.scrollTop = panel ?? 0;
  }
  function show(position) {
    cancelPin();
    const saved = visits[position];
    const leavingCard = current?.view === 'device';
    // Don't take focus from the parent on initial load, reconnect or idle reset.
    const canFocus = self === top || document.hasFocus() || navigator.userActivation?.isActive;
    index = position;
    current = saved.target;
    const { view, name } = current;
    root.dataset.view = view;
    widgets?.select?.(current);

    if (leavingCard) {
      card.close();
      bar.prepend(screensaver);
      widgets?.moveScenarios?.(null);
      card.remove();
    }

    // Browser history can retain titles: never put household labels there.
    if (view === 'device') {
      // Native Back from the screensaver can reopen the card without visiting its room first.
      const parent = visits[index - 1];
      dismissingCard = false;

      if (visiblePage !== parent.target) showPage(parent);
      pages.select(current);
      root.append(card);
      // The bar is inert while the modal is open. Move the one shortcut inside.
      cardClose.before(screensaver);
      widgets?.moveScenarios?.(card);
      pages.render(current);
      card.showModal();
      card.scrollTop = 0;

      if (canFocus) {
        if (card.contains(saved.focus)) saved.focus.focus();
        else if (self !== top) cardClose.focus({ preventScroll: true });
      }
      document.title = `Device · ${originalTitle}`;
      label(announcement, `${current.group.name} · ${name}`);
    } else {
      showPage(saved);
      document.title = view === 'overview' ? originalTitle : `${view === 'plan' ? 'Home' : 'Devices'} · ${originalTitle}`;
      const focus = root.contains(saved.focus) && !saved.focus.hidden ? saved.focus : page;
      if (canFocus) focus.focus({ preventScroll: focus === page || saved.top != null });
      label(announcement, name);
    }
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

  function pinReady(pin) {
    return current.view === 'plan' && pin.isConnected && root.contains(pin) && !pin.hidden &&
      !pin.matches(':disabled, [aria-disabled="true"], [aria-busy="true"]');
  }
  function cancelPin() {
    press = tap = null;
  }
  function checkPress() {
    if (!press) return;
    const { pin, device, revision, on } = press;
    if (!pinReady(pin)) return cancelPin();
    // A state change disarms the hold permanently, but a short tap can still open the card.
    if (device && (device.revision !== revision || device.on !== on)) press.device = null;
  }

  if (widgets?.toggle && roster.plan) {
    const selector = 'button.pin[data-pin]';
    window.addEventListener('pointerdown', event => {
      if (!event.isTrusted) return;
      // A second contact anywhere cancels the first, including outside the map.
      if (press || !event.isPrimary || event.button || event.ctrlKey) return cancelPin();
      const pin = event.target.closest(selector);
      if (!pin || !pinReady(pin)) return cancelPin();

      event.preventDefault(); // Don't move focus on a hold. Touch scrolling remains native.
      pin.setPointerCapture(event.pointerId);
      const { device } = routes.get(`device/${pin.dataset.pin}`);
      press = { pin, down: event, device, revision: device.revision, on: device.on };
      tap = null;
    }, { capture: true, signal });

    function movedTooFar(event) {
      const { down } = press;
      return Math.hypot(event.clientX - down.clientX, event.clientY - down.clientY) > 10;
    }
    function trackPin(event) {
      if (!press || event.pointerId !== press.down.pointerId) return;
      const { pin, down } = press;
      if (!event.isTrusted || !event.isPrimary || movedTooFar(event)) return cancelPin();
      if (event.type === 'pointermove') {
        if (event.buttons !== 1 || event.getCoalescedEvents?.().some(movedTooFar)) cancelPin();
        return;
      }
      if (event.type !== 'pointerup' || event.button || !pin.hasPointerCapture(event.pointerId)) return cancelPin();

      checkPress();
      if (!press) return;
      const { device } = press;
      press = null;
      if (event.timeStamp - down.timeStamp < 500) tap = pin;
      else if (device) widgets.toggle(device);
    }
    for (const type of ['pointermove', 'pointerup', 'pointercancel', 'lostpointercapture']) {
      window.addEventListener(type, trackPin, { signal });
    }
    window.addEventListener('blur', cancelPin, { signal });
    window.addEventListener('scroll', cancelPin, { capture: true, signal });
    root.addEventListener('contextmenu', event => {
      if (press && press.down.pointerType !== 'mouse' && press.pin.contains(event.target)) event.preventDefault();
    }, { signal });
    root.addEventListener('click', event => {
      const pin = event.target.closest(selector);
      if (!pin || event.button) return;
      // Only a short release admits its native pointer click. Keyboard activation stands alone.
      if (!event.isTrusted || ((event.detail || event.pointerType) && tap !== pin) || !pinReady(pin)) {
        event.preventDefault();
        event.stopPropagation();
        return;
      }
      navigate(routes.get(`device/${pin.dataset.pin}`), pin);
    }, { capture: true, signal });
  }

  card.addEventListener('close', () => {
    // A queued close from the screensaver shortcut may arrive alongside Escape after a quick Back.
    // Only the first close of the current card may request a history traversal.
    if (card.open || current.view !== 'device' || dismissingCard) return;
    dismissingCard = true;
    history.back();
  }, { signal });
  root.addEventListener('click', event => {
    const anchor = event.target.closest('a');
    if (!anchor || event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();

    if (anchor === screensaver) widgets?.cancel?.();
    navigate(routes.get(anchor.hash.slice(1)), anchor);
  }, { signal });
  window.addEventListener('popstate', ({ state }) => {
    if (document.hidden || state?.session !== session || !visits[state.index]) return reset();
    remember(document.activeElement);
    show(state.index);
  }, { signal });
  window.addEventListener('keydown', event => {
    if (event.key === 'Escape' && visiblePage === current && current.view !== 'overview' &&
        !event.repeat && !document.querySelector('dialog[open]')) {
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
    if (initial.group) {
      visit(initial.group);
      // A fresh device link has no invoker. Dismiss to its row, scrolling it into view.
      visits[index].focus = initial.row;
    }
    visit(initial);
  }
  return render;
}
