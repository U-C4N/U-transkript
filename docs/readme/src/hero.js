/**
 * The README's banner: the name in 3D beside the lit bulb of the extension's icon, on a glossy
 * floor, with one subtitle cue in many languages above it and the file types beside it.
 */

import * as THREE from "three";
import { TextGeometry } from "three/addons/geometries/TextGeometry.js";
import { backdrop, bulb, dust, floor, seeded, slab, wave } from "./kit.js";
import { line, loadFonts, loadTitleFont, measure, MONO, plate, SANS } from "./text.js";

// One cue, the same timing in every language: translations keep the timing.
const TIMING = "00:00:01,000 --> 00:00:03,200";
const CUES = {
  en: { code: "EN", text: "Hello, and welcome back." },
  tr: { code: "TR", text: "Merhaba, tekrar hoş geldiniz." },
  es: { code: "ES", text: "Hola, bienvenidos de nuevo." },
  ja: { code: "JA", text: "こんにちは、おかえりなさい。" },
  de: { code: "DE", text: "Hallo und willkommen zurück." },
  ar: { code: "AR", text: "مرحبًا، أهلًا بعودتكم.", rtl: true },
};

const WARM = "#ffcf4d";
const COOL = "#8ab4f8";
const ROSE = "#ff9db0";

const FLOOR = -0.8;
// How wide the name is in the world, and where its middle is.
const NAME_WIDTH = 11.9;
const NAME_X = 0.75;
const TURN = 0.13;

/** A subtitle cue as a card: its number and timing, the language, and the line. */
function cueCard({ code, text, rtl = false }, accent) {
  const font = `600 25px ${SANS}`;
  const width = Math.max(340, Math.ceil(measure(text, font)) + 56);
  const height = 112;
  return plate(width, height, (context) => {
    context.beginPath();
    context.roundRect(1, 1, width - 2, height - 2, 18);
    const fill = context.createLinearGradient(0, 0, 0, height);
    fill.addColorStop(0, "rgba(30, 41, 72, 0.9)");
    fill.addColorStop(1, "rgba(14, 20, 40, 0.9)");
    context.fillStyle = fill;
    context.fill();
    context.strokeStyle = "rgba(150, 176, 255, 0.3)";
    context.lineWidth = 1.5;
    context.stroke();

    context.textBaseline = "middle";
    context.font = `500 14px ${MONO}`;
    context.fillStyle = "#7f93c4";
    context.fillText("1", 26, 33);
    context.fillText(TIMING, 46, 33);

    context.font = `700 13px ${MONO}`;
    const badge = Math.ceil(context.measureText(code).width) + 18;
    context.beginPath();
    context.roundRect(width - 24 - badge, 21, badge, 24, 12);
    context.fillStyle = accent;
    context.globalAlpha = 0.16;
    context.fill();
    context.globalAlpha = 1;
    context.fillStyle = accent;
    context.fillText(code, width - 24 - badge + 9, 33.5);

    context.font = font;
    context.fillStyle = "#f3f6ff";
    if (rtl) {
      context.direction = "rtl";
      context.textAlign = "right";
      context.fillText(text, width - 26, 75);
    } else {
      context.fillText(text, 26, 75);
    }
  });
}

const GLOSS = {
  color: 0x18223f,
  roughness: 0.2,
  metalness: 0.4,
  clearcoat: 1,
  clearcoatRoughness: 0.12,
};

/** A file type as a glossy pill with its name on the front. */
function chip(name, color) {
  const group = new THREE.Group();
  const body = new THREE.Mesh(slab(1.3, 0.54, 0.2, 0.27, 0.035), new THREE.MeshPhysicalMaterial(GLOSS));
  const label = line(name, { size: 26, weight: 600, color, family: MONO, fog: false });
  label.position.z = 0.105;
  group.add(body, label);
  return group;
}

/** What the library does, as a pill that stands on the floor: a small lamp and the words. */
function tag(text, color) {
  const font = `600 22px ${SANS}`;
  const words = line(text, { size: 22, weight: 600, color: "#e9eeff", fog: false });
  const width = measure(text, font) / 100 + 0.66;
  const group = new THREE.Group();
  const body = new THREE.Mesh(slab(width, 0.48, 0.18, 0.24, 0.03), new THREE.MeshPhysicalMaterial(GLOSS));
  const lamp = new THREE.Mesh(
    new THREE.SphereGeometry(0.058, 24, 12),
    new THREE.MeshBasicMaterial({ color: new THREE.Color(color).multiplyScalar(2.6) }),
  );
  lamp.position.set(-width / 2 + 0.24, 0, 0.09);
  words.position.set(0.14, 0, 0.095);
  group.add(body, lamp, words);
  group.userData.width = width;
  return group;
}

function word(text, font, materials) {
  const geometry = new TextGeometry(text, {
    font,
    size: 1,
    depth: 0.3,
    curveSegments: 12,
    bevelEnabled: true,
    bevelThickness: 0.034,
    bevelSize: 0.022,
    bevelSegments: 6,
  });
  geometry.computeBoundingBox();
  return new THREE.Mesh(geometry, materials);
}

export const picture = {
  width: 1280,
  height: 480,
  seconds: 8,
  fps: 15,
  radius: 28,
  quality: 64,

  async build(stage) {
    const [font] = await Promise.all([loadTitleFont(), loadFonts()]);
    const scene = new THREE.Scene();
    scene.background = backdrop(stage.aspect, {
      top: "#04060d",
      bottom: "#0a1021",
      glows: [
        { x: 0.2, y: 0.15, radius: 0.34, color: [255, 176, 56], alpha: 0.2 },
        { x: 0.74, y: 0.12, radius: 0.42, color: [70, 110, 255], alpha: 0.26 },
        { x: 0.5, y: 0.36, radius: 0.5, color: [96, 70, 220], alpha: 0.1 },
      ],
    });
    scene.environment = stage.environment;
    scene.environmentIntensity = 0.5;
    scene.fog = new THREE.Fog(0x070b18, 15, 36);

    const camera = new THREE.PerspectiveCamera(27.1, stage.aspect, 0.1, 90);

    // The name: white letters with blue sides, and "max" in the bulb's yellow.
    const white = [
      new THREE.MeshPhysicalMaterial({
        color: 0xe4e9f5,
        roughness: 0.3,
        metalness: 0.05,
        clearcoat: 0.7,
        clearcoatRoughness: 0.2,
      }),
      new THREE.MeshStandardMaterial({ color: 0x2c5fd6, roughness: 0.32, metalness: 0.6 }),
    ];
    const yellow = [
      new THREE.MeshPhysicalMaterial({
        color: 0xffc41f,
        emissive: 0xff8a00,
        emissiveIntensity: 0.22,
        roughness: 0.28,
        metalness: 0.1,
        clearcoat: 0.8,
        clearcoatRoughness: 0.2,
      }),
      new THREE.MeshStandardMaterial({ color: 0xc46f08, roughness: 0.35, metalness: 0.6 }),
    ];
    const first = word("u-transcript", font, white);
    const second = word("max", font, yellow);
    second.position.x = first.geometry.boundingBox.max.x + 0.36;
    const name = new THREE.Group();
    name.add(first, second);
    const width = second.position.x + second.geometry.boundingBox.max.x;
    for (const part of [first, second]) {
      part.position.x -= width / 2;
    }
    // As wide as the picture has room for, whatever the font's own width.
    name.scale.setScalar(NAME_WIDTH / width);
    name.position.set(NAME_X, FLOOR + 0.92, 0);
    name.rotation.y = TURN;
    scene.add(name);

    // Under the name, standing on the floor: what the library does.
    const row = new THREE.Group();
    row.position.set(NAME_X, FLOOR, 0);
    row.rotation.y = TURN;
    let left = -NAME_WIDTH / 2 + 0.02;
    for (const [text, color] of [
      ["YouTube transcripts", WARM],
      ["AI translation", COOL],
      ["downloads", ROSE],
    ]) {
      const made = tag(text, color);
      made.position.set(left + made.userData.width / 2, 0.25, 0.42);
      left += made.userData.width + 0.2;
      row.add(made);
    }
    scene.add(row);

    // The bulb, to the left of the name.
    const lamp = bulb();
    lamp.scale.setScalar(0.86);
    lamp.position.set(-7.4, 1.62, 0.5);
    scene.add(lamp);

    // Light: a key from the front, a cool rim from behind, and the bulb's own.
    const key = new THREE.DirectionalLight(0xffffff, 1.0);
    key.position.set(-3, 6, 9);
    const rim = new THREE.DirectionalLight(0x6f8cff, 2.6);
    rim.position.set(7, 4, -7);
    // A small light that passes along the name once per loop and glints on its edges.
    const glint = new THREE.PointLight(0xdfe8ff, 0, 9, 1.4);
    scene.add(key, rim, glint);

    // The cue in many languages, above and behind the name.
    const cards = [
      ["en", -3.9, 2.75, -2.2, 0.18, COOL],
      ["tr", 2.2, 3.05, -3.8, -0.05, WARM],
      ["ja", 8.6, 3.55, -5.6, -0.26, COOL],
      ["es", -10.4, 4.25, -7.5, 0.3, WARM],
      ["de", 5.2, 4.75, -10.5, -0.14, COOL],
      ["ar", -2.6, 4.55, -9.5, 0.1, WARM],
    ].map(([language, x, y, z, turn, accent], index) => {
      const card = cueCard(CUES[language], accent);
      card.position.set(x, y, z);
      card.rotation.y = turn;
      card.userData.rest = { y, turn, offset: index / 6 };
      scene.add(card);
      return card;
    });

    // The file types, to the right of the name.
    const chips = [
      [".mp4", ROSE, 8.35, 1.95, 0.2, -0.34],
      [".mp3", ROSE, 8.8, 1.08, 0.7, -0.4],
      [".srt", WARM, 8.3, 0.22, 0.35, -0.3],
    ].map(([label, color, x, y, z, turn], index) => {
      const made = chip(label, color);
      made.position.set(x, y, z);
      made.rotation.set(0.05, turn, 0);
      made.userData.rest = { y, turn, offset: 0.13 + index * 0.31 };
      scene.add(made);
      return made;
    });

    scene.add(floor(stage, { y: FLOOR, tint: 0x8590b0, blur: 4 }));

    const specks = dust({
      count: 240,
      center: new THREE.Vector3(0, 2.4, -3),
      size: new THREE.Vector3(34, 6.4, 20),
      color: 0xbfd0ff,
      seed: 11,
    });
    scene.add(specks);

    const random = seeded(3);
    const flicker = Array.from({ length: 3 }, () => random());
    const buffer = new THREE.Vector2();

    return {
      scene,
      camera,
      bloom: { strength: 0.5, radius: 0.7, threshold: 1 },

      update(phase) {
        const { pointer } = stage;
        camera.position.set(
          0.5 + wave(phase) * 1.2 + pointer.x * 2.4,
          1.1 + wave(phase, 1, 0.25) * 0.16 - pointer.y * 0.8,
          15.5,
        );
        camera.lookAt(0.5, 0.42, 0);

        // From the name's left end to its right; dark at both ends, so the loop has no seam.
        glint.position.set(NAME_X - 7.5 + phase * 15, 0.9, 2.6);
        glint.intensity = 1.5 * Math.sin(Math.PI * phase) ** 2;

        lamp.position.y = 1.62 + wave(phase, 1, 0.1) * 0.08;
        lamp.rotation.z = 0.2 + wave(phase, 1, 0.4) * 0.035;
        lamp.rotation.x = wave(phase, 1, 0.7) * 0.04;
        lamp.userData.glow(
          1 + 0.07 * wave(phase, 2, flicker[0]) + 0.035 * wave(phase, 5, flicker[1]),
        );

        for (const card of cards) {
          const { y, turn, offset } = card.userData.rest;
          card.position.y = y + wave(phase, 1, offset) * 0.14;
          card.rotation.y = turn + wave(phase, 1, offset + 0.3) * 0.035;
        }
        for (const made of chips) {
          const { y, turn, offset } = made.userData.rest;
          made.position.y = y + wave(phase, 1, offset) * 0.1;
          made.rotation.y = turn + wave(phase, 1, offset + 0.2) * 0.12;
          made.rotation.z = wave(phase, 1, offset + 0.5) * 0.05;
        }
        specks.userData.update(phase, stage.renderer.getDrawingBufferSize(buffer).y);
      },
    };
  },
};
