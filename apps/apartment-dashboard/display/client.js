import { snapshots } from '../preview/snapshots.js';
import { subscribe } from './feed.js';
import { createView } from './view.js';

const root = document.querySelector('#stage');
const indicator = document.querySelector('#connection');
const prefix = document.documentElement.hasAttribute('data-preview') ? 'Preview · ' : '';
let model;
let render;
let received = false;

function report(state, label) {
  if (indicator.dataset.state === state) return;
  indicator.dataset.state = state;
  indicator.textContent = prefix + label;
}

function clear() {
  render?.destroy();
  model = render = undefined;
  received = false;
}

report('connecting', 'Connecting…');
subscribe({
  roster(config) {
    clear();
    report('connecting', 'Connecting…');
    render = createView(root, config);
    model = snapshots(config.devices, ({ connected }) => {
      if (!connected) return;
      received = true;
      report('connected', 'Read only');
      render();
    });
  },
  replace(records) {
    model.replace(records);
  },
  lost() {
    model?.disconnect();
    if (received) report('stale', 'Offline · last known');
    else report('empty', 'Offline · no readings');
  },
  denied() {
    clear();
    report('denied', 'Access denied');
  },
  invalid() {
    clear();
    report('invalid', 'Invalid display configuration');
  },
});
