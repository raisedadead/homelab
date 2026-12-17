import * as T from '../output/preview/three.bundle.min.js';
import { miniature } from './miniature.js';
import { architecture, furnish } from './interiors.js';

// The drawing and area mappings come only from the private standalone build.
export function illustratedModel(canvas, plan, markers, onTap) {
  const renderer = new T.WebGLRenderer({ canvas, antialias: true, alpha: true });
  const scene = new T.Scene();
  const model = new T.Group();
  const { assemble } = miniature(T);
  const paint = new T.MeshLambertMaterial();
  const spaces = new Map();
  const floor = new T.Plane(new T.Vector3(0, 1, 0), 0);

  for (const space of plan.spaces) {
    const group = new T.Group();

    assemble(group, paint, g => furnish(g, space));
    model.add(group);
    spaces.set(space, group);
  }

  const shell = new T.Group();

  assemble(shell, paint, g => architecture(g, plan));
  model.add(shell);

  function roomAt(x, z) {
    return plan.spaces.find(({ rect: [left, top, right, bottom] }) =>
      left <= x && x <= right && top <= z && z <= bottom);
  }

  function framing(group) {
    const box = new T.Box3().setFromObject(group);

    return { center: box.getCenter(new T.Vector3()), span: box.getSize(new T.Vector3()) };
  }

  const overview = framing(model);
  const { center, span } = overview;
  const framingBySpace = new Map();

  for (const [space, group] of spaces) framingBySpace.set(space, framing(group));

  const radius = span.length() * 0.54;
  const camera = new T.OrthographicCamera(-1, 1, 1, -1, 0.01, radius * 4);
  const sky = new T.HemisphereLight('#fff6e9', '#c2bcc2');
  const sun = new T.DirectionalLight('#ffebce');
  const lights = new Map();
  const ray = new T.Raycaster();
  const v = new T.Vector3();
  let pins = new Map();
  let frame = 0;
  let drag;
  let angle;
  let elevation;

  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = T.PCFShadowMap;
  sun.position.set(0.56, 1, 0.36).setLength(radius * 2).add(center);
  sun.target.position.copy(center);
  sun.castShadow = true;
  sun.shadow.autoUpdate = false;
  sun.shadow.needsUpdate = true;
  sun.shadow.mapSize.set(1536, 1536);
  sun.shadow.radius = 3;
  sun.shadow.normalBias = 0.012;
  sun.shadow.bias = -0.00025;
  Object.assign(sun.shadow.camera, { left: -radius, right: radius, top: radius, bottom: -radius, near: 0.01, far: radius * 4 });
  sun.shadow.camera.updateProjectionMatrix();
  scene.add(model, sky, sun, sun.target);

  function render(view, width, height, yaw, pitch) {
    const { center: target, span: size } = view;
    const c = Math.abs(Math.cos(yaw));
    const s = Math.abs(Math.sin(yaw));
    const tall = (size.x * s + size.z * c) * Math.sin(pitch) + size.y * Math.cos(pitch);
    const scale = Math.min(width / (size.x * c + size.z * s), height / tall) * 0.96;

    camera.position.setFromSphericalCoords(radius * 2, Math.PI / 2 - pitch, yaw).add(target);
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
    render(overview, w, h, angle, elevation);

    for (const [key, button] of markers) {
      const pin = pins.get(key);

      if (!pin) continue;
      v.fromArray(pin).project(camera);
      button.style.left = ((1 + v.x) * 50) + '%';
      button.style.top = ((1 - v.y) * 50) + '%';
    }
  }

  // Use a corner of the existing framebuffer, not a second context or a resize per card.
  function thumbnails(cards) {
    const w = Math.min(canvas.width, 460, Math.floor(canvas.height * 460 / 320));
    const h = Math.round(w * 320 / 460);

    renderer.setViewport(0, 0, w, h);
    renderer.setScissor(0, 0, w, h);
    renderer.setScissorTest(true);
    renderer.shadowMap.enabled = false;
    shell.visible = false;

    for (const { room, image } of cards) {
      const pin = pins.get(room);
      const focus = pin && roomAt(pin[0], pin[2]);

      for (const [space, group] of spaces) group.visible = !focus || space === focus;
      shell.visible = !focus;
      render(framingBySpace.get(focus) ?? overview, w, h, focus ? 0.36 : 0, focus ? 0.86 : 1.1);

      if (image.width !== w || image.height !== h) {
        image.width = w;
        image.height = h;
      }

      const ctx = image.getContext('2d');

      ctx.clearRect(0, 0, w, h);
      ctx.drawImage(canvas, 0, canvas.height - h, w, h, 0, 0, w, h);
    }

    for (const group of spaces.values()) group.visible = true;
    shell.visible = true;
    renderer.shadowMap.enabled = true;
    renderer.setScissorTest(false);
    renderer.setViewport(0, 0, canvas.width, canvas.height);
    cancelAnimationFrame(frame);
    draw();
  }

  function schedule() {
    if (!frame) frame = requestAnimationFrame(draw);
  }

  function update(day, positions, lighting) {
    pins = positions;
    sky.intensity = day ? 2.04 : 1.12;
    sun.intensity = day ? 1.55 : 1.05;

    for (const [key, button] of markers) {
      const pin = pins.get(key);
      const state = lighting.get(key);
      let light = lights.get(key);

      button.hidden = !pin;

      if (!pin || !state?.level) {
        if (light) light.visible = false;

        continue;
      }

      // Keep each pool below the cutaway and cache its wall shadows until the pin moves.
      if (!light) {
        light = new T.SpotLight(state.color, 1, 2.6, 1.2, 0.92, 1);
        light.castShadow = true;
        light.shadow.mapSize.set(256, 256);
        light.shadow.camera.near = 0.04;
        light.shadow.normalBias = 0.008;
        light.shadow.autoUpdate = false;
        lights.set(key, light);
        scene.add(light, light.target);
      }

      if (!light.shadow.map || !light.target.position.equals(v.fromArray(pin))) {
        light.target.position.fromArray(pin);
        light.position.copy(light.target.position);
        light.position.y += 0.92;
        light.shadow.needsUpdate = true;
      }

      light.visible = true;
      light.color.set(state.color);
      light.intensity = state.level / 100 * (day ? 1.8 : 3.2);
    }

    schedule();
  }

  function reset() {
    drag = null;
    angle = 0;
    elevation = 1.1;
    schedule();
  }

  function rotate(yaw, pitch) {
    angle = yaw;
    elevation = T.MathUtils.clamp(pitch, 0.62, 1.51);
    schedule();
  }

  canvas.style.touchAction = 'none';
  canvas.tabIndex = 0;
  canvas.onkeydown = event => {
    switch (event.key) {
      case 'ArrowLeft': rotate(angle + 0.12, elevation); break;
      case 'ArrowRight': rotate(angle - 0.12, elevation); break;
      case 'ArrowUp': rotate(angle, elevation + 0.08); break;
      case 'ArrowDown': rotate(angle, elevation - 0.08); break;
      case 'Home': reset(); break;
      default: return;
    }

    event.preventDefault();

    if (event.key !== 'Home' && !event.repeat) canvas.dispatchEvent(new Event('orbit'));
  };

  canvas.onpointerdown = event => {
    if (drag || event.button !== 0 || !event.isPrimary) return;

    canvas.setPointerCapture(event.pointerId);
    drag = { id: event.pointerId, x: event.clientX, y: event.clientY, angle, elevation, moved: false };
  };

  canvas.onpointermove = event => {
    if (drag?.id !== event.pointerId) return;

    const dx = event.clientX - drag.x;
    const dy = event.clientY - drag.y;

    if (!drag.moved) {
      if (Math.hypot(dx, dy) < 6) return;

      drag.moved = true;
      canvas.dispatchEvent(new Event('orbit'));
    }

    rotate(drag.angle - dx * 0.005, drag.elevation + dy * 0.004);
  };

  canvas.onlostpointercapture = event => {
    if (drag?.id === event.pointerId) drag = null;
  };

  canvas.onpointerup = event => {
    if (drag?.id !== event.pointerId || drag.moved) return;
    const box = canvas.getBoundingClientRect();
    const x = (event.clientX - box.left) / box.width * 2 - 1;
    const y = 1 - (event.clientY - box.top) / box.height * 2;

    ray.setFromCamera({ x, y }, camera);

    if (!ray.ray.intersectPlane(floor, v)) return;
    const space = roomAt(v.x, v.z);

    if (space && !space.passive) onTap(v.toArray(), space.room);
  };

  new ResizeObserver(schedule).observe(canvas);
  reset();

  return { update, reset, thumbnails };
}
