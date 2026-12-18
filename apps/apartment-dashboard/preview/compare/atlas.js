import { icon, text } from '../../shared/ui.js';

// Synthetic plan. Floors, light masks and native hit areas share the 1100 × 640 drawing.
const rooms = {
  kitchen: {
    bounds: [25, 30, 635, 256], label: [226, 156],
    floor: 'M25 30H405V76H660V286H25Z',
    lights: { island: [228, 230, 186], counter: [265, 74, 177] },
  },
  bedroom: {
    bounds: [660, 30, 415, 306], label: [874, 267],
    floor: 'M660 30H1075V336H660Z',
    lights: { left: [746, 83, 143], right: [1000, 83, 143], ceiling: [872, 167, 206] },
  },
  living: {
    bounds: [25, 286, 497, 324], label: [286, 527],
    floor: 'M25 286H660V532H522V610H25Z',
    lights: { pendant: [247, 412, 242], floor: [86, 345, 168], corner: [468, 562, 157] },
  },
  office: {
    bounds: [660, 336, 376, 274], label: [823, 521],
    floor: 'M660 336H1036V610H660Z',
    lights: { task: [737, 377, 152], wall: [1009, 367, 178], shelf: [721, 583, 126] },
  },
};

const finishes = `
  <linearGradient id="at-oak" x2="0" y2="1">
    <stop stop-color="#deb88a"/><stop offset=".5" stop-color="#c19369"/><stop offset="1" stop-color="#a27651"/>
  </linearGradient>
  <linearGradient id="at-fabric" x2=".2" y2="1">
    <stop stop-color="#fff8df"/><stop offset=".17" stop-color="#e6d9c2"/><stop offset=".82" stop-color="#d2c4ad"/><stop offset="1" stop-color="#aa9885"/>
  </linearGradient>
  <linearGradient id="at-sage" x2=".18" y2="1">
    <stop stop-color="#a4b7a8"/><stop offset=".5" stop-color="#7f988c"/><stop offset="1" stop-color="#4b665f"/>
  </linearGradient>
  <linearGradient id="at-walls" x2=".55" y2="1">
    <stop stop-color="var(--wall-top)"/><stop offset="1" stop-color="var(--wall-base)"/>
  </linearGradient>
  <linearGradient id="at-daybeam" x2="1" y2=".45">
    <stop stop-color="#fffce1" stop-opacity=".73"/><stop offset="1" stop-color="#fffce1" stop-opacity="0"/>
  </linearGradient>
  <radialGradient id="at-lamp" cx=".35" cy=".27" r=".8">
    <stop stop-color="#fff8e1"/><stop offset=".8" stop-color="#b8a994"/><stop offset="1" stop-color="#655646"/>
  </radialGradient>
  <pattern id="at-planks" width="176" height="56" patternUnits="userSpaceOnUse">
    <path fill="#c99e72" d="M0 0h176v56H0z"/>
    <path fill="#e5c196" d="M0 0h102v14H0zM60 28h116v14H60z"/>
    <path fill="#dcb286" d="M0 14h176v14H0zM0 42h144v14H0z"/>
    <path fill="none" stroke="#764d32" stroke-opacity=".42" d="M0 0h176M0 14h176M0 28h176M0 42h176M102 0v14M22 14v14M60 28v14M144 42v14"/>
    <path fill="none" stroke="#855129" stroke-width=".7" opacity=".22" d="M7 5q42 4 66 0t69 1M86 10h66M34 20q34-6 104 1M1 24h48M97 33q27-3 74 2M8 36h34M41 47h94M15 52q62-5 102 0"/>
  </pattern>
  <pattern id="at-stone" width="52" height="52" patternUnits="userSpaceOnUse">
    <rect width="52" height="52" fill="#c6c0ad" stroke="#a49d8c" stroke-width="1.6"/>
    <path d="M0 17 23 22 29 19 52 24M12 52 25 41 34 40" fill="none" stroke="#ede6cd" opacity=".38"/>
  </pattern>
  <pattern id="at-weave" width="12" height="12" patternUnits="userSpaceOnUse">
    <path d="m0 2 6 4 6-4M0 8l6 4 6-4" stroke="#f8e7c6" stroke-width="1.4" fill="none" opacity=".32"/>
  </pattern>
  <pattern id="at-books" width="63" height="21" patternUnits="userSpaceOnUse">
    <path fill="#876249" d="M0 0h63v21H0z"/><path fill="#d8a966" d="M1 1h6v18H1zM44 0h5v16h-5z"/>
    <path fill="#d6caaa" d="M8 3h10v17H8zM38 2h4v14h-4zM53 0h6v17h-6z"/>
    <path fill="#59695c" d="M20 1h7v17h-7zM28 0h8v20h-8z"/>
  </pattern>
  <filter id="at-drop" x="-30%" y="-30%" width="170%" height="180%">
    <feDropShadow dx="3" dy="7" stdDeviation="5" flood-color="#23160e" flood-opacity=".55"/>
  </filter>
  <filter id="at-depth" x="-10%" y="-10%" width="125%" height="130%">
    <feDropShadow dx="2" dy="9" stdDeviation="10" flood-color="#100d09" flood-opacity=".52"/>
  </filter>`;

const objects = `
  <path id="at-leaf" d="M0 0Q-17-14-6-37Q12-25 0 0"/>
  <g id="at-plant">
    <circle r="22" fill="#a96d47"/><circle r="18" fill="#58412f"/>
    <g fill="#456047"><use href="#at-leaf"/><use href="#at-leaf" transform="rotate(86)"/><use href="#at-leaf" transform="rotate(184)"/><use href="#at-leaf" transform="rotate(252)"/></g>
    <g fill="#84995f" transform="rotate(49) scale(.89)"><use href="#at-leaf"/><use href="#at-leaf" transform="rotate(81)"/><use href="#at-leaf" transform="rotate(178)"/><use href="#at-leaf" transform="rotate(270)"/></g>
    <path d="M-4-25 0 0 23-6M-18 6 0 0 3 19" fill="none" stroke="#d0c786" stroke-width="1.6"/>
  </g>
  <g id="at-chair">
    <rect x="-22" y="-21" width="44" height="43" rx="14" fill="#815639"/>
    <rect x="-19" y="-18" width="38" height="35" rx="11" fill="url(#at-fabric)"/>
    <path d="M-23 0Q-26 23-8 23H8Q26 23 23 0" fill="none" stroke="#b88455" stroke-width="6" stroke-linecap="round"/>
  </g>
  <g id="at-pillow">
    <path d="M-25-16Q-7-12 25-16Q21 0 25 16Q1 11-25 16Q-22 0-25-16" fill="currentColor" stroke="#59412f" stroke-opacity=".2" stroke-width="2"/>
    <path d="M-20-13Q-17-2-12-1M22 14 14 5M-24 13l9-4" fill="none" stroke="#453423" opacity=".32"/>
  </g>
  <g id="at-mug">
    <path d="M6-3Q16-4 13 2Q11 5 6 3" fill="none" stroke="#eee4c9" stroke-width="3"/>
    <circle r="9" fill="#f4ebd6"/><circle r="6.5" fill="#694637"/>
  </g>
  <g id="at-window">
    <path d="M0-6H100V6H0Z" fill="#8eaaae" stroke="#52605e" stroke-width="2"/>
    <path d="M0-3H100M0 3H100M50-6V6" fill="none" stroke="#eff4e8" stroke-width="2"/>
  </g>
  <g id="at-door">
    <path d="M0 0H74" stroke="var(--wall-top)" stroke-width="5"/>
    <path d="M74 0A74 74 0 0 1 0 74" fill="none" stroke="var(--wall-top)" stroke-opacity=".8" stroke-width="1.5" stroke-dasharray="5 3"/>
  </g>`;

const lounge = `
  <rect x="91" y="332" width="312" height="232" rx="4" fill="#a87652"/>
  <rect x="97" y="338" width="300" height="220" rx="3" fill="url(#at-weave)" stroke="#ebd4a9" stroke-width="3"/>
  <path d="M108 349H386V547H108Z" fill="none" stroke="#e6c595" stroke-width="2"/>
  <g filter="url(#at-drop)">
    <rect x="68" y="295" width="182" height="23" rx="1" fill="url(#at-books)"/>
    <path d="M67 293v25h183v-25M127 294v24M190 294v24" fill="none" stroke="#754b31" stroke-width="4"/>
    <path d="M54 374H155V486H216V572H54Z" fill="#917c64"/>
    <g fill="url(#at-fabric)" stroke="#ae987c" stroke-width="1.4">
      <rect x="57" y="367" width="106" height="202" rx="12"/>
      <rect x="83" y="379" width="76" height="58" rx="9"/><rect x="83" y="437" width="76" height="58" rx="9"/>
      <rect x="83" y="495" width="136" height="68" rx="10"/>
      <rect x="61" y="372" width="26" height="185" rx="9"/>
      <rect x="57" y="366" width="106" height="16" rx="7"/>
    </g>
    <use href="#at-pillow" color="#9e5339" transform="translate(99 399) rotate(61)"/>
    <use href="#at-pillow" color="#637e70" transform="translate(95 525) rotate(-65)"/>
    <g transform="translate(358 357) rotate(36)">
      <rect x="-39" y="-38" width="78" height="78" rx="28" fill="#34514c"/>
      <rect x="-28" y="-26" width="56" height="62" rx="14" fill="url(#at-sage)"/>
      <path d="M-34 18V-8Q-34-33-8-33H8Q34-33 34-8V18" fill="none" stroke="#83a295" stroke-linecap="round" stroke-width="13"/>
    </g>
    <ellipse cx="262" cy="442" rx="60" ry="36" fill="#745037"/>
    <ellipse cx="262" cy="437" rx="60" ry="36" fill="url(#at-oak)" stroke="#f1c899" stroke-width="2"/>
    <g transform="translate(240 437) rotate(-17)"><rect x="-16" y="-21" width="32" height="42" fill="#695046"/><rect x="-12" y="-22" width="31" height="40" fill="#ece0c3"/><path d="M-5-11H13M-5-7H9" stroke="#915340" stroke-width="2"/></g>
    <use href="#at-mug" x="285" y="447"/>
    <rect x="472" y="370" width="42" height="150" rx="3" fill="url(#at-oak)"/>
    <path d="M488 401H501V485H488Z" fill="#4b4641"/><rect x="486" y="378" width="8" height="132" rx="2" fill="#222325"/>
    <path d="M485 380V509" stroke="#8c9593" stroke-width="2"/>
    <use href="#at-plant" transform="translate(379 568) rotate(30) scale(.89)"/>
    <use href="#at-plant" transform="translate(65 336) scale(.61)"/>
    <rect x="544" y="472" width="96" height="44" fill="#8d806c"/><rect x="544" y="472" width="96" height="44" fill="url(#at-weave)"/>
    <rect x="625" y="335" width="26" height="101" rx="3" fill="url(#at-oak)"/>
    <use href="#at-plant" transform="translate(637 354) scale(.45)"/>
  </g>`;

const kitchen = `
  <g filter="url(#at-drop)">
    <path d="M39 40H396V99H100V249H39Z" fill="#ebe6d8" stroke="#bda993" stroke-width="3"/>
    <path d="M44 113H95M44 182H95M116 42V96M320 42V96" stroke="#bfb6a5" stroke-width="2"/>
    <rect x="145" y="49" width="80" height="43" rx="5" fill="#819694" stroke="#bac4be" stroke-width="4"/>
    <path d="M181 51V91" stroke="#d7d9cc" stroke-width="3"/><path d="M184 40v24h6" fill="none" stroke="#faf9ed" stroke-width="5"/>
    <rect x="47" y="118" width="47" height="59" rx="3" fill="#343433"/>
    <g fill="none" stroke="#988d7a" stroke-width="1.7"><circle cx="60" cy="133" r="9"/><circle cx="82" cy="133" r="8"/><circle cx="61" cy="159" r="10"/><circle cx="82" cy="159" r="8"/></g>
    <rect x="327" y="40" width="68" height="65" rx="4" fill="#a1a49b"/><path d="M332 101h59M339 94h41" stroke="#d5d7cd" stroke-width="4"/>
    <use href="#at-plant" transform="translate(69 66) scale(.65)"/>
    <use href="#at-chair" transform="translate(187 196) rotate(180) scale(.82)"/><use href="#at-chair" transform="translate(261 196) rotate(180) scale(.82)"/>
    <rect x="134" y="211" width="183" height="49" rx="4" fill="url(#at-oak)" stroke="#ebc193" stroke-width="2"/>
    <circle cx="284" cy="234" r="18" fill="#eae8d9"/><circle cx="278" cy="229" r="7" fill="#bd6940"/><circle cx="289" cy="235" r="8" fill="#be953e"/><circle cx="280" cy="241" r="6" fill="#87914d"/>
    <use href="#at-mug" x="163" y="233"/>
    <use href="#at-chair" transform="translate(533 105) rotate(180)"/><use href="#at-chair" x="533" y="261"/>
    <use href="#at-chair" transform="translate(466 151) rotate(90)"/><use href="#at-chair" transform="translate(466 215) rotate(90)"/>
    <use href="#at-chair" transform="translate(600 151) rotate(-90)"/><use href="#at-chair" transform="translate(600 215) rotate(-90)"/>
    <rect x="477" y="118" width="112" height="130" rx="32" fill="url(#at-oak)" stroke="#edd1a4" stroke-width="3"/>
    <path d="M523 120h20v126h-20z" fill="#d9c3a1"/>
    <use href="#at-plant" transform="translate(533 183) scale(.59)"/>
    <use href="#at-plant" transform="translate(628 105) scale(.64)"/>
  </g>`;

const bedroom = `
  <rect x="741" y="110" width="264" height="176" rx="5" fill="#738779"/>
  <rect x="751" y="120" width="244" height="156" rx="3" fill="url(#at-weave)" stroke="#ccbea4" stroke-width="3"/>
  <g filter="url(#at-drop)">
    <rect x="671" y="42" width="45" height="166" rx="4" fill="url(#at-oak)"/>
    <path d="M672 96H715M672 152H715M706 81v30M706 138v30" stroke="#795439" stroke-width="2"/>
    <rect x="722" y="55" width="49" height="49" rx="5" fill="url(#at-oak)"/><rect x="976" y="55" width="49" height="49" rx="5" fill="url(#at-oak)"/>
    <rect x="779" y="48" width="190" height="190" rx="9" fill="#836047"/>
    <rect x="784" y="63" width="180" height="170" rx="6" fill="url(#at-fabric)"/>
    <use href="#at-pillow" color="#fff8e7" transform="translate(831 93) scale(1.5 1.35)"/><use href="#at-pillow" color="#fff8e7" transform="translate(916 93) scale(1.5 1.35)"/>
    <path d="M782 119Q827 115 872 120T966 118V222Q966 237 954 237H794Q782 237 782 222Z" fill="url(#at-fabric)"/>
    <path d="M782 132Q827 128 872 133T966 131" fill="none" stroke="#998875" stroke-width="2"/>
    <path d="M778 181Q801 175 853 181T968 183V224Q927 228 857 221T778 224Z" fill="url(#at-sage)"/>
    <path d="M781 187Q801 181 853 187T966 189M781 217Q825 211 857 217T966 220" fill="none" stroke="#ced2b6" stroke-width="2"/>
    <use href="#at-plant" transform="translate(1026 283) scale(1.03)"/>
  </g>`;

const office = `
  <circle cx="829" cy="470" r="103" fill="#887966"/><circle cx="829" cy="470" r="96" fill="url(#at-weave)" stroke="#cebd9f" stroke-width="3"/>
  <g filter="url(#at-drop)">
    <rect x="704" y="349" width="210" height="68" rx="4" fill="url(#at-oak)"/>
    <rect x="795" y="354" width="37" height="26" rx="4" fill="#969c93"/>
    <rect x="763" y="364" width="100" height="9" rx="2" fill="#242727"/>
    <rect x="784" y="391" width="55" height="18" rx="2" fill="#ece7d7"/>
    <path d="M788 396h47M788 401h47M795 406h32" stroke="#8e8879" stroke-dasharray="3 2" stroke-width="2"/>
    <rect x="846" y="391" width="9" height="16" rx="4" fill="#e3dfd4"/>
    <use href="#at-mug" x="886" y="383"/>
    <use href="#at-chair" transform="translate(813 442) rotate(-7) scale(1.3)"/>
    <rect x="952" y="401" width="62" height="171" rx="14" fill="url(#at-sage)"/>
    <rect x="994" y="404" width="20" height="165" rx="8" fill="#475f58"/>
    <use href="#at-pillow" color="#e7b282" transform="translate(977 435) rotate(15) scale(.86)"/>
    <path d="M950 505h62v40h-62z" fill="#d3b794"/><path d="M950 512h62M950 537h62" stroke="#985c46" stroke-width="3"/>
    <use href="#at-plant" transform="translate(976 378) scale(.74)"/>
    <rect x="679" y="577" width="148" height="22" fill="url(#at-books)" stroke="#74543d" stroke-width="3"/>
  </g>`;

const architecture = `
  <g fill="none" stroke-linejoin="miter" stroke-linecap="square" filter="url(#at-depth)">
    <use href="#at-section" y="8" stroke="var(--wall-edge)" stroke-width="17"/>
    <use href="#at-section" stroke="url(#at-walls)" stroke-width="17"/>
    <use href="#at-section" y="-6" stroke="#fff4d7" stroke-opacity=".52" stroke-width="1.5"/>
  </g>
  <use href="#at-window" transform="translate(127 30) scale(1.3 1)"/>
  <use href="#at-window" transform="translate(466 76) scale(1.34 1)"/>
  <use href="#at-window" transform="translate(25 392) rotate(90) scale(1.27 1)"/>
  <use href="#at-window" transform="translate(147 610) scale(2.1 1)"/>
  <use href="#at-window" transform="translate(1075 103) rotate(90) scale(1.4 1)"/>
  <use href="#at-window" transform="translate(848 610) scale(1.12 1)"/>
  <use href="#at-door" transform="translate(660 318) scale(1 -1)"/>
  <use href="#at-door" transform="translate(660 468) scale(1 -1)"/>
  <use href="#at-door" transform="translate(554 532) rotate(-90)"/>`;

const plan = `<defs>
    ${finishes}${objects}
    <path id="at-section" d="M119 30H25V384M25 527V610H139M365 610H522V532H546M636 532H660V610H840M968 610H1036V336H1075V251M1075 95V30H660V76H608M458 76H405V30H265M405 76V159M25 286H246M522 532V366M660 76V236M660 326V386M660 476V532M660 336H1036"/>
    ${Object.entries(rooms).map(([id, room]) => `<clipPath id="at-${id}"><path d="${room.floor}"/></clipPath>`).join('')}
    <path id="at-footprint" d="M25 30H405V76H660V30H1075V336H1036V610H660V532H522V610H25Z"/>
    <clipPath id="at-inside"><use href="#at-footprint"/></clipPath>
  </defs>
  <use href="#at-footprint" fill="url(#at-planks)" filter="url(#at-depth)"/>
  <path fill="url(#at-stone)" d="M25 30H405V286H25Z"/>
  ${lounge}${kitchen}${bedroom}${office}
  <g clip-path="url(#at-inside)">
    <path class="at-sunlight" d="M25 392H46L261 504 244 606H204L25 519ZM145 610 213 461H414L355 610ZM1075 103 915 187V336L1075 243ZM128 30 224 187H340L257 30Z" fill="url(#at-daybeam)"/>
    <use href="#at-footprint" fill="var(--ambient)"/>
  </g>`;

function luminaire(device, [x, y, radius]) {
  const on = device.on && !device.unavailable;
  const color = text(device.color);
  const id = `at-light-${text(device.id)}`;
  return `<g transform="translate(${x} ${y})">
    ${on ? `<radialGradient id="${id}">
      <stop stop-color="${color}"/><stop offset=".38" stop-color="${color}" stop-opacity=".61"/>
      <stop offset="1" stop-color="${color}" stop-opacity="0"/>
    </radialGradient>
    <circle r="${radius}" fill="url(#${id})" class="at-pool" opacity="${.18 + .82 * device.level / 100}"/>` : ''}
    <circle r="${radius > 180 ? 16 : 12}" fill="url(#at-lamp)" stroke="#5e5041" stroke-width="2" opacity="${on ? 1 : .55}"/>
    ${on ? `<circle r="${radius > 180 ? 14 : 10}" fill="${color}"/><circle r="7" fill="#fff9df"/>` : ''}
  </g>`;
}

function marker(room, selected, devices) {
  const [x, y, width, height] = rooms[room.id].bounds;
  const [cx, cy] = rooms[room.id].label;
  let on = 0, missing = 0;
  for (const device of devices) {
    if (device.unavailable) missing++;
    else if (!device.audio && device.on) on++;
  }
  const status = `${on} light${on === 1 ? '' : 's'} on${missing ? `, ${missing} unavailable` : ''}`;
  return `<button data-room="${room.id}" aria-pressed="${selected}" aria-controls="at-controls"
    aria-label="${text(room.name)}, ${status}"
    style="--x:${x / 11}%;--y:${y / 6.4}%;--w:${width / 11}%;--h:${height / 6.4}%;--cx:${(cx - x) / width * 100}%;--cy:${(cy - y) / height * 100}%">
    <span class="at-pin">${selected ? icon('check') : ''}${text(room.name)}<span class="at-on">${icon('bulb')}${on}</span>${missing ? icon('alert') : ''}</span>
  </button>`;
}

function drawing(s, byRoom) {
  let pools = '', controls = '';
  for (const room of s.rooms) {
    const devices = byRoom[room.id];
    const layout = rooms[room.id];
    pools += `<g clip-path="url(#at-${room.id})">`;
    for (const device of devices) {
      if (!device.audio) pools += luminaire(device, layout.lights[device.id]);
    }
    pools += '</g>';
    controls += marker(room, room.id === s.room, devices);
  }
  return `<div class="at-map" role="group" aria-label="Select a room on the floor plan">
    <div class="at-drawing">
      <svg class="at-plan" viewBox="0 0 1100 640" aria-hidden="true">
        ${plan}${pools}${architecture}
        <path d="${rooms[s.room].floor}" class="at-selected"/>
      </svg>
      ${controls}
    </div>
  </div>`;
}

function control(device, offline) {
  const { audio, on, unavailable } = device;
  const name = text(device.name);
  const id = text(device.id);
  const disabled = offline || unavailable ? 'disabled' : '';
  const action = audio ? (on ? 'Pause' : 'Play') : (on ? 'Turn off' : 'Turn on');
  const state = unavailable ? 'Unavailable' : audio ? (device.muted ? 'Muted' : on ? 'Playing' : 'Paused') : on ? '' : 'Off';
  return `<li class="at-device">
    <div class="at-adjust">
      <button data-device="${id}" aria-label="${name} details${state ? `, ${state}` : ''}">
        ${icon(device.icon)}<span>${name}</span>${icon('next')}
        ${state ? `<span class="at-state">${state}</span>` : `<span class="at-level" data-level="${id}">${device.level}%</span>`}
      </button>
      ${!audio ? `<input type="range" min="1" max="100" value="${device.level}" data-dim="${id}" aria-label="${name} brightness" ${disabled} ${on && !unavailable ? '' : 'hidden'}>` : ''}
    </div>
    <button data-toggle="${id}" class="${on && !unavailable ? 'at-powered' : ''}" aria-label="${action} ${name}" ${disabled}>
      ${icon(unavailable ? 'alert' : audio ? (on ? 'pause' : 'play') : 'power')}
    </button>
  </li>`;
}

function actions(items, attr, context, offline) {
  return items.map(item => `<button data-${attr}="${text(item.id)}" aria-label="${text(item.name)}, ${text(context)}" ${offline ? 'disabled' : ''}>
    ${icon(item.icon)}<span>${text(item.name)}</span>
  </button>`).join('');
}

function shortcut(dialog, glyph, name, items) {
  const count = items?.reduce((n, item) => item.done ? n : n + 1, 0);
  return `<button data-open="${dialog}">${icon(glyph)}<span>${name}</span>${count ? `<span class="at-count">${count}</span>` : ''}</button>`;
}

export function render(s, display = false) {
  const room = s.rooms.find(item => item.id === s.room);
  const byRoom = Object.fromEntries(s.rooms.map(item => [item.id, []]));
  for (const device of s.devices) byRoom[device.room].push(device);
  return `<div class="atlas">
    <header class="at-header">
      <div class="at-today">
        ${display ? `<button data-rest aria-label="Return to overview">${icon('back')}<time data-clock>${text(s.time)}</time></button>` : `<time data-clock>${text(s.time)}</time>`}
        <button data-open="calendar" aria-label="Calendar, ${text(s.date)}">${icon('calendar')}${text(s.date)}</button>
        <button data-open="weather" aria-label="Weather, ${text(s.weather.temp)}°, ${text(s.weather.condition)}">
          ${icon('cloud')}<span>${text(s.weather.temp)}°</span><span class="at-condition">${text(s.weather.condition)}</span>
        </button>
      </div>
      <div class="at-tools">
        ${shortcut('shopping', 'bag', 'Shopping', s.shopping)}
        ${shortcut('reminders', 'reminder', 'Reminders', s.reminders)}
        ${shortcut('camera', 'camera', 'Camera')}
        ${shortcut('rooms', 'home', 'Rooms')}
      </div>
      <button data-theme-toggle aria-label="Switch to ${s.day ? 'night' : 'day'} mode">${icon(s.day ? 'moon' : 'sun')}</button>
    </header>
    ${drawing(s, byRoom)}
    <section class="at-room" id="at-controls" aria-labelledby="at-title">
      <div class="at-heading">
        <h1 id="at-title" tabindex="-1">${text(room.name)}</h1>
        <button data-inspect="${room.id}" aria-label="${text(room.name)} details">${icon('more')}</button>
      </div>
      <div class="at-presets" role="group" aria-label="${text(room.name)} presets">
        ${actions(s.presets, 'preset', room.name, s.offline)}
      </div>
      <ul role="list" class="at-devices">${byRoom[s.room].map(device => control(device, s.offline)).join('')}</ul>
    </section>
    <section class="at-scenes" aria-labelledby="at-scene-title">
      <h2 id="at-scene-title"><button data-open="scenes">Whole-home scenes${icon('next')}</button></h2>
      ${actions(s.scenes, 'scene', 'whole home', s.offline)}
    </section>
  </div>`;
}
