import * as T from './three.bundle.min.js';
import { shell } from './shell.js';
import { miniature } from './miniature.js';
import { living, kitchen } from './day-rooms.js';
import { bedroom, office } from './night-rooms.js';

// Local X/Z run across and down a room. Only this layout places the rooms in world space.
const layout = { living: [0, 4, living], bedroom: [0, 0, bedroom], kitchen: [5, 4, kitchen], office: [5, 0, office] };
const startAngle = 0.44;
const startElevation = 0.91;
const { assemble, drum } = miniature(T);
const v = new T.Vector3();

// Share one lighting program, but bind only the fixtures belonging to this room.
// This keeps the light pools off the far side of a shared wall, even in cutaway view.
function roomMaterial(lamps) {
  const material = new T.MeshLambertMaterial();

  material.onBeforeCompile = shader => {
    shader.uniforms.centers = { value: lamps.map(light => light.position) };
    shader.uniforms.radiance = { value: lamps.map(light => light.energy) };
    shader.fragmentShader = `uniform vec3 centers[${lamps.length}];
      uniform vec3 radiance[${lamps.length}];\n${shader.fragmentShader}`.replace('#include <opaque_fragment>', `
      for (int i = 0; i < ${lamps.length}; ++i) {
        vec3 delta = (viewMatrix * vec4(centers[i], 1.)).xyz + vViewPosition;
        float dist = dot(delta, delta);
        float incidence = max(0., dot(normal, normalize(delta)));
        outgoingLight += radiance[i] * (0.06 + diffuseColor.rgb) *
          (0.32 + incidence) * (0.12 + 1.8 / (0.7 + dist));
      }
      // Roll bright surfaces into white gradually when several lights overlap.
      vec3 excess = max(outgoingLight - 0.58, vec3(0.));
      outgoingLight -= excess * excess / (0.42 + excess);
      #include <opaque_fragment>`);
  };

  material.customProgramCacheKey = () => `lamps:${lamps.length}`;

  return material;
}

function buildRoom(id, devices) {
  const [left, back, furnish] = layout[id];
  const group = new T.Group();

  const lamps = devices.filter(device => device.room === id && !device.audio).map(device => ({
    device, position: new T.Vector3(), energy: new T.Color(), shade: new T.MeshBasicMaterial(),
  }));

  const surface = roomMaterial(lamps);

  group.name = id;
  group.position.set(left, 0, back);

  function glow(key, x, y, z, width, height) {
    const lamp = lamps.find(item => item.device.id === key);
    const mesh = new T.Mesh(drum, lamp.shade);

    mesh.scale.set(width, height, width);
    mesh.position.set(x, y, z);
    lamp.position.copy(mesh.position).add(group.position);
    group.add(mesh);
  }

  function decorate(g) {
    shell(g, id);
    furnish(g);

    for (const device of devices) {
      if (device.room !== id || !device.anchor) continue;
      const [x, y, z] = device.anchor;

      if (device.audio) {
        g.cylinder('#343437', x, y, z, 0.21, 0.24);
        g.cylinder('#73716b', x, y + 0.12, z, 0.18, 0.012);
      } else {
        glow(device.id, x, y, z, 0.27, 0.12);
        g.cylinder('#9f7646', x, y + 0.077, z, 0.29, 0.034);
      }
    }
  }

  assemble(group, surface, decorate, glow);

  return { group, lamps, center: new T.Vector3(left + 2.5, 0.86, back + 2) };
}

export function diorama(canvas, devices, markers, selectRoom) {
  const renderer = new T.WebGLRenderer({ canvas, antialias: true, alpha: true });
  const scene = new T.Scene();
  const camera = new T.OrthographicCamera(-1, 1, 1, -1, 0.1, 80);
  const sky = new T.HemisphereLight('#fff5e9', '#b6bbc1');
  const sun = new T.DirectionalLight('#fff0d9');
  const rooms = new Map();
  const center = new T.Vector3(5, 0.85, 4);
  const ray = new T.Raycaster();
  let angle = startAngle;
  let elevation = startElevation;
  let focus = null;
  let frame = 0;
  let drag;

  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = T.PCFShadowMap;
  renderer.shadowMap.autoUpdate = false;
  sun.position.set(11, 15, 9);
  sun.target.position.copy(center);
  sun.castShadow = true;
  sun.shadow.mapSize.set(1536, 1536);
  sun.shadow.normalBias = 0.016;
  sun.shadow.bias = -0.00025;
  Object.assign(sun.shadow.camera, { left: -7, right: 7, top: 7, bottom: -7, near: 1, far: 32 });
  scene.add(sky, sun, sun.target);

  for (const id of Object.keys(layout)) {
    const room = buildRoom(id, devices);

    rooms.set(id, room);
    scene.add(room.group);
  }

  function light(day, preset) {
    sky.intensity = day ? 2.05 : 0.86;
    sun.intensity = day ? 1.58 : 0.86;

    for (const room of rooms.values()) {
      for (const lamp of room.lamps) {
        const { device } = lamp;
        const level = preset ? preset.level / 100 : device.on && device.level != null ? device.level / 100 : 0;

        lamp.energy.set(preset ? preset.colors[device.id] : device.color ?? '#ffffff').multiplyScalar(level * (day ? 0.72 : 1.18));
        lamp.shade.color.copy(lamp.energy).multiplyScalar(1.75).addScalar(day ? 0.52 : 0.2);
      }
    }
  }

  function render(width, height, roomId, yaw, pitch) {
    const target = roomId ? rooms.get(roomId).center : center;
    const w = roomId ? 5.2 : 10.2;
    const d = roomId ? 4.2 : 8.2;
    const c = Math.abs(Math.cos(yaw));
    const s = Math.abs(Math.sin(yaw));
    const tall = (w * s + d * c) * Math.sin(pitch) + 2.9 * Math.cos(pitch);
    const scale = Math.min(width / (w * c + d * s), height / tall) * 0.96;

    for (const [key, room] of rooms) {
      const show = !roomId || key === roomId;

      if (show !== room.group.visible) renderer.shadowMap.needsUpdate = true;
      room.group.visible = show;
    }

    camera.position.setFromSphericalCoords(23, Math.PI / 2 - pitch, yaw).add(target);
    camera.lookAt(target);
    camera.left = -width / (2 * scale);
    camera.right = -camera.left;
    camera.top = height / (2 * scale);
    camera.bottom = -camera.top;
    camera.updateProjectionMatrix();
    renderer.render(scene, camera);
  }

  function draw() {
    frame = 0;
    const { clientWidth: width, clientHeight: height } = canvas;

    if (!width || !height) return;
    const ratio = Math.min(window.devicePixelRatio, 1.5);
    const w = Math.round(width * ratio);
    const h = Math.round(height * ratio);

    if (canvas.width !== w || canvas.height !== h) renderer.setSize(w, h, false);
    render(w, h, focus, angle, elevation);

    for (const [key, element] of markers) {
      const room = rooms.get(key);

      element.hidden = !!focus;
      v.copy(room.center);
      v.y = 1.08;
      v.project(camera);
      element.style.left = `${(1 + v.x) * 50}%`;
      element.style.top = `${(1 - v.y) * 50}%`;
    }
  }

  function schedule() {
    if (!frame) frame = requestAnimationFrame(draw);
  }

  function reset(id = null) {
    angle = startAngle;
    elevation = startElevation;
    focus = id;
    schedule();
  }

  canvas.onpointerdown = event => {
    if (drag || event.button !== 0) return;
    canvas.setPointerCapture(event.pointerId);
    drag = { x: event.clientX, y: event.clientY, angle, elevation, moved: false };
  };

  canvas.onpointermove = event => {
    if (!drag || !canvas.hasPointerCapture(event.pointerId)) return;
    const dx = event.clientX - drag.x;
    const dy = event.clientY - drag.y;

    if (!drag.moved && Math.hypot(dx, dy) < 6) return;

    if (!drag.moved) canvas.dispatchEvent(new Event('orbit'));
    drag.moved = true;
    angle = drag.angle - dx * 0.005;
    elevation = T.MathUtils.clamp(drag.elevation + dy * 0.004, 0.64, 1.49);
    schedule();
  };

  canvas.onlostpointercapture = () => { drag = null; };

  canvas.onpointerup = event => {
    if (!drag || drag.moved || !canvas.hasPointerCapture(event.pointerId)) return;
    const box = canvas.getBoundingClientRect();

    ray.setFromCamera({ x: (event.clientX - box.left) / box.width * 2 - 1, y: 1 - (event.clientY - box.top) / box.height * 2 }, camera);
    const hit = ray.intersectObjects(scene.children.filter(child => child.visible && child.isGroup))[0];

    if (hit) selectRoom(hit.object.parent.name);
  };

  renderer.shadowMap.needsUpdate = true;
  new ResizeObserver(schedule).observe(canvas);

  // Thumbnails share the main WebGL context. Copy each render immediately, never keep a render loop running.
  function thumbnails(items, day) {
    renderer.setSize(460, 320, false);

    for (const { image, room, preset } of items) {
      if (preset) light(day, preset);
      render(460, 320, room, startAngle, startElevation);
      image.getContext('2d').drawImage(canvas, 0, 0);
    }

    if (items[0].preset) light(day);
  }

  return { reset, thumbnails, update(day) { light(day); schedule(); } };
}
