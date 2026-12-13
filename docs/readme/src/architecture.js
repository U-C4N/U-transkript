/**
 * How the parts fit together, as the README's diagram says it: the Chrome extension above the
 * interfaces, the services under them, and at the bottom the pure core beside the adapters.
 * Every part is a slab of dark glass with a lit rim, over a drawing sheet. A still picture.
 */

import * as THREE from "three";
import { backdrop, bulb, dust, halo, slab, wave } from "./kit.js";
import { loadFonts, measure, MONO, PIXELS, plate, SANS } from "./text.js";

const BLUE = "#6f9bff";
const VIOLET = "#a98bff";
const YELLOW = "#ffc41f";
const ROSE = "#ff7aa8";
const INK = "#f1f4fc";
const DIM = "#aab6d3";

const INTERFACES = [
  { name: "utmax", lines: ["the library: fetch, translate,", "download, …"] },
  { name: "utmax.compat", lines: ["youtube-transcript-api", "drop-in"] },
  { name: "utmax.mcp", lines: ["MCP server and bridge,", "the [mcp] extra"] },
];
const SERVICES = ["transcripts", "translation", "download", "collections"];
// A row is a package's modules; a labelled row is a subpackage and its modules.
const CORE = [
  { chips: ["ids", "player", "captions", "streams", "selection", "formats", "bilingual"] },
  { label: "media", chips: ["fmp4", "mp4-muxer", "tx3g", "webm", "matroska"] },
  { label: "translate", chips: ["protocol", "batches"] },
];
const ADAPTERS = [
  { label: "http", chips: ["urllib", "retry", "proxy"] },
  { chips: ["innertube", "watch_page", "files", "ffmpeg (mp3 only)"] },
  { label: "downloader", chips: ["parallel", "resume"] },
  { label: "providers", chips: ["claude", "gemini", "grok", "openai", "openrouter"] },
];

// The stack in world units (a hundred CSS pixels of a slab's face each).
const WIDTH = 12.8;
const DEPTH = 0.3;
const GAPS = { extension: 0.86, layer: 0.62, pair: 0.3 };
// How far each part stands off the sheet: the upper ones further.
const LIFT = { extension: 0.95, interfaces: 0.62, services: 0.3, modules: 0 };
const SHEET = -0.62;

// The faces, in CSS pixels.
const PAD = 24;
const TITLE_COLUMN = 196;
const CHIP = { font: `500 17px ${MONO}`, height: 30, pad: 11, gap: 8, line: 39 };
const LABEL = `600 17px ${MONO}`;
const TITLE = `700 30px ${SANS}`;

function rounded(context, x, y, width, height, radius) {
  context.beginPath();
  context.roundRect(x, y, width, height, radius);
}

/** A layer's name in its left column, with a short bar of its colour under it. */
function drawTitle(context, text, color, height) {
  context.font = TITLE;
  context.fillStyle = INK;
  context.textBaseline = "middle";
  context.fillText(text, PAD + 4, height / 2 - 7);
  rounded(context, PAD + 5, height / 2 + 17, 38, 4, 2);
  context.fillStyle = color;
  context.fill();
}

/** A box on a face: a little lighter than the glass, with a rim of the layer's colour. */
function drawBox(context, x, y, width, height, color) {
  rounded(context, x + 0.5, y + 0.5, width - 1, height - 1, 12);
  context.fillStyle = "rgba(255, 255, 255, 0.022)";
  context.fill();
  context.globalAlpha = 0.5;
  context.strokeStyle = color;
  context.lineWidth = 1.2;
  context.stroke();
  context.globalAlpha = 1;
}

/**
 * Where the rows' labels and chips go in `width` pixels: from left to right, and a row that
 * is too long goes on in the next line, under its first chip.
 */
function flow(rows, width) {
  const placed = [];
  let y = 0;
  for (const { label, chips } of rows) {
    const indent = label ? Math.ceil(measure(label, LABEL)) + 12 : 0;
    if (label) {
      placed.push({ label, x: 0, y });
    }
    let x = indent;
    for (const chip of chips) {
      const wide = Math.ceil(measure(chip, CHIP.font)) + CHIP.pad * 2;
      if (x > indent && x + wide > width) {
        x = indent;
        y += CHIP.line;
      }
      placed.push({ chip, x, y, width: wide });
      x += wide + CHIP.gap;
    }
    y += CHIP.line + 5;
  }
  return { placed, height: y - 5 - (CHIP.line - CHIP.height) };
}

function drawModules(context, { title, badge, color, layout }) {
  context.textBaseline = "middle";
  context.font = TITLE;
  context.fillStyle = INK;
  context.fillText(title, PAD + 2, PAD + 17);
  const after = PAD + 2 + context.measureText(title).width + 14;
  context.font = `600 14px ${MONO}`;
  const wide = Math.ceil(context.measureText(badge).width) + 20;
  rounded(context, after, PAD + 5, wide, 25, 12.5);
  context.globalAlpha = 0.16;
  context.fillStyle = color;
  context.fill();
  context.globalAlpha = 1;
  context.fillText(badge, after + 10, PAD + 18);

  const top = PAD + 54;
  for (const item of layout.placed) {
    const middle = top + item.y + CHIP.height / 2 + 1;
    if (item.label) {
      context.font = LABEL;
      context.fillStyle = color;
      context.fillText(item.label, PAD + 2, middle);
    } else {
      rounded(context, PAD + item.x + 0.5, top + item.y + 0.5, item.width - 1, CHIP.height - 1, 8);
      context.fillStyle = "rgba(255, 255, 255, 0.028)";
      context.fill();
      context.strokeStyle = "rgba(255, 255, 255, 0.1)";
      context.lineWidth = 1;
      context.stroke();
      context.font = CHIP.font;
      context.fillStyle = "#e3e9f8";
      context.fillText(item.chip, PAD + item.x + CHIP.pad, middle);
    }
  }
}

/** A soft light on the sheet under a part, in the part's colour. */
function pool(width, height, color, opacity) {
  const spill = 1.5;
  const scale = 36;
  const canvas = document.createElement("canvas");
  canvas.width = Math.ceil((width + spill * 2) * scale);
  canvas.height = Math.ceil((height + spill * 2) * scale);
  const context = canvas.getContext("2d");
  // Only the shape's blurred shadow lands on the canvas; the shape itself is drawn beside it.
  context.shadowColor = "#ffffff";
  context.shadowBlur = spill * scale * 0.62;
  context.shadowOffsetX = canvas.width * 2;
  rounded(context, spill * scale - canvas.width * 2, spill * scale, width * scale, height * scale, 8);
  context.fillStyle = "#ffffff";
  context.fill();
  const map = new THREE.CanvasTexture(canvas);
  map.colorSpace = THREE.SRGBColorSpace;
  return new THREE.Mesh(
    new THREE.PlaneGeometry(width + spill * 2, height + spill * 2),
    new THREE.MeshBasicMaterial({
      map,
      color,
      opacity,
      transparent: true,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
      fog: false,
    }),
  );
}

/** The drawing sheet under everything: a grid of fine lines that fades towards its edges. */
function sheet(width, height) {
  const material = new THREE.ShaderMaterial({
    uniforms: {
      tint: { value: new THREE.Color(0x5b78d8) },
      reach: { value: new THREE.Vector2(width / 2, height / 2) },
    },
    vertexShader: /* glsl */ `
      varying vec2 place;
      void main() {
        place = position.xy;
        gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
      }`,
    fragmentShader: /* glsl */ `
      uniform vec3 tint;
      uniform vec2 reach;
      varying vec2 place;
      float grid(float step, float wide) {
        vec2 cell = place / step;
        vec2 near = abs(fract(cell - 0.5) - 0.5) / (fwidth(cell) * wide);
        return 1.0 - min(min(near.x, near.y), 1.0);
      }
      void main() {
        float lines = grid(0.5, 1.2) * 0.07 + grid(2.0, 1.8) * 0.17;
        float fade = smoothstep(0.95, 0.05, length(place / reach));
        gl_FragColor = vec4(tint * lines * fade, 1.0);
      }`,
    transparent: true,
    depthWrite: false,
    blending: THREE.AdditiveBlending,
  });
  return new THREE.Mesh(new THREE.PlaneGeometry(width, height), material);
}

export const picture = {
  width: 1280,
  height: 800,
  seconds: 10,
  fps: 15,
  // One frame, at twice the pixels: the names on it are small.
  still: 0.25,
  density: 2,
  radius: 28,
  quality: 90,

  async build(stage) {
    await loadFonts();

    const scene = new THREE.Scene();
    scene.background = backdrop(stage.aspect, {
      top: "#04060d",
      bottom: "#090e1e",
      glows: [
        { x: 0.22, y: 0.14, radius: 0.42, color: [70, 110, 255], alpha: 0.2 },
        { x: 0.82, y: 0.1, radius: 0.3, color: [255, 176, 56], alpha: 0.13 },
        { x: 0.55, y: 0.52, radius: 0.5, color: [96, 70, 220], alpha: 0.12 },
      ],
    });
    scene.environment = stage.environment;
    scene.environmentIntensity = 0.3;

    const camera = new THREE.PerspectiveCamera(28, stage.aspect, 0.1, 90);

    const key = new THREE.DirectionalLight(0xffffff, 0.5);
    key.position.set(-6, 9, 6);
    scene.add(key);

    // Everything is on a board that leans back, its right side a little nearer.
    const board = new THREE.Group();
    board.rotation.set(-0.34, -0.15, 0);
    scene.add(board);
    const grid = sheet(34, 24);
    grid.position.z = SHEET;
    board.add(grid);

    const glass = new THREE.MeshPhysicalMaterial({
      color: 0x0b1330,
      roughness: 0.5,
      metalness: 0.3,
      clearcoat: 0.35,
      clearcoatRoughness: 0.4,
      envMapIntensity: 0.55,
    });
    // The corners of everything that must be in the picture, for the camera.
    const corners = [];
    const mark = (object, width, height) => {
      for (const [x, y] of [
        [-1, -1],
        [1, -1],
        [1, 1],
        [-1, 1],
      ]) {
        corners.push({ object, at: new THREE.Vector3((x * width) / 2, (y * height) / 2, 0) });
      }
    };

    /** A part: a slab of glass with a lit rim, its face drawn by `draw`, and its light below. */
    function part({ width, height, color, x, y, z, draw }) {
      const group = new THREE.Group();
      const rim = new THREE.MeshStandardMaterial({
        color: 0x05070d,
        emissive: color,
        emissiveIntensity: 0.9,
        roughness: 0.45,
      });
      const body = new THREE.Mesh(slab(width, height, DEPTH, 0.2, 0.04), [glass, rim]);
      const face = plate(width * PIXELS, height * PIXELS, draw, { fog: false });
      face.position.z = DEPTH / 2 + 0.004;
      const light = pool(width, height, color, 0.12);
      light.position.z = SHEET - z + 0.01;
      group.add(light, body, face);
      group.position.set(x, y, z);
      group.userData = { width, height, top: y + height / 2, bottom: y - height / 2 };
      board.add(group);
      mark(group, width, height);
      return group;
    }

    // The sizes first: the faces of the two bottom parts are as tall as their rows need.
    const pair = (WIDTH - GAPS.pair) / 2;
    const room = pair * PIXELS - PAD * 2;
    const core = flow(CORE, room);
    const adapters = flow(ADAPTERS, room);
    const heights = {
      extension: 1.0,
      interfaces: 1.52,
      services: 0.96,
      modules: (PAD * 2 + 54 + Math.max(core.height, adapters.height)) / PIXELS,
    };
    const total =
      heights.extension +
      GAPS.extension +
      heights.interfaces +
      GAPS.layer +
      heights.services +
      GAPS.layer +
      heights.modules;
    let top = total / 2;
    const next = (height, gap) => {
      const middle = top - height / 2;
      top -= height + gap;
      return middle;
    };

    // The columns of the interfaces, and with them where the extension stands: over utmax.mcp.
    const columns = WIDTH * PIXELS - PAD - TITLE_COLUMN - PAD;
    const card = (columns - 14 * (INTERFACES.length - 1)) / INTERFACES.length;
    const mcp = (TITLE_COLUMN + PAD + (card + 14) * 2 + card / 2) / PIXELS - WIDTH / 2;

    const extension = part({
      width: 4.0,
      height: heights.extension,
      color: YELLOW,
      x: WIDTH / 2 - 2.0,
      y: next(heights.extension, GAPS.extension),
      z: LIFT.extension,
      draw(context) {
        context.textBaseline = "middle";
        context.font = `700 26px ${SANS}`;
        context.fillStyle = INK;
        context.fillText("Chrome extension", 96, 40);
        context.font = `500 16.5px ${SANS}`;
        context.fillStyle = DIM;
        context.fillText("a remote control for utmax-mcp", 96, 68);
      },
    });
    // Its icon, the bulb, lit: it is connected.
    const lamp = bulb();
    lamp.scale.setScalar(0.2);
    lamp.position.set(-extension.userData.width / 2 + 0.5, 0.13, DEPTH / 2 + 0.26);
    lamp.rotation.z = -0.12;
    lamp.userData.glow(0.8);
    lamp.userData.light.intensity = 0.3;
    extension.add(lamp);

    const interfaces = part({
      width: WIDTH,
      height: heights.interfaces,
      color: BLUE,
      x: 0,
      y: next(heights.interfaces, GAPS.layer),
      z: LIFT.interfaces,
      draw(context, width, height) {
        drawTitle(context, "Interfaces", BLUE, height);
        INTERFACES.forEach(({ name, lines }, index) => {
          const left = TITLE_COLUMN + PAD + (card + 14) * index;
          drawBox(context, left, PAD, card, height - PAD * 2, BLUE);
          context.textBaseline = "middle";
          context.font = `700 22px ${MONO}`;
          context.fillStyle = "#a9c4ff";
          context.fillText(name, left + 18, PAD + 26);
          context.font = `500 17px ${SANS}`;
          context.fillStyle = DIM;
          lines.forEach((text, row) => {
            context.fillText(text, left + 18, PAD + 57 + row * 23);
          });
        });
      },
    });

    const services = part({
      width: WIDTH,
      height: heights.services,
      color: VIOLET,
      x: 0,
      y: next(heights.services, GAPS.layer),
      z: LIFT.services,
      draw(context, width, height) {
        drawTitle(context, "Services", VIOLET, height);
        const cell = (columns - 14 * (SERVICES.length - 1)) / SERVICES.length;
        SERVICES.forEach((name, index) => {
          const left = TITLE_COLUMN + PAD + (cell + 14) * index;
          drawBox(context, left, 22, cell, height - 44, VIOLET);
          context.font = `600 19px ${MONO}`;
          context.fillStyle = "#e6ebf8";
          context.textAlign = "center";
          context.textBaseline = "middle";
          context.fillText(name, left + cell / 2, height / 2 + 1);
          context.textAlign = "left";
        });
      },
    });

    const bottom = next(heights.modules, 0);
    const pure = part({
      width: pair,
      height: heights.modules,
      color: YELLOW,
      x: -(pair + GAPS.pair) / 2,
      y: bottom,
      z: LIFT.modules,
      draw: (context) =>
        drawModules(context, { title: "Pure core", badge: "no I/O", color: YELLOW, layout: core }),
    });
    const io = part({
      width: pair,
      height: heights.modules,
      color: ROSE,
      x: (pair + GAPS.pair) / 2,
      y: bottom,
      z: LIFT.modules,
      draw: (context) =>
        drawModules(context, { title: "Adapters", badge: "all I/O", color: ROSE, layout: adapters }),
    });

    // The ways between the parts: a lit line with an arrowhead, and a dot of light that runs.
    const dots = [];
    function way(from, to, x, color, offset) {
      const start = new THREE.Vector3(x, from.userData.bottom - 0.02, from.position.z);
      const end = new THREE.Vector3(x, to.userData.top + 0.06, to.position.z + DEPTH / 2 + 0.03);
      const lit = new THREE.MeshBasicMaterial({
        color: new THREE.Color(color).multiplyScalar(2.4),
        fog: false,
      });
      const direction = end.clone().sub(start);
      const tip = 0.26;
      const shaft = new THREE.Mesh(
        new THREE.CylinderGeometry(0.028, 0.028, direction.length() - tip, 16),
        lit,
      );
      const up = new THREE.Vector3(0, 1, 0);
      const along = direction.clone().normalize();
      shaft.quaternion.setFromUnitVectors(up, along);
      shaft.position.copy(start).addScaledVector(along, (direction.length() - tip) / 2);
      const head = new THREE.Mesh(new THREE.ConeGeometry(0.1, tip, 24), lit);
      head.quaternion.setFromUnitVectors(up, along);
      head.position.copy(end).addScaledVector(along, -tip / 2);
      const dot = halo(color, 0.5, 0);
      board.add(shaft, head, dot);
      dots.push({ dot, start, end, offset });
      return start.clone().lerp(end, 0.5);
    }
    /** A few words beside a way, on a small dark plate. */
    function note(text, color, at, side) {
      const font = `600 16px ${MONO}`;
      const wide = Math.ceil(measure(text, font)) + 24;
      const made = plate(
        wide,
        30,
        (context) => {
          rounded(context, 0.5, 0.5, wide - 1, 29, 14.5);
          context.fillStyle = "rgba(8, 12, 26, 0.86)";
          context.fill();
          context.globalAlpha = 0.5;
          context.strokeStyle = color;
          context.lineWidth = 1;
          context.stroke();
          context.globalAlpha = 1;
          context.font = font;
          context.fillStyle = color;
          context.textBaseline = "middle";
          context.fillText(text, 12, 16);
        },
        { fog: false },
      );
      made.position.copy(at);
      made.position.x += side * (wide / PIXELS / 2 + 0.2);
      board.add(made);
    }
    note("HTTP on 127.0.0.1", "#ffd866", way(extension, interfaces, mcp, YELLOW, 0), -1);
    way(interfaces, services, 0, BLUE, 0.3);
    note("uses", "#c9b6ff", way(services, pure, pure.position.x, VIOLET, 0.55), 1);
    note("uses", "#c9b6ff", way(services, io, io.position.x, VIOLET, 0.8), 1);

    // In the free corner: what it is, and what it is made of.
    const name = plate(
      760,
      110,
      (context) => {
        context.textBaseline = "middle";
        context.font = `800 46px ${SANS}`;
        context.fillStyle = INK;
        context.fillText("u-transcript", 2, 34);
        context.fillStyle = YELLOW;
        context.fillText("max", 2 + context.measureText("u-transcript ").width, 34);
        context.font = `500 18px ${SANS}`;
        context.fillStyle = DIM;
        context.fillText("zero runtime dependencies: the standard library and its own muxers", 4, 84);
      },
      { fog: false },
    );
    name.position.set(-WIDTH / 2 + 3.8, extension.position.y - 0.02, LIFT.services);
    board.add(name);
    mark(name, 7.6, 1.1);

    // The camera stands where all of it fills the picture, with a margin around it.
    scene.updateMatrixWorld(true);
    const points = corners.map(({ object, at }) => object.localToWorld(at.clone()));
    const reach = Math.tan(THREE.MathUtils.degToRad(camera.fov / 2));
    const view = { x: 0, y: 0, distance: 20 };
    for (let round = 0; round < 40; round += 1) {
      const across = points.map((point) => (point.x - view.x) / (view.distance - point.z));
      const up = points.map((point) => (point.y - view.y) / (view.distance - point.z));
      view.x += ((Math.max(...across) + Math.min(...across)) / 2) * view.distance;
      view.y += ((Math.max(...up) + Math.min(...up)) / 2) * view.distance;
      const wide = (Math.max(...across) - Math.min(...across)) / 2 / (reach * stage.aspect);
      const tall = (Math.max(...up) - Math.min(...up)) / 2 / reach;
      view.distance *= Math.max(wide / 0.93, tall / 0.9);
    }

    const specks = dust({
      count: 150,
      // Behind the parts, so that no speck lands on a name.
      center: new THREE.Vector3(0, 0, -3.4),
      size: new THREE.Vector3(34, 20, 3),
      color: 0xbfd0ff,
      seed: 5,
    });
    scene.add(specks);
    const buffer = new THREE.Vector2();

    return {
      scene,
      camera,
      bloom: { strength: 0.42, radius: 0.6, threshold: 1 },

      update(phase) {
        const { pointer } = stage;
        // The still is taken where the sway is at rest: straight in front.
        camera.position.set(
          view.x + wave(phase, 1, 0.25) * 0.8 + pointer.x * 2.6,
          view.y + wave(phase, 2) * 0.3 - pointer.y * 1.4,
          view.distance,
        );
        camera.lookAt(view.x, view.y, 0);
        for (const { dot, start, end, offset } of dots) {
          // Down each way three times per loop.
          const share = (phase * 3 + offset) % 1;
          dot.position.lerpVectors(start, end, share);
          dot.material.opacity = 0.9 * Math.sin(Math.PI * share) ** 0.7;
        }
        lamp.userData.glow(0.8 + 0.05 * wave(phase, 2, 0.3));
        lamp.userData.light.intensity = 0.3;
        specks.userData.update(phase, stage.renderer.getDrawingBufferSize(buffer).y);
      },
    };
  },
};
