/** The toolbar icons: a lit bulb while connected to utmax-mcp, a grey one while not. */

const SIZES = [16, 32, 48, 128];

/** The icon set for chrome.action.setIcon({ path }). */
export function iconPaths(connected) {
  const state = connected ? "on" : "off";
  return Object.fromEntries(SIZES.map((size) => [size, `icons/${state}-${size}.png`]));
}
