/**
 * The stage every scene plays on: the renderer, the glow, the loop and the frames.
 *
 * A scene module exports `picture`:
 *
 *   width, height   the picture's size in CSS pixels
 *   seconds, fps    the loop: every motion repeats after `seconds`
 *   still           optional: the picture is one frame, taken at this phase of the loop
 *   density         optional: the picture's pixels per CSS pixel, 2 for a sharp still
 *   radius          the rounding of the picture's corners
 *   quality         the WebP quality render.mjs encodes it with
 *   build(stage)    gives { scene, camera, update(phase), bloom }
 *
 * `update(phase)` puts the scene at `phase`, from 0 to 1, of its loop; nothing else moves it,
 * so frame N is the same picture on every run.
 */

import * as THREE from "three";
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";
import { EffectComposer } from "three/addons/postprocessing/EffectComposer.js";
import { OutputPass } from "three/addons/postprocessing/OutputPass.js";
import { RenderPass } from "three/addons/postprocessing/RenderPass.js";
import { UnrealBloomPass } from "three/addons/postprocessing/UnrealBloomPass.js";

// Frames are rendered at twice the picture's size and scaled down, which smooths every edge.
const SUPERSAMPLE = 2;
const MAX_LIVE_RATIO = 2;
const BLOOM = { strength: 0.6, radius: 0.6, threshold: 1 };
// The brightest a lamp's mirror image may be on any surface, where white is 1.
const GLINT = 2.5;

/**
 * Limits the mirror image of every lamp on the lit materials of `scene`. On a smooth surface
 * it is a point thousands of times brighter than white, which only the frames that happen
 * to hit it show, and the glow makes each of them a flash.
 */
function tameGlints(scene) {
  const limit = GLINT.toFixed(1);
  const done = new Set();
  scene.traverse((object) => {
    for (const material of [object.material].flat()) {
      if (!material?.isMeshStandardMaterial || done.has(material)) {
        continue;
      }
      done.add(material);
      material.onBeforeCompile = (shader) => {
        shader.fragmentShader = shader.fragmentShader.replace(
          "#include <lights_fragment_end>",
          `#include <lights_fragment_end>
          reflectedLight.directSpecular = min(reflectedLight.directSpecular, vec3(${limit}));
          #ifdef USE_CLEARCOAT
            clearcoatSpecularDirect = min(clearcoatSpecularDirect, vec3(${limit}));
          #endif`,
        );
      };
      material.customProgramCacheKey = () => `glint-${limit}`;
    }
  });
}

function roundedPath(context, width, height, radius) {
  context.beginPath();
  context.roundRect(0, 0, width, height, radius);
}

export async function createStage(canvas, picture, { capture = false } = {}) {
  const { width, height } = picture;
  const renderer = new THREE.WebGLRenderer({
    canvas,
    antialias: false,
    powerPreference: "high-performance",
    preserveDrawingBuffer: capture,
  });
  renderer.toneMapping = THREE.NeutralToneMapping;
  renderer.toneMappingExposure = picture.exposure ?? 1;

  const pmrem = new THREE.PMREMGenerator(renderer);
  const environment = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
  pmrem.dispose();

  const stage = {
    renderer,
    environment,
    width,
    height,
    aspect: width / height,
    capture,
    // Where the pointer is over the live scene, from -1 to 1; scenes lean the camera by it.
    pointer: { x: 0, y: 0 },
  };
  const built = await picture.build(stage);
  tameGlints(built.scene);

  const target = new THREE.WebGLRenderTarget(1, 1, { type: THREE.HalfFloatType, samples: 4 });
  const composer = new EffectComposer(renderer, target);
  composer.addPass(new RenderPass(built.scene, built.camera));
  const glow = { ...BLOOM, ...built.bloom };
  const bloom = new UnrealBloomPass(
    new THREE.Vector2(width, height),
    glow.strength,
    glow.radius,
    glow.threshold,
  );
  composer.addPass(bloom);
  composer.addPass(new OutputPass());

  function resize(cssWidth, ratio) {
    const cssHeight = Math.round(cssWidth / stage.aspect);
    renderer.setPixelRatio(ratio);
    renderer.setSize(cssWidth, cssHeight, false);
    composer.setPixelRatio(ratio);
    composer.setSize(cssWidth, cssHeight);
    // The glow is blurred at the picture's own size, so it looks the same at every pixel ratio.
    bloom.setSize(width, height);
    canvas.style.width = `${cssWidth}px`;
    canvas.style.height = `${cssHeight}px`;
  }

  const frames = picture.still === undefined ? Math.round(picture.seconds * picture.fps) : 1;
  const density = picture.density ?? 1;
  const output = document.createElement("canvas");
  output.width = width * density;
  output.height = height * density;
  const context = output.getContext("2d");
  context.imageSmoothingQuality = "high";

  if (capture) {
    resize(width, Math.max(SUPERSAMPLE, density));
  }

  return {
    info: {
      width: output.width,
      height: output.height,
      frames,
      fps: picture.fps,
      quality: picture.quality,
      renderer: rendererName(renderer),
    },

    /** Frame `index` of the loop as a PNG data URL, with the picture's rounded corners. */
    frame(index) {
      built.update(picture.still ?? index / frames);
      composer.render();
      context.clearRect(0, 0, output.width, output.height);
      context.save();
      roundedPath(context, output.width, output.height, (picture.radius ?? 0) * density);
      context.clip();
      context.drawImage(canvas, 0, 0, output.width, output.height);
      context.restore();
      return output.toDataURL("image/png");
    },

    /** Plays the loop in the page, and leans the camera by the pointer. */
    play() {
      const fit = () => {
        const room = Math.max(320, Math.min(width, document.documentElement.clientWidth - 32));
        resize(room, Math.min(window.devicePixelRatio || 1, MAX_LIVE_RATIO));
      };
      fit();
      window.addEventListener("resize", fit);
      const aim = { x: 0, y: 0 };
      canvas.addEventListener("pointermove", (event) => {
        const box = canvas.getBoundingClientRect();
        aim.x = ((event.clientX - box.left) / box.width) * 2 - 1;
        aim.y = ((event.clientY - box.top) / box.height) * 2 - 1;
      });
      canvas.addEventListener("pointerleave", () => {
        aim.x = 0;
        aim.y = 0;
      });
      const tick = (now) => {
        stage.pointer.x += (aim.x - stage.pointer.x) * 0.06;
        stage.pointer.y += (aim.y - stage.pointer.y) * 0.06;
        built.update((now / 1000 / picture.seconds) % 1);
        composer.render();
        requestAnimationFrame(tick);
      };
      requestAnimationFrame(tick);
    },
  };
}

function rendererName(renderer) {
  const gl = renderer.getContext();
  const extension = gl.getExtension("WEBGL_debug_renderer_info");
  return extension ? gl.getParameter(extension.UNMASKED_RENDERER_WEBGL) : "WebGL";
}
