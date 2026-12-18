import { snapshots } from '../shared/snapshots.js';
import { parseRoster } from './feed.js';
import { createView } from './view.js';

const data = document.querySelector('#fixture');
const { roster, plan, readings } = JSON.parse(data.textContent);
data.remove();
const config = parseRoster(roster);
if (!config || !Array.isArray(readings)) throw new Error('Invalid preview');

const indicator = document.querySelector('#connection');
indicator.dataset.state = 'preview';
indicator.textContent = 'Preview · Simulated';
const render = createView(document.querySelector('#stage'), config, plan);
snapshots(config.devices, () => render()).replace(readings);
document.title = 'Display ready';
