import { element, label } from './pages.js';
import { symbol } from './symbols.js';

const destinations = [
  ['photo', 'Open Frameo', 'Open the photo frame once without changing the Home app.'],
  ['wifi', 'Wi-Fi', 'View networks and connection settings.'],
  ['gear', 'Android settings', 'Open the system settings for the frame.'],
  ['home', 'Home app', 'Choose which app opens when you press Home.'],
  ['clock', 'Switch to Coming soon', 'Use the built-in welcome screen instead of the dashboard at startup.'],
  ['exit', 'Withdraw from Home', 'Remove Home display from the Home app chooser and return to Frameo.'],
];

export function framePreview() {
  const trigger = element('button', 'frame-menu');
  trigger.innerHTML = symbol('frame') + 'Frame';
  trigger.dataset.frameMenu = '';
  trigger.setAttribute('aria-label', 'Frame menu');
  trigger.setAttribute('aria-haspopup', 'dialog');

  const shade = element('div', 'frame-shade');
  const dialog = element('dialog', 'frame-preview');
  const dimAction = symbol('dim') + 'Dim now';
  dialog.setAttribute('closedby', 'any');
  dialog.setAttribute('aria-labelledby', 'frame-title');
  dialog.innerHTML = `
    <header>
      <h1 id="frame-title">Frame preview</h1>
      <button class="close-card" aria-label="Close">${symbol('close')}</button>
    </header>
    <section>
      <div class="frame-level">
        <label for="frame-brightness">Screen brightness</label><span></span>
        <input id="frame-brightness" data-frame-brightness class="light-range" type="range"
          min="1" max="100" value="100" autofocus>
      </div>
      <button data-frame-system>${symbol('settings')}Use system brightness</button>
      <div class="frame-modes">
        <button data-frame-dim>${dimAction}</button>
        <button data-frame-sleep aria-describedby="frame-sleep-note">${symbol('moon')}Sleep</button>
      </div>
      <p id="frame-sleep-note">Tap once to wake the preview dimly.</p>
      <button data-frame-recovery>Device menu ${symbol('next')}</button>
    </section>`;

  dialog.querySelector('header button').onclick = () => dialog.close();
  const controls = dialog.querySelector('section');
  const slider = controls.querySelector('input');
  const value = controls.querySelector('span');
  const dim = controls.querySelector('[data-frame-dim]');
  const recovery = controls.querySelector('[data-frame-recovery]');
  let restoreLevel;

  function brightness(percent) {
    if (slider.valueAsNumber !== percent) slider.value = percent;
    slider.style.setProperty('--fill', `${(percent - 1) / 99 * 100}%`);
    slider.setAttribute('aria-valuetext', `${percent}%`);
    label(value, `${percent}%`);
    shade.style.opacity = (100 - percent) / 100;
  }

  function setNormal(percent) {
    if (restoreLevel != null) dim.innerHTML = dimAction;
    restoreLevel = null;
    brightness(percent);
  }

  function dimNow() {
    if (restoreLevel == null) {
      restoreLevel = slider.valueAsNumber;
      dim.innerHTML = symbol('sun') + 'Normal';
    }
    brightness(Math.min(restoreLevel, 5));
  }

  slider.oninput = () => setNormal(slider.valueAsNumber);
  controls.querySelector('[data-frame-system]').onclick = () => setNormal(100);
  dim.onclick = () => restoreLevel == null ? dimNow() : setNormal(restoreLevel);
  setNormal(100);

  // Keep the dashboard inert through the entire wake gesture, including its click.
  const sleep = element('dialog', 'frame-sleep');
  sleep.setAttribute('aria-label', 'Frame asleep');
  const wake = element('button', '');
  wake.dataset.frameWake = '';
  wake.setAttribute('aria-label', 'Wake screen');
  wake.innerHTML = symbol('power');
  wake.onclick = () => sleep.close();
  sleep.append(wake);
  controls.querySelector('[data-frame-sleep]').onclick = () => {
    dimNow();
    dialog.close();
    sleep.showModal();
  };

  const menu = element('section', 'frame-devices');
  const destination = element('section', '');
  const title = element('h2', '', 'Device menu');
  const name = element('h2', '');
  const description = element('p', '');
  title.tabIndex = name.tabIndex = -1;
  const back = element('button', 'frame-return');
  back.innerHTML = symbol('back') + 'Back';
  const returnToMenu = back.cloneNode(true);
  menu.append(title, element('p', '', 'Simulated only. No device settings will change.'));
  destination.append(name, description, returnToMenu);

  function show(panel, focus) {
    dialog.querySelector('section').replaceWith(panel);
    dialog.scrollTop = 0;
    focus.focus({ preventScroll: focus === title || focus === name });
  }

  for (const [icon, action, detail] of destinations) {
    const button = element('button', '');
    button.innerHTML = symbol(icon);
    button.append(action);
    button.onclick = () => {
      label(name, `Simulated: ${action}`);
      label(description, detail);
      returnToMenu.onclick = () => show(menu, button);
      show(destination, name);
    };

    menu.append(button);
  }

  menu.append(back);
  back.onclick = () => show(controls, recovery);
  recovery.onclick = () => show(menu, title);
  trigger.onclick = () => {
    if (!controls.isConnected) dialog.querySelector('section').replaceWith(controls);
    dialog.scrollTop = 0;
    dialog.showModal();
  };

  if (!('closedBy' in dialog)) {
    const outside = ({ clientX, clientY }) => {
      const box = dialog.getBoundingClientRect();

      return clientX < box.left || clientX > box.right || clientY < box.top || clientY > box.bottom;
    };

    let pressedOutside;
    dialog.onpointerdown = event => { pressedOutside = outside(event); };

    dialog.onclick = event => {
      if (event.target === dialog && pressedOutside && outside(event)) dialog.close();
    };
  }

  function reset() {
    sleep.close();
    dialog.close();
    setNormal(100);
  }

  document.addEventListener('visibilitychange', () => { if (document.hidden) reset(); });
  window.addEventListener('pagehide', reset);
  document.body.append(shade, dialog, sleep);

  return trigger;
}
