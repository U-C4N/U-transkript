/**
 * The client of the bridge inside utmax-mcp: HTTP and JSON on 127.0.0.1.
 *
 * Every request carries the header X-Utmax-Extension: 1, which the bridge requires.
 */

export const DEFAULT_PORT = 47813;
export const PROTOCOL = 1;

const HEADER = "X-Utmax-Extension";

/** A request the bridge refused, or one that did not reach it (status 0). */
export class BridgeError extends Error {
  constructor(message, { suggestion = null, status = 0 } = {}) {
    super(message);
    this.name = "BridgeError";
    this.suggestion = suggestion;
    this.status = status;
  }
}

/**
 * Whether the failure `error` may pass by itself, so the request is worth sending again: no
 * answer (status 0), or a failure of utmax-mcp or of YouTube behind it (5xx). A refusal (4xx)
 * stays until something changes.
 */
export function mayPass(error) {
  return error instanceof BridgeError && (error.status === 0 || error.status >= 500);
}

/**
 * A client for the bridge on `port`.
 *
 * status() never throws: it gives { connected: true, status } when utmax answered, and
 * { connected: false, status: null } for anything else. video(), addJob() and cancelJob()
 * give the parsed answer or throw a BridgeError. subtitles() gives the answer of
 * GET /v1/videos/{id}/subtitles, or null when the server has no such route (an older
 * utmax-mcp answers 404), and throws a BridgeError for anything else that fails.
 * translations() does the same for GET /v1/videos/{id}/translations, the video's saved
 * translations.
 */
export function createBridge({ port = DEFAULT_PORT, fetch = globalThis.fetch, timeoutMs = 3000 } = {}) {
  const base = `http://127.0.0.1:${port}`;

  async function send(method, path, body) {
    const headers = { [HEADER]: "1" };
    const init = { method, headers };
    if (method === "POST") {
      headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(body ?? {});
    }
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    init.signal = controller.signal;
    try {
      const response = await fetch(`${base}${path}`, init);
      let parsed;
      try {
        parsed = await response.json();
      } catch {
        parsed = undefined;
      }
      return { status: response.status, ok: response.ok, body: parsed };
    } finally {
      clearTimeout(timer);
    }
  }

  async function call(method, path, body) {
    let answer;
    try {
      answer = await send(method, path, body);
    } catch {
      throw new BridgeError(`utmax-mcp did not answer on port ${port}.`, {
        suggestion: "Start your AI assistant with the utmax MCP server.",
      });
    }
    if (answer.ok && answer.body !== undefined) {
      return answer.body;
    }
    const error = answer.body?.error;
    if (error && typeof error.message === "string") {
      throw new BridgeError(error.message, {
        suggestion: error.suggestion ?? null,
        status: answer.status,
      });
    }
    throw new BridgeError(`utmax-mcp answered with HTTP ${answer.status}.`, {
      status: answer.status,
    });
  }

  /** The answer of GET `path`, or null when the server has no such route (404). */
  async function optional(path) {
    try {
      return await call("GET", path);
    } catch (error) {
      if (error instanceof BridgeError && error.status === 404) {
        return null;
      }
      throw error;
    }
  }

  return {
    async status() {
      try {
        const answer = await send("GET", "/v1/status");
        const body = answer.body;
        if (answer.status === 200 && body && typeof body === "object" && body.name === "utmax") {
          return { connected: true, status: body };
        }
      } catch {
        // Not reachable, timed out, or not JSON: not connected.
      }
      return { connected: false, status: null };
    },
    video(videoId) {
      return call("GET", `/v1/videos/${encodeURIComponent(videoId)}`);
    },
    addJob(body) {
      return call("POST", "/v1/jobs", body);
    },
    cancelJob(id) {
      return call("POST", `/v1/jobs/${encodeURIComponent(id)}/cancel`);
    },
    subtitles(videoId) {
      return optional(`/v1/videos/${encodeURIComponent(videoId)}/subtitles`);
    },
    translations(videoId) {
      return optional(`/v1/videos/${encodeURIComponent(videoId)}/translations`);
    },
  };
}
