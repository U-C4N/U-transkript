# The README's pictures

The pictures in the project's README are [Three.js](https://threejs.org/) scenes. GitHub and
PyPI run no JavaScript in a README, so the scenes are rendered to files and the README shows
the files:

| File | What it shows |
|---|---|
| `hero.webp` | the banner: an animation, 1280 × 480, 8 seconds at 15 frames a second |
| `extension.webp` | the Chrome extension: an animation, 1280 × 720, 8 seconds at 12.5 frames a second |
| `architecture.webp` | how the parts fit together: a still, 2560 × 1600 |
| `panel.png` | the extension's panel in four states, side by side; `extension.webp` shows it |

The README names them by their full address on `raw.githubusercontent.com`, because it is
also the project's page on PyPI. So a picture changes there when it is on `main`.

## Render them

```bash
node docs/readme/render.mjs                    # every picture
node docs/readme/render.mjs panel extension    # only the named ones
node docs/readme/render.mjs hero --still 40    # frame 40 as a PNG, to look at while working
node docs/readme/render.mjs --serve            # only serve the live page
```

It needs Node 22 or newer, Chrome (or Edge), ffmpeg and the network, and no packages.
`CHROME` names another browser binary and `FFMPEG` another ffmpeg. `--out DIR` writes
somewhere else, `--quality Q` sets the WebP quality, and `--keep` keeps the frames.

The script serves this folder on a free port of `127.0.0.1`, starts a headless Chrome, asks
the page for every frame over the DevTools protocol and hands the frames to ffmpeg. A frame
depends on nothing but its number, neither on the clock nor on chance, so the same machine
renders the same file again. What the page writes to its console as a warning or an error is
shown, which is where a shader that does not compile says so.

With `--serve`, open the address it prints: the scenes play there, and the pointer moves the
camera.

## The scenes

| File | What it holds |
|---|---|
| `index.html` | the page: it loads three.js from cdn.jsdelivr.net at a pinned version |
| `src/main.js` | picks the scene the address names, and plays it or gives its frames |
| `src/stage.js` | the renderer, the glow, the loop and the frames |
| `src/kit.js` | what the scenes share: backdrop, dust, the glossy floor, the light bulb, slabs |
| `src/text.js` | text drawn on planes, and the fonts |
| `src/hero.js` | the banner |
| `src/extension.js` | the player with translated subtitles beside the panel |
| `src/architecture.js` | the parts and what uses what |

A scene exports `picture`: its size, its loop and `build(stage)`, which gives the scene, the
camera and `update(phase)`. `update` puts everything where it is at `phase`, from 0 to 1, of
the loop. Every motion makes a whole number of turns per loop, so the loop has no seam. The
stage limits how bright a lamp's mirror image may be on a surface: unlimited, it flashes in
the single frames that happen to hit it.

**The panel** in `extension.webp` is the real one: the script opens `extension/popup.html`
with stand-ins for Chrome's extension API and for the bridge, so no request leaves the page,
and takes a picture of it in each state. It stops when the panel's content is wider than the
panel. After a change to the panel, render `panel` and `extension` again.

**The parts** in `architecture.webp` are written out at the top of `src/architecture.js`.
When the diagram in the README changes, change them too.

## What it uses

Nothing of these is kept in the repository; the page loads them at pinned versions:

- [three.js](https://github.com/mrdoob/three.js) 0.187.0, under the MIT license;
- the fonts Inter, JetBrains Mono and Sora from [Fontsource](https://fontsource.org/), under
  the SIL Open Font License 1.1.

Other scripts, such as Japanese or Arabic, are drawn with the fonts of the machine that
renders, so those few words can look a little different on another machine.
