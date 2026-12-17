// Both preview entries supply their local Three module. Geometry is shared across rooms.
export function miniature(T) {
  const block = new T.BoxGeometry();
  const drum = new T.CylinderGeometry(0.5, 0.5, 1, 16);
  const oval = new T.SphereGeometry(0.5, 10, 6);
  const cushion = oval.clone();
  const plane = new T.PlaneGeometry().rotateX(-Math.PI / 2);
  const v = new T.Vector3();

  // Superellipsoid: broad flat faces, soft seams. Keep the analytic normals smooth across the UV seam.
  for (let i = 0; i < cushion.attributes.position.count; i++) {
    v.fromBufferAttribute(oval.attributes.normal, i);
    const components = v.toArray().map(n => Math.abs(n) < 1e-6 ? 0 : Math.sign(n) * Math.abs(n) ** 0.36);

    v.fromArray(components).multiplyScalar(0.5);
    cushion.attributes.position.setXYZ(i, v.x, v.y, v.z);
    v.fromArray(components.map(n => Math.sign(n) * Math.abs(n) ** (2 / 0.36 - 1))).normalize();
    cushion.attributes.normal.setXYZ(i, v.x, v.y, v.z);
  }

  function contactMaterial() {
    const canvas = document.createElement('canvas');

    canvas.width = canvas.height = 64;
    const ctx = canvas.getContext('2d');
    const gradient = ctx.createRadialGradient(32, 32, 0, 32, 32, 32);

    gradient.addColorStop(0, '#26170994');
    gradient.addColorStop(0.54, '#26170965');
    gradient.addColorStop(1, '#26170900');
    ctx.fillStyle = gradient;
    ctx.fillRect(0, 0, 64, 64);

    return new T.MeshBasicMaterial({ map: new T.CanvasTexture(canvas), transparent: true, depthWrite: false });
  }

  const contact = contactMaterial();

  function assemble(group, surface, furnish, glow) {
    const batches = new Map();
    const transform = new T.Object3D();

    // Batch by unit shape rather than submitting a draw call for every floorboard or book.
    function batch(geometry) {
      const parts = [];

      batches.set(geometry, parts);

      return (color, x, y, z, w, h, d = w, yaw = 0, tilt = 0) => {
        transform.position.set(x, y, z);
        transform.scale.set(w, h, d);
        transform.rotation.set(tilt, yaw, 0, 'YXZ');
        transform.updateMatrix();
        parts.push([transform.matrix.clone(), new T.Color(color)]);
      };
    }

    const box = batch(block);
    const cylinder = batch(drum);
    const ball = batch(oval);
    const spot = batch(plane);

    function plant(x, y, z, h) {
      cylinder('#ac7255', x, y + h * 0.14, z, h * 0.31, h * 0.28);
      cylinder('#edd5b1', x, y + h * 0.26, z, h * 0.34, h * 0.055);
      cylinder('#50402d', x, y + h * 0.29, z, h * 0.29, h * 0.01);
      cylinder('#435239', x, y + h * 0.52, z, h * 0.023, h * 0.47);

      for (let i = 0; i < 11; i++) {
        const angle = i * 2.4;
        const radius = (0.17 - i * 0.009) * h;

        ball(['#456342', '#729854', '#97aa60'][i % 3], x + radius * Math.sin(angle), y + h * (0.42 + i * 0.04),
          z + radius * Math.cos(angle), h * 0.14, h * 0.39, h * 0.063, angle, 1.12 - 0.072 * i);
      }
    }

    furnish({ box, pad: batch(cushion), cylinder, ball, plant,
      glow: glow ?? ((key, x, y, z, w, h) => cylinder('#ffe1ac', x, y, z, w, h)),
      shadow: (x, y, z, w, d, yaw) => spot('#ffffff', x, y, z, w, 1, d, yaw) });

    for (const [geometry, parts] of batches) {
      if (!parts.length) continue;
      const isShadow = geometry === plane;
      const mesh = new T.InstancedMesh(geometry, isShadow ? contact : surface, parts.length);

      parts.forEach(([matrix, color], i) => {
        mesh.setMatrixAt(i, matrix);
        mesh.setColorAt(i, color);
      });
      mesh.castShadow = mesh.receiveShadow = !isShadow;
      group.add(mesh);
    }
  }

  return { assemble, drum };
}
