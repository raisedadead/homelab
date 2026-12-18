import { household, applyLighting } from './demo.js';
import { panel } from './details.js';
import { icon } from '../../shared/ui.js';

// Update the controls without taking keyboard focus or resetting a scrolled device list.
function replace(root, html, preserve) {
  const active = document.activeElement;
  const index = preserve && root.contains(active) ? [...root.querySelectorAll('button,input')].indexOf(active) : -1;
  const scroll = preserve && root.querySelector('.at-devices')?.scrollTop;
  root.innerHTML = html;
  if (index !== -1) root.querySelectorAll('button,input')[index]?.focus({ preventScroll: true });
  if (scroll) root.querySelector('.at-devices').scrollTop = scroll;
}

export function start(render, navigate) {
  const stage = document.querySelector('#stage');
  const dialog = document.querySelector('dialog');
  const feedback = document.querySelector('#feedback');
  const demo = document.querySelector('#demo');
  const stack = [];
  const drafts = new Map();
  let state = household();
  let dismiss;

  function paint(preserve = true, result = '') {
    document.documentElement.dataset.theme = state.day ? 'day' : 'night';
    document.documentElement.toggleAttribute('data-stale', state.offline);
    replace(stage, render(state), preserve);
    if (demo) demo.innerHTML = state.offline ? `${icon('offline')} Offline` : `${icon('settings')} Demo`;
    clearTimeout(dismiss);
    feedback.textContent = state.offline ? 'Offline: last readings' : result;
    if (result && !state.offline) dismiss = setTimeout(() => { feedback.textContent = ''; }, 3500);
  }

  function details(opening, result = '') {
    replace(dialog, panel(state, stack), !opening);
    const form = dialog.querySelector('[data-add]');
    if (form) form.elements.namedItem('item').value = drafts.get(form.dataset.add) || '';
    dialog.querySelector('.result').textContent = result;
    if (!dialog.open) dialog.showModal();
    else if (opening) {
      dialog.scrollTop = 0;
      dialog.querySelector('[autofocus]').focus({ preventScroll: true });
    }
  }

  dialog.addEventListener('close', () => {
    if (dialog.open) return;
    stack.length = 0;
    dialog.replaceChildren();
    paint();
  });

  function scenario(key) {
    switch (key) {
      case 'reset': state = household(); drafts.clear(); break;
      case 'offline': state.offline = !state.offline; break;
      case 'denied': state.denied = !state.denied; break;
      case 'empty': state.events = []; state.reminders = []; state.shopping = []; break;
      case 'long': state.devices[0].name = 'North window reading and drawing table pendant'; break;
      case 'failure': state.failSave = !state.failSave; break;
      case 'loading':
        state.loading = true;
        state.offline = false;
        setTimeout(() => {
          state.loading = false;
          paint(false, 'Connected');
        }, 1500);
        break;
    }
    dialog.close();
  }

  function change(action, value) {
    if (state.offline || state.loading) return;
    let result;
    if (action.scene || action.preset) result = applyLighting(state, action);
    else if (action.list) {
      if (state.failSave) return saveError();
      const item = state[action.list][action.item];
      item.done = !item.done;
    } else {
      const d = state.devices.find(device => device.id === (action.toggle || action.dim || action.color || action.mute));
      if (!d || d.unavailable) return;
      if (action.toggle) d.on = !d.on;
      if (action.mute) d.muted = !d.muted;
      if (action.color) d.color = value;
      if (action.dim) d.level = Number(value);
      if (!d.audio && (action.dim || action.color)) d.on = true;
    }
    if (dialog.open) details(false, result);
    else paint(true, result);
  }

  function saveError() {
    state.failSave = false;
    dialog.querySelector('.result').textContent = 'Not saved. Try again.';
  }

  document.addEventListener('click', event => {
    const button = event.target.closest('button');
    if (!button || button.disabled || button.closest('form, .proto-picker')) return;
    const a = button.dataset;
    if (a.sim) scenario(a.sim);
    else if ('back' in a) {
      stack.pop();
      details(true);
    } else if (a.open || a.inspect || a.device) {
      if (a.inspect) state.room = a.inspect;
      if (!dialog.open) stack.length = 0;
      stack.push({ key: a.open || (a.inspect ? 'inspect' : 'device'), id: a.inspect || a.device });
      details(true);
    } else if ('themeToggle' in a) {
      state.day = !state.day;
      state.time = state.day ? '09:04' : '18:04';
      paint();
    } else if ('enter' in a || 'rest' in a) {
      if (a.enter) state.room = a.enter;
      navigate('enter' in a, state.room);
    } else if (a.room) {
      state.room = a.room;
      paint();
    } else change(a);
  });

  document.addEventListener('input', ({ target }) => {
    if (target.dataset.dim) {
      for (const out of document.querySelectorAll(`[data-level="${target.dataset.dim}"]`)) out.textContent = `${target.value}%`;
    } else if (target.form?.dataset.add) drafts.set(target.form.dataset.add, target.value);
  });
  document.addEventListener('change', ({ target }) => {
    if (target.dataset.dim || target.dataset.color) change(target.dataset, target.value);
  });
  dialog.addEventListener('submit', event => {
    const key = event.target.dataset.add;
    if (!key) return;
    event.preventDefault();
    const name = event.target.elements.namedItem('item').value.trim();
    if (!name || state.offline) return;
    if (state.failSave) return saveError();
    drafts.delete(key);
    state[key].unshift({ name, done: false });
    details(false);
    dialog.querySelector('input').focus();
  });
  return paint;
}
