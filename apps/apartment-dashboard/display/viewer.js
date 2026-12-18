import { snapshots } from '../shared/snapshots.js';
import { subscribe } from './feed.js';
import { createView } from './view.js';

export function start(extend) {
  const root = document.querySelector('#stage');
  const indicator = document.querySelector('#connection');
  const prefix = document.documentElement.hasAttribute('data-preview') ? 'Preview · ' : '';
  let model, render, extension;
  let received = false;
  let lastSnapshot;

  // Local diagnostics only. Never return roster keys, URLs, labels or readings.
  window.displayHealth = () => {
    const visible = !document.hidden;
    const page = visible && root.checkVisibility?.() !== false && root.dataset.view;

    return {
      version: 1,
      route: !visible ? 'hidden' : ['overview', 'plan', 'device', 'devices'].includes(page) ? page : 'none',
      connection: indicator.dataset.state,
      ageSeconds: lastSnapshot === undefined ? null : Math.floor((performance.now() - lastSnapshot) / 1000),
    };
  };

  function report(state, label) {
    if (indicator.dataset.state === state) return;
    indicator.dataset.state = state;
    indicator.textContent = prefix + label;
  }

  function clear() {
    extension?.disconnect();
    render?.destroy();
    model = render = extension = undefined;
    received = false;
    lastSnapshot = undefined;
  }

  report('connecting', 'Connecting…');
  subscribe({
    roster(config) {
      clear();
      report('connecting', 'Connecting…');
      extension = extend?.(config.devices, indicator, () => render());
      render = createView(root, config, undefined, extension?.widgets);
      model = snapshots(config.devices, ({ connected }) => {
        if (!connected) return;
        received = true;
        report('connected', 'Read only');
        extension?.snapshot();
        render();
      });
    },
    replace(records) {
      lastSnapshot = performance.now();
      model.replace(records);
    },
    suspend() {
      clear();
      report('suspended', 'Connecting…');
    },
    lost() {
      model?.disconnect();

      if (received) report('stale', 'Offline · last known');
      else report('empty', 'Offline · no readings');

      if (extension) {
        extension.disconnect();
        render();
      }
    },
    denied() {
      clear();
      report('denied', 'Access denied');
      const signIn = document.createElement('a');
      signIn.href = '/';
      signIn.textContent = 'Pair again';
      indicator.append(' · ', signIn);
    },
    invalid() {
      clear();
      report('invalid', 'Invalid display configuration');
    },
  });
}
