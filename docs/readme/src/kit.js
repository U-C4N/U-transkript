/**
 * The parts the scenes share: the backdrop, the dust in the air, the glossy floor, the light
 * bulb of the extension's icon, and slabs with rounded corners.
 */

import * as THREE from "three";
import { Reflector } from "three/addons/objects/Reflector.js";

export const TAU = Math.PI * 2;

/** A sine that comes round `cycles` whole times per loop, so the loop has no seam. */
export const wave = (phase, cycles = 1, offset = 0) => Math.sin(TAU * (phase * cycles + offset));

/** A number generator that gives the same numbers on every run. */
export function seeded(seed) {
  let state = seed >>> 0;
  return () => {
    state = (state + 0x6d2b79f5) >>> 0;
    let mixed = Math.imul(state ^ (state >>> 15), 1 | state);
    mixed = (mixed + Math.imul(mixed ^ (mixed >>> 7), 61 | mixed)) ^ mixed;
    return ((mixed ^ (mixed >>> 14)) >>> 0) / 4294967296;
  };
}

function soft(context, x, y, radius, [red, green, blue], alpha) {
  const glow = context.createRadialGradient(x, y, 0, x, y, radius);
  // Close to a bell curve, so the glow has no visible edge.
  for (const [stop, share] of [
    [0, 1],
    [0.15, 0.86],
    [0.3, 0.6],
    [0.45, 0.36],
    [0.6, 0.18],
    [0.8, 0.05],
    [1, 0],
  ]) {
    glow.addColorStop(stop, `rgba(${red}, ${green}, ${blue}, ${alpha * share})`);
  }
  context.fillStyle = glow;
  context.fillRect(x - radius, y - radius, radius * 2, radius * 2);
}

/**
 * The picture behind everything: a dark gradient with soft lights. `glows` are
 * { x, y, radius, color: [r, g, b], alpha } with x, y and radius as shares of the width.
 */
export function backdrop(aspect, { top, bottom, glows = [] }) {
  const canvas = document.createElement("canvas");
  canvas.width = 1280;
  canvas.height = Math.round(1280 / aspect);
  const context = canvas.getContext("2d");
  const fill = context.createLinearGradient(0, 0, 0, canvas.height);
  fill.addColorStop(0, top);
  fill.addColorStop(1, bottom);
  context.fillStyle = fill;
  context.fillRect(0, 0, canvas.width, canvas.height);
  context.globalCompositeOperation = "lighter";
  for (const { x, y, radius, color, alpha } of glows) {
    soft(context, x * canvas.width, y * canvas.width, radius * canvas.width, color, alpha);
  }
  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  return texture;
}

/** A round glow that always faces the camera and adds its light to what is behind it. */
export function halo(color, size, opacity = 1) {
  const canvas = document.createElement("canvas");
  canvas.width = 256;
  canvas.height = 256;
  soft(canvas.getContext("2d"), 128, 128, 128, [255, 255, 255], 1);
  const map = new THREE.CanvasTexture(canvas);
  map.colorSpace = THREE.SRGBColorSpace;
  const sprite = new THREE.Sprite(
    new THREE.SpriteMaterial({
      map,
      color,
      opacity,
      transparent: true,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
      fog: false,
    }),
  );
  sprite.scale.setScalar(size);
  return sprite;
}

/**
 * Specks of dust in a box `size` around `center`, twinkling. `update(phase, height)` moves
 * them; `height` is the height of the drawing in pixels, which sizes the specks.
 */
export function dust({ count, center, size, color, seed = 7, scale = 1 }) {
  const random = seeded(seed);
  const positions = new Float32Array(count * 3);
  const sizes = new Float32Array(count);
  const offsets = new Float32Array(count);
  for (let index = 0; index < count; index += 1) {
    positions[index * 3] = center.x + (random() - 0.5) * size.x;
    positions[index * 3 + 1] = center.y + (random() - 0.5) * size.y;
    positions[index * 3 + 2] = center.z + (random() - 0.5) * size.z;
    sizes[index] = (0.35 + random() ** 3 * 1.4) * scale;
    offsets[index] = random();
  }
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute("position", new THREE.BufferAttribute(positions, 3));
  geometry.setAttribute("speck", new THREE.BufferAttribute(sizes, 1));
  geometry.setAttribute("offset", new THREE.BufferAttribute(offsets, 1));
  const material = new THREE.ShaderMaterial({
    uniforms: {
      phase: { value: 0 },
      height: { value: 520 },
      tint: { value: new THREE.Color(color) },
    },
    vertexShader: /* glsl */ `
      attribute float speck;
      attribute float offset;
      uniform float phase;
      uniform float height;
      varying float glow;
      void main() {
        vec3 place = position;
        place.y += 0.18 * sin(6.2831853 * (phase + offset));
        place.x += 0.10 * cos(6.2831853 * (phase + offset * 3.0));
        vec4 eye = modelViewMatrix * vec4(place, 1.0);
        gl_Position = projectionMatrix * eye;
        gl_PointSize = speck * height * 0.07 / -eye.z;
        glow = 0.25 + 0.75 * (0.5 + 0.5 * sin(6.2831853 * (phase * 2.0 + offset * 7.0)));
      }`,
    fragmentShader: /* glsl */ `
      uniform vec3 tint;
      varying float glow;
      void main() {
        float distance = length(gl_PointCoord - 0.5);
        float disc = smoothstep(0.5, 0.05, distance);
        gl_FragColor = vec4(tint * disc * glow, 1.0);
      }`,
    transparent: true,
    depthWrite: false,
    blending: THREE.AdditiveBlending,
  });
  const points = new THREE.Points(geometry, material);
  points.frustumCulled = false;
  points.userData.update = (phase, height) => {
    material.uniforms.phase.value = phase;
    material.uniforms.height.value = height;
  };
  return points;
}

/** A slab `width` by `height` and `depth` thick, with rounded corners, centred on the origin. */
export function slab(width, height, depth, radius, bevel = 0.02) {
  const w = width / 2 - bevel;
  const h = height / 2 - bevel;
  const r = Math.max(0.001, Math.min(radius - bevel, w, h));
  const shape = new THREE.Shape();
  shape.moveTo(-w + r, -h);
  shape.lineTo(w - r, -h);
  shape.absarc(w - r, -h + r, r, -Math.PI / 2, 0, false);
  shape.lineTo(w, h - r);
  shape.absarc(w - r, h - r, r, 0, Math.PI / 2, false);
  shape.lineTo(-w + r, h);
  shape.absarc(-w + r, h - r, r, Math.PI / 2, Math.PI, false);
  shape.lineTo(-w, -h + r);
  shape.absarc(-w + r, -h + r, r, Math.PI, Math.PI * 1.5, false);
  const inner = Math.max(0.001, depth - bevel * 2);
  const geometry = new THREE.ExtrudeGeometry(shape, {
    depth: inner,
    bevelEnabled: bevel > 0,
    bevelThickness: bevel,
    bevelSize: bevel,
    bevelSegments: 4,
    curveSegments: 20,
  });
  geometry.translate(0, 0, -inner / 2);
  return geometry;
}

const FLOOR = {
  name: "FloorShader",
  uniforms: {
    color: { value: null },
    tDiffuse: { value: null },
    textureMatrix: { value: null },
    texel: { value: new THREE.Vector2() },
    blur: { value: 4 },
  },
  vertexShader: /* glsl */ `
    uniform mat4 textureMatrix;
    varying vec4 mirrored;
    varying vec2 place;
    void main() {
      mirrored = textureMatrix * vec4(position, 1.0);
      place = uv;
      gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
    }`,
  fragmentShader: /* glsl */ `
    uniform vec3 color;
    uniform sampler2D tDiffuse;
    uniform vec2 texel;
    uniform float blur;
    varying vec4 mirrored;
    varying vec2 place;
    void main() {
      vec2 at = mirrored.xy / mirrored.w;
      vec3 sum = vec3(0.0);
      float total = 0.0;
      // A floor that is not quite a mirror: the picture in it is blurred, by reading its
      // smaller copies (each as coarse as the step between two readings) around the point.
      float coarse = log2(blur);
      for (int x = -3; x <= 3; x++) {
        for (int y = -3; y <= 3; y++) {
          float weight = exp(-0.22 * float(x * x + y * y));
          vec2 step = vec2(float(x), float(y)) * blur * texel;
          sum += textureLod(tDiffuse, at + step, coarse).rgb * weight;
          total += weight;
        }
      }
      // It ends softly: far away it fades into the backdrop, and it dims towards the camera.
      vec2 edge = smoothstep(vec2(0.0), vec2(0.3), place) * smoothstep(vec2(0.0), vec2(0.3), 1.0 - place);
      float near = mix(0.22, 1.0, smoothstep(0.34, 0.5, place.y));
      gl_FragColor = vec4(sum / total * color * near, edge.x * edge.y);
    }`,
};

/** A glossy floor at height `y` that mirrors the scene, dimmed by `tint`. */
export function floor(stage, { y, width = 70, depth = 46, tint = 0x5b6680, blur = 4 }) {
  const mirror = new Reflector(new THREE.PlaneGeometry(width, depth), {
    color: tint,
    textureWidth: stage.width,
    textureHeight: stage.height,
    shader: FLOOR,
  });
  mirror.material.transparent = true;
  const picture = mirror.getRenderTarget().texture;
  picture.generateMipmaps = true;
  picture.minFilter = THREE.LinearMipmapLinearFilter;
  mirror.material.uniforms.blur.value = blur;
  mirror.material.uniforms.texel.value.set(1 / stage.width, 1 / stage.height);
  mirror.rotation.x = -Math.PI / 2;
  mirror.position.y = y;
  // Before everything else that is see-through: all of it is above the floor.
  mirror.renderOrder = -10;
  return mirror;
}

class Coil extends THREE.Curve {
  constructor(from, to, turns, radius, arch) {
    super();
    Object.assign(this, { from, to, turns, radius, arch });
  }

  getPoint(share, target = new THREE.Vector3()) {
    const angle = share * this.turns * TAU;
    return target.set(
      this.from + (this.to - this.from) * share,
      Math.sin(angle) * this.radius + Math.sin(share * Math.PI) * this.arch,
      Math.cos(angle) * this.radius,
    );
  }
}

/**
 * The light bulb of the extension's icon, lit: about 1 wide and 3.2 tall, its glass centred
 * on the origin. `userData.light` is its light and `userData.glow(amount)` sets how bright it
 * burns, around 1.
 */
export function bulb() {
  const group = new THREE.Group();

  // The glass: a ball that narrows into a neck, turned around the y axis.
  const outline = [];
  const end = (132 / 180) * Math.PI;
  for (let step = 0; step <= 22; step += 1) {
    const angle = (step / 22) * end;
    outline.push(new THREE.Vector2(Math.max(0.0001, Math.sin(angle)), Math.cos(angle)));
  }
  outline.push(
    new THREE.Vector2(0.6, -0.93),
    new THREE.Vector2(0.5, -1.14),
    new THREE.Vector2(0.455, -1.32),
    new THREE.Vector2(0.44, -1.46),
  );
  const glass = new THREE.Mesh(
    new THREE.LatheGeometry(new THREE.SplineCurve(outline).getPoints(80), 96),
    new THREE.MeshPhysicalMaterial({
      color: 0xfff1cc,
      roughness: 0.03,
      metalness: 0,
      transmission: 1,
      thickness: 0.3,
      ior: 1.35,
      attenuationColor: 0xffb938,
      attenuationDistance: 2.2,
      clearcoat: 1,
      clearcoatRoughness: 0.05,
      envMapIntensity: 1.6,
    }),
  );
  group.add(glass);

  // The screw base.
  const metal = new THREE.MeshStandardMaterial({ color: 0xc4cad6, metalness: 1, roughness: 0.26 });
  const base = new THREE.Mesh(new THREE.CylinderGeometry(0.435, 0.37, 0.62, 64), metal);
  base.position.y = -1.76;
  group.add(base);
  for (let turn = 0; turn < 4; turn += 1) {
    const thread = new THREE.Mesh(new THREE.TorusGeometry(0.432 - turn * 0.016, 0.052, 16, 64), metal);
    thread.rotation.set(Math.PI / 2 + 0.07, 0, 0);
    thread.position.y = -1.55 - turn * 0.145;
    group.add(thread);
  }
  const collar = new THREE.Mesh(new THREE.CylinderGeometry(0.47, 0.45, 0.07, 64), metal);
  collar.position.y = -1.47;
  group.add(collar);
  const insulator = new THREE.Mesh(
    new THREE.CylinderGeometry(0.34, 0.2, 0.13, 48),
    new THREE.MeshStandardMaterial({ color: 0x14171f, roughness: 0.55, metalness: 0.1 }),
  );
  insulator.position.y = -2.135;
  group.add(insulator);
  const contact = new THREE.Mesh(new THREE.SphereGeometry(0.17, 32, 16), metal);
  contact.scale.y = 0.45;
  contact.position.y = -2.2;
  group.add(contact);

  // Inside: the glass stem, two wires and the filament between them.
  const stem = new THREE.Mesh(
    new THREE.CylinderGeometry(0.05, 0.13, 0.85, 24),
    new THREE.MeshPhysicalMaterial({
      color: 0xffffff,
      roughness: 0.1,
      transparent: true,
      opacity: 0.32,
      envMapIntensity: 1.2,
    }),
  );
  stem.position.y = -1.03;
  group.add(stem);
  const wire = new THREE.MeshStandardMaterial({ color: 0x8d7a55, metalness: 1, roughness: 0.4 });
  for (const side of [-1, 1]) {
    const path = new THREE.CatmullRomCurve3([
      new THREE.Vector3(side * 0.03, -0.62, 0),
      new THREE.Vector3(side * 0.16, -0.36, 0),
      new THREE.Vector3(side * 0.34, -0.12, 0),
    ]);
    group.add(new THREE.Mesh(new THREE.TubeGeometry(path, 16, 0.012, 8), wire));
  }
  const filament = new THREE.Mesh(
    new THREE.TubeGeometry(new Coil(-0.34, 0.34, 11, 0.045, 0.09), 320, 0.016, 8),
    new THREE.MeshBasicMaterial({ color: 0xffffff }),
  );
  filament.position.y = -0.12;
  group.add(filament);

  // The light it gives: a glow inside the glass, a wider one around it, and a real light.
  const inner = halo(0xffc24a, 2.3, 0.5);
  inner.position.y = -0.05;
  const outer = halo(0xff9a2e, 6.5, 0.13);
  const light = new THREE.PointLight(0xffc66e, 6, 40, 1.8);
  light.position.y = -0.1;
  group.add(inner, outer, light);

  group.userData.light = light;
  group.userData.glow = (amount) => {
    filament.material.color.setRGB(9 * amount, 5.4 * amount, 1.5 * amount);
    inner.material.opacity = 0.5 * amount;
    outer.material.opacity = 0.13 * amount;
    light.intensity = 6 * amount;
  };
  group.userData.glow(1);
  return group;
}
