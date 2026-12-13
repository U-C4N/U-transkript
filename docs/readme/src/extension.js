/**
 * The Chrome extension's picture: a video player with translated subtitles beside the
 * extension's own panel, and between them the bulb that is lit while the panel is connected.
 * A saved translation is picked in the panel, and its lines show on the player; one language
 * after the other.
 *
 * The panel is the real one: panel.png holds a picture of it in every state, made by
 * render.mjs from extension/popup.html.
 */

import * as THREE from "three";
import { backdrop, bulb, dust, halo, seeded, slab, TAU, wave } from "./kit.js";
import { line, loadFonts, PIXELS, plate, SANS } from "./text.js";

// The line each state of panel.png shows on the player, in the order of its states.
const LINES = [
  "Merhaba, tekrar hoş geldiniz.",
  "Hola, bienvenidos de nuevo.",
  "こんにちは、おかえりなさい。",
  "Hallo und willkommen zurück.",
];
// The panel in CSS pixels, and the middle of its first saved translation: the one that shows.
const PANEL = { width: 340, height: 574, pressed: { x: 66, y: 113 } };
// Some of the 61 languages, far behind: a row above the player and a row below it.
const NAMES = [
  "Türkçe",
  "Español",
  "日本語",
  "Deutsch",
  "Français",
  "العربية",
  "हिन्दी",
  "한국어",
  "Português",
  "Italiano",
  "Polski",
  "Українська",
];
// Where the subtitles are on the player, in its own coordinates.
const SUBTITLES = { y: -1.2, z: 0.16 };

const smooth = (from, to, value) => {
  const share = Math.min(1, Math.max(0, (value - from) / (to - from)));
  return share * share * (3 - 2 * share);
};

/** A bicycle against the evening sky: the video on the player, drawn here. */
function drawVideo(context, width, height) {
  const sky = context.createLinearGradient(0, 0, 0, height);
  sky.addColorStop(0, "#0c1338");
  sky.addColorStop(0.45, "#3b2c78");
  sky.addColorStop(0.7, "#c2618a");
  sky.addColorStop(0.86, "#ffb26b");
  context.fillStyle = sky;
  context.fillRect(0, 0, width, height);

  // Stars, the sun and its glow.
  context.fillStyle = "rgba(255, 255, 255, 0.75)";
  for (const [x, y, size] of [
    [70, 48, 1.4],
    [156, 96, 1],
    [248, 36, 1.2],
    [334, 82, 0.9],
    [452, 30, 1.3],
    [596, 60, 1],
    [684, 26, 1.4],
    [744, 104, 1],
    [118, 150, 0.8],
    [520, 118, 0.9],
  ]) {
    context.beginPath();
    context.arc(x, y, size, 0, TAU);
    context.fill();
  }
  const glow = context.createRadialGradient(566, 262, 0, 566, 262, 230);
  glow.addColorStop(0, "rgba(255, 226, 150, 0.75)");
  glow.addColorStop(0.3, "rgba(255, 190, 120, 0.3)");
  glow.addColorStop(1, "rgba(255, 170, 110, 0)");
  context.fillStyle = glow;
  context.fillRect(0, 0, width, height);
  context.beginPath();
  context.arc(566, 262, 54, 0, TAU);
  context.fillStyle = "#fff0c2";
  context.fill();

  // Far hills, then the hill the bicycle stands on.
  context.fillStyle = "#3a2a6c";
  context.beginPath();
  context.moveTo(0, 330);
  context.bezierCurveTo(140, 262, 250, 300, 380, 318);
  context.bezierCurveTo(520, 336, 640, 268, 800, 300);
  context.lineTo(800, 450);
  context.lineTo(0, 450);
  context.fill();
  context.fillStyle = "#0b0e26";
  context.beginPath();
  context.moveTo(0, 372);
  context.bezierCurveTo(180, 306, 300, 312, 400, 314);
  context.bezierCurveTo(540, 317, 660, 350, 800, 396);
  context.lineTo(800, 450);
  context.lineTo(0, 450);
  context.fill();

  // The bicycle.
  const rear = [330, 268];
  const front = [452, 268];
  const bracket = [385, 271];
  const seat = [366, 205];
  const head = [432, 200];
  const crown = [438, 223];
  context.strokeStyle = "#0b0e26";
  context.lineCap = "round";
  context.lineJoin = "round";
  for (const [x, y] of [rear, front]) {
    context.lineWidth = 4.5;
    context.beginPath();
    context.arc(x, y, 44, 0, TAU);
    context.stroke();
    context.lineWidth = 0.9;
    for (let spoke = 0; spoke < 14; spoke += 1) {
      const angle = (spoke / 14) * TAU;
      context.beginPath();
      context.moveTo(x, y);
      context.lineTo(x + Math.cos(angle) * 43, y + Math.sin(angle) * 43);
      context.stroke();
    }
  }
  context.lineWidth = 5;
  context.beginPath();
  context.moveTo(...rear);
  context.lineTo(...bracket);
  context.lineTo(...seat);
  context.lineTo(...rear);
  context.moveTo(...seat);
  context.lineTo(...head);
  context.lineTo(...crown);
  context.lineTo(...bracket);
  context.moveTo(...crown);
  context.lineTo(...front);
  context.moveTo(...head);
  context.lineTo(429, 187);
  context.moveTo(417, 187);
  context.lineTo(446, 184);
  context.moveTo(...bracket);
  context.lineTo(398, 289);
  context.stroke();
  context.lineWidth = 7;
  context.beginPath();
  context.moveTo(351, 201);
  context.lineTo(381, 199);
  context.moveTo(391, 290);
  context.lineTo(405, 289);
  context.stroke();

  // The player's controls, in no site's colours.
  const shade = context.createLinearGradient(0, 340, 0, height);
  shade.addColorStop(0, "rgba(0, 0, 0, 0)");
  shade.addColorStop(1, "rgba(0, 0, 0, 0.72)");
  context.fillStyle = shade;
  context.fillRect(0, 340, width, height - 340);
  context.fillStyle = "rgba(255, 255, 255, 0.28)";
  context.beginPath();
  context.roundRect(20, 404, width - 40, 4, 2);
  context.fill();
  context.fillStyle = "#ffffff";
  context.beginPath();
  context.roundRect(20, 404, 26, 4, 2);
  context.fill();
  context.beginPath();
  context.arc(46, 406, 6, 0, TAU);
  context.fill();
  context.beginPath();
  context.moveTo(24, 420);
  context.lineTo(24, 438);
  context.lineTo(39, 429);
  context.fill();
  context.font = `500 13px ${SANS}`;
  context.textBaseline = "middle";
  context.fillText("0:02 / 9:56", 54, 429.5);
  // Subtitles (on), settings and full screen.
  context.strokeStyle = "#ffffff";
  context.lineWidth = 1.8;
  context.beginPath();
  context.roundRect(696, 421, 24, 17, 3.5);
  context.stroke();
  context.font = `700 9px ${SANS}`;
  context.fillText("CC", 701.5, 430);
  context.fillStyle = "#8ab4f8";
  context.fillRect(697, 441, 22, 2.5);
  context.beginPath();
  context.arc(742, 429.5, 6.5, 0, TAU);
  context.stroke();
  context.beginPath();
  for (const [x, y, dx, dy] of [
    [762, 422, 1, 1],
    [778, 422, -1, 1],
    [762, 437, 1, -1],
    [778, 437, -1, -1],
  ]) {
    context.moveTo(x + dx * 5, y);
    context.lineTo(x, y);
    context.lineTo(x, y + dy * 5);
  }
  context.stroke();
}

/** A line of translated subtitles, in the look the extension gives them on the player. */
function subtitle(text) {
  const font = `500 31px ${SANS}`;
  const probe = document.createElement("canvas").getContext("2d");
  probe.font = font;
  const width = Math.ceil(probe.measureText(text).width) + 32;
  const height = 50;
  return plate(
    width,
    height,
    (context) => {
      context.beginPath();
      context.roundRect(0, 0, width, height, 6);
      context.fillStyle = "rgba(8, 8, 8, 0.78)";
      context.fill();
      context.font = font;
      context.fillStyle = "#ffffff";
      context.textAlign = "center";
      context.textBaseline = "middle";
      context.fillText(text, width / 2, height / 2 + 1.5);
    },
    { fog: false },
  );
}

/** The picture `map` on a flat shape with rounded corners. */
function roundedPicture(width, height, radius, map) {
  const shape = new THREE.Shape();
  const w = width / 2;
  const h = height / 2;
  shape.moveTo(-w + radius, -h);
  shape.lineTo(w - radius, -h);
  shape.absarc(w - radius, -h + radius, radius, -Math.PI / 2, 0, false);
  shape.lineTo(w, h - radius);
  shape.absarc(w - radius, h - radius, radius, 0, Math.PI / 2, false);
  shape.lineTo(-w + radius, h);
  shape.absarc(-w + radius, h - radius, radius, Math.PI / 2, Math.PI, false);
  shape.lineTo(-w, -h + radius);
  shape.absarc(-w + radius, -h + radius, radius, Math.PI, Math.PI * 1.5, false);
  const geometry = new THREE.ShapeGeometry(shape, 16);
  const uv = geometry.attributes.uv;
  for (let index = 0; index < uv.count; index += 1) {
    uv.setXY(index, uv.getX(index) / width + 0.5, uv.getY(index) / height + 0.5);
  }
  return new THREE.Mesh(geometry, new THREE.MeshBasicMaterial({ map, fog: false }));
}

/**
 * A thin line of light through `points`, along which a pulse runs: the uniform `head` in
 * `userData.uniforms` is where the pulse is, from 0 at the line's start to 1 at its end.
 */
function wire(points, color) {
  const material = new THREE.ShaderMaterial({
    uniforms: { head: { value: -1 }, tint: { value: new THREE.Color(color) } },
    vertexShader: /* glsl */ `
      varying float along;
      void main() {
        along = uv.x;
        gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
      }`,
    fragmentShader: /* glsl */ `
      uniform float head;
      uniform vec3 tint;
      varying float along;
      void main() {
        float ends = smoothstep(0.0, 0.06, along) * smoothstep(1.0, 0.94, along);
        // A comet: sharp at its front, with a tail behind it.
        float behind = head - along;
        float pulse = behind > 0.0 ? exp(-behind * 7.0) : exp(behind * 70.0);
        gl_FragColor = vec4(tint * (0.16 + 3.4 * pulse) * ends, 1.0);
      }`,
    transparent: true,
    depthWrite: false,
    blending: THREE.AdditiveBlending,
  });
  const curve = new THREE.CatmullRomCurve3(points, false, "catmullrom", 0.5);
  const mesh = new THREE.Mesh(new THREE.TubeGeometry(curve, 160, 0.02, 8, false), material);
  mesh.userData.uniforms = material.uniforms;
  return mesh;
}

export const picture = {
  width: 1280,
  // Tall enough for the panel to be read: its text is small.
  height: 720,
  seconds: 8,
  fps: 12.5,
  radius: 28,
  quality: 62,

  async build(stage) {
    const [panelMap] = await Promise.all([
      new THREE.TextureLoader().loadAsync(new URL("../panel.png", import.meta.url).href),
      loadFonts(),
    ]);
    panelMap.colorSpace = THREE.SRGBColorSpace;
    panelMap.anisotropy = 16;
    panelMap.repeat.set(1 / LINES.length, 1);

    const scene = new THREE.Scene();
    scene.background = backdrop(stage.aspect, {
      top: "#04060d",
      bottom: "#090e1e",
      glows: [
        { x: 0.26, y: 0.24, radius: 0.46, color: [70, 110, 255], alpha: 0.24 },
        { x: 0.6, y: 0.12, radius: 0.3, color: [255, 176, 56], alpha: 0.16 },
        { x: 0.86, y: 0.3, radius: 0.36, color: [96, 70, 220], alpha: 0.16 },
      ],
    });
    scene.environment = stage.environment;
    scene.environmentIntensity = 0.5;
    scene.fog = new THREE.Fog(0x070b18, 16, 40);

    const camera = new THREE.PerspectiveCamera(28, stage.aspect, 0.1, 90);

    const key = new THREE.DirectionalLight(0xffffff, 1.0);
    key.position.set(-3, 6, 9);
    const rim = new THREE.DirectionalLight(0x6f8cff, 1.4);
    rim.position.set(-7, 4, -7);
    scene.add(key, rim);

    const casing = new THREE.MeshPhysicalMaterial({
      color: 0x0c101c,
      roughness: 0.3,
      metalness: 0.5,
      clearcoat: 1,
      clearcoatRoughness: 0.2,
    });

    // The player: a dark slab with the video on it, and the subtitles in front of the video.
    const player = new THREE.Group();
    player.add(new THREE.Mesh(slab(8.16, 4.66, 0.24, 0.16, 0.035), casing));
    const video = plate(800, 450, drawVideo, { density: 2.5, fog: false, opaque: true });
    video.position.z = 0.125;
    player.add(video);
    const subtitles = LINES.map((text) => {
      const made = subtitle(text);
      made.position.set(0, SUBTITLES.y, SUBTITLES.z);
      made.material.opacity = 0;
      player.add(made);
      return made;
    });
    player.scale.setScalar(0.75);
    player.position.set(-2.2, 0.2, 0);
    player.rotation.y = 0.22;
    scene.add(player);

    // The panel, nearer and to the right, turned towards the player.
    const panel = new THREE.Group();
    const size = { width: PANEL.width / PIXELS, height: PANEL.height / PIXELS };
    const frame = new THREE.MeshStandardMaterial({ color: 0x0c101c, roughness: 0.55, metalness: 0.4 });
    panel.add(new THREE.Mesh(slab(size.width + 0.1, size.height + 0.1, 0.14, 0.16, 0.03), frame));
    const face = roundedPicture(size.width, size.height, 0.12, panelMap);
    face.position.z = 0.075;
    panel.add(face);
    // Where the saved translation that shows is pressed: a ring of light at every change.
    const pressed = new THREE.Vector3(
      -size.width / 2 + PANEL.pressed.x / PIXELS,
      size.height / 2 - PANEL.pressed.y / PIXELS,
      0.1,
    );
    const press = halo(0x8ab4f8, 1, 0);
    press.position.copy(pressed);
    panel.add(press);
    panel.scale.setScalar(1.05);
    panel.position.set(4.95, 0, 1.5);
    panel.rotation.y = -0.26;
    scene.add(panel);

    // Between them, the bulb: lit while the panel is connected to utmax-mcp.
    const lamp = bulb();
    lamp.scale.setScalar(0.62);
    lamp.position.set(2.15, 1.95, 0.9);
    lamp.rotation.z = -0.14;
    scene.add(lamp);

    // The way of a click: a wire from the pressed translation, through the foot of the bulb,
    // to the subtitles on the player.
    scene.updateMatrixWorld(true);
    const from = panel.localToWorld(pressed.clone().add(new THREE.Vector3(-0.62, 0, 0.05)));
    const foot = lamp.localToWorld(new THREE.Vector3(0, -2.3, 0));
    const to = player.localToWorld(new THREE.Vector3(2.0, SUBTITLES.y + 0.02, SUBTITLES.z + 0.05));
    const signal = wire(
      [
        from,
        new THREE.Vector3(foot.x + 1.0, foot.y + 0.75, foot.z + 0.7),
        foot,
        new THREE.Vector3(foot.x - 0.75, foot.y - 0.95, foot.z + 0.25),
        to,
      ],
      0x9fc0ff,
    );
    scene.add(signal);

    const random = seeded(41);
    const names = NAMES.map((text, index) => {
      const made = line(text, {
        size: 34,
        weight: 600,
        color: index % 3 === 0 ? "#ffcf4d" : "#9db9f5",
      });
      // Left of the panel, which would hide them.
      const row = NAMES.length / 2;
      const rest = {
        x: -7.8 + (index % row) * 1.97 + random() * 1.1,
        y: (index < row ? 4.3 : -5.1) + random() * 1.5,
        z: -7 - random() * 7,
        offset: random(),
      };
      made.position.set(rest.x, rest.y, rest.z);
      made.material.opacity = 0.42;
      made.userData.rest = rest;
      scene.add(made);
      return made;
    });

    const specks = dust({
      count: 240,
      center: new THREE.Vector3(0.5, 0, -3),
      size: new THREE.Vector3(36, 13, 20),
      color: 0xbfd0ff,
      seed: 23,
    });
    scene.add(specks);
    const buffer = new THREE.Vector2();

    return {
      scene,
      camera,
      bloom: { strength: 0.5, radius: 0.7, threshold: 1 },

      update(phase) {
        const { pointer } = stage;
        camera.position.set(
          1.0 + wave(phase) * 0.8 + pointer.x * 2.4,
          0.3 + wave(phase, 1, 0.25) * 0.2 - pointer.y * 0.9,
          15.5,
        );
        camera.lookAt(1.0, 0, 0);

        // One language after the other: the panel changes, the click runs along the wire
        // through the bulb, which flares as it passes, and its line shows on the player.
        const turn = phase * LINES.length;
        const showing = Math.floor(turn) % LINES.length;
        const since = turn - Math.floor(turn);
        panelMap.offset.x = showing / LINES.length;
        press.material.opacity = 0.8 * (1 - smooth(0, 0.2, since));
        press.scale.setScalar(0.4 + since * 5);
        // At an even pace, and on past the wire's end, so that its tail leaves too.
        signal.userData.uniforms.head.value = -0.05 + ((since - 0.02) / 0.28) * 1.25;
        const flare = Math.exp(-(((since - 0.15) / 0.06) ** 2));
        subtitles.forEach((made, index) => {
          const on = index === showing ? smooth(0.27, 0.36, since) * (1 - smooth(0.95, 1, since)) : 0;
          made.material.opacity = on;
          made.position.y = SUBTITLES.y - (1 - smooth(0.27, 0.4, since)) * 0.07;
          made.visible = on > 0;
        });

        lamp.userData.glow(
          1 + 0.07 * wave(phase, 2, 0.3) + 0.03 * wave(phase, 5, 0.6) + 0.3 * flare,
        );
        for (const made of names) {
          const { y, offset } = made.userData.rest;
          made.position.y = y + wave(phase, 1, offset) * 0.18;
        }
        specks.userData.update(phase, stage.renderer.getDrawingBufferSize(buffer).y);
      },
    };
  },
};
