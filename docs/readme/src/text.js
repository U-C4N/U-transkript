/**
 * Text for the scenes: flat text drawn on a canvas and shown on a plane, and the outline font
 * of the 3D title.
 *
 * The fonts come from Fontsource on cdn.jsdelivr.net, at pinned versions (all under the SIL
 * Open Font License). Scripts they lack, such as Japanese or Arabic, fall back to the system's.
 */

import * as THREE from "three";
import { Font } from "three/addons/loaders/FontLoader.js";
import { TTFLoader } from "three/addons/loaders/TTFLoader.js";

const FONTS = "https://cdn.jsdelivr.net/npm";
const INTER = `${FONTS}/@fontsource-variable/inter@5.3.2/files`;
const MONO_FILES = `${FONTS}/@fontsource-variable/jetbrains-mono@5.3.1/files`;
const TITLE = `${FONTS}/@fontsource/sora@5.3.1/files/sora-latin-800-normal.woff`;

const LATIN =
  "U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+0304,U+0308,U+0329," +
  "U+2000-206F,U+20AC,U+2122,U+2191,U+2193,U+2212,U+2215,U+FEFF,U+FFFD";
const LATIN_EXT =
  "U+0100-02BA,U+02BD-02C5,U+02C7-02CC,U+02CE-02D7,U+02DD-02FF,U+0304,U+0308,U+0329," +
  "U+1D00-1DBF,U+1E00-1E9F,U+1EF2-1EFF,U+2020,U+20A0-20AB,U+20AD-20C0,U+2113,U+2C60-2C7F," +
  "U+A720-A7FF";

const FACES = [
  ["Inter", `${INTER}/inter-latin-wght-normal.woff2`, "100 900", LATIN],
  ["Inter", `${INTER}/inter-latin-ext-wght-normal.woff2`, "100 900", LATIN_EXT],
  ["JetBrains Mono", `${MONO_FILES}/jetbrains-mono-latin-wght-normal.woff2`, "100 800", LATIN],
];

export const SANS =
  '"Inter", "Segoe UI", system-ui, -apple-system, "Noto Sans", "Helvetica Neue", sans-serif';
export const MONO = '"JetBrains Mono", ui-monospace, "Cascadia Mono", Consolas, monospace';

/** One world unit is this many CSS pixels of a drawn plate. */
export const PIXELS = 100;

let faces = null;

/** Loads the fonts of the flat text; drawing before it is done would use the fallbacks. */
export function loadFonts() {
  faces ??= Promise.all(
    FACES.map(async ([family, url, weight, unicodeRange]) => {
      const face = new FontFace(family, `url(${url}) format("woff2")`, { weight, unicodeRange });
      document.fonts.add(face);
      await face.load();
    }),
  );
  return faces;
}

let title = null;

/** The outline font of the 3D title. */
export function loadTitleFont() {
  title ??= new TTFLoader().loadAsync(TITLE).then((outlines) => new Font(outlines));
  return title;
}

/**
 * A plane that shows what `draw(context, width, height)` paints on a canvas of `width` by
 * `height` CSS pixels. The plane is `width / PIXELS` wide in the world. An `opaque` plate
 * has no see-through parts, and hides what is behind it.
 */
export function plate(
  width,
  height,
  draw,
  { density = 3, opacity = 1, fog = true, opaque = false } = {},
) {
  const canvas = document.createElement("canvas");
  canvas.width = Math.ceil(width * density);
  canvas.height = Math.ceil(height * density);
  const context = canvas.getContext("2d");
  context.scale(density, density);
  draw(context, width, height);
  const map = new THREE.CanvasTexture(canvas);
  map.colorSpace = THREE.SRGBColorSpace;
  map.anisotropy = 16;
  const material = new THREE.MeshBasicMaterial({
    map,
    transparent: !opaque,
    depthWrite: opaque,
    opacity,
    fog,
  });
  const mesh = new THREE.Mesh(new THREE.PlaneGeometry(width / PIXELS, height / PIXELS), material);
  mesh.userData.size = { width: width / PIXELS, height: height / PIXELS };
  return mesh;
}

/** The width of `text` in CSS pixels when drawn with `font`. */
export function measure(text, font, spacing = 0) {
  const context = measure.context ?? document.createElement("canvas").getContext("2d");
  measure.context = context;
  context.font = font;
  context.letterSpacing = `${spacing}px`;
  return context.measureText(text).width;
}

/** A plate with one line of text, as large as the text. */
export function line(
  text,
  { size = 24, weight = 500, color = "#ffffff", family = SANS, spacing = 0, opacity = 1, fog = true } = {},
) {
  const font = `${weight} ${size}px ${family}`;
  const width = Math.ceil(measure(text, font, spacing)) + 8;
  const height = Math.ceil(size * 1.5);
  return plate(
    width,
    height,
    (context) => {
      context.font = font;
      context.letterSpacing = `${spacing}px`;
      context.fillStyle = color;
      context.textBaseline = "middle";
      context.fillText(text, 4, height / 2 + size * 0.04);
    },
    { opacity, fog },
  );
}
