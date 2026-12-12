# Chrome Extension and Bridge (M14) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Chrome extension whose panel downloads the YouTube video in the current tab as MP4 or MP3, with the video's own or translated subtitles, through a local bridge inside `utmax-mcp`; the assistant translates through two new MCP tools.

**Architecture:** `utmax-mcp` gains a job board (queue, states, two worker threads), a desk that hands translation batches of the library's own engine to the assistant, and a loopback HTTP bridge that the extension polls. The extension is a Manifest V3 popup plus a service worker, with all logic in small ES modules that Node can test.

**Tech Stack:** Python ≥ 3.11 standard library (`http.server`, `threading`, `queue`), the MCP SDK and anyio only in `server.py`; plain JavaScript ES modules, `node --test`.

**Spec:** `docs/design/2026-12-12-chrome-extension-design.md`. Read it before any task; it wins where this plan is silent.

## Global Constraints

- `src/utmax`: standard library only. `files.py`, `assistant.py`, `jobs.py` and `bridge.py` import neither the MCP SDK nor pydantic; only `server.py` does.
- `utmax.mcp` modules import utmax through `utmax`, `utmax.errors`, `utmax.models`, `utmax.providers` and `utmax.core.*`; never `utmax.adapters`, `utmax.services` or `utmax.compat` (`tests/mcp/test_package.py` enforces it).
- The library never prints; nothing is written to stdout. Loggers: `utmax.mcp`, `utmax.mcp.jobs`, `utmax.mcp.bridge`.
- `mypy --strict`, `ruff check`, `ruff format`, absolute imports, line length 100, English everywhere, docstrings in the plain style of `server.py`.
- Tests are offline. No test binds port 47813; tests use port 0. `Config()` opens no socket.
- Exact values: port `47813`; protocol `1`; request header `X-Utmax-Extension: 1`; body limit `65536` bytes; jobs kept `20`; `extension_next` default wait `1500` s; heartbeat `15` s; wait for the next batch in `extension_deliver` `3` s; listening grace `120` s; handed-out window `600` s; assistant batches `batch_items=100`, `batch_chars=8000`, `concurrency=1`; job states `queued`, `waiting_for_assistant`, `translating`, `downloading`, `done`, `failed`, `cancelled`.
- Extension: Manifest V3, ES modules, no packages, no build step, no content script. Permissions exactly `activeTab`, `alarms`, `storage`; host permission exactly `http://127.0.0.1/*`. All text English.
- Text files are UTF-8 with `\n` line endings.
- Work on the branch `m14-chrome-extension`. Commit only your task's files, by path. Never push.

## Review Focus

Failure modes the spec implies but does not spell out. Each has a test in the task that owns the code.

1. **A double click on "Download"** must not make two jobs that write the same file: an equal unfinished job is returned instead (Task 5, `test_a_second_equal_job_is_the_first_one`).
2. **Another program answers on the port**, or the server dies while the panel is open: the bulb goes off and nothing breaks (Task 4, `status reports not connected for anything that is not utmax`; `a lost connection clears the jobs`).
3. **Real YouTube links**: `&list=`, `&t=`, `m.` and `music.` hosts, `youtu.be/ID?si=`, and pages that are not a video (Task 4, `videoIdFromUrl` table).
4. **Stale translation work**: answering the same work twice, or work of a cancelled job, must not corrupt the next batch or reach the assistant (Task 2, `test_answering_twice_is_work_gone`, `test_a_cancelled_job_ends_the_wait_and_is_never_handed_out`; Task 8, `test_deliver_needs_items_or_error`).
5. **Titles that are not ASCII** cross the bridge unchanged, with a byte-accurate `Content-Length` (Task 6, `test_non_ascii_titles_survive`).

## File Structure

| File | Responsibility |
|---|---|
| `src/utmax/mcp/config.py` (modify) | adds `extension_port` |
| `src/utmax/mcp/files.py` (new) | file helpers shared by the tools and the jobs, moved out of `server.py` |
| `src/utmax/mcp/assistant.py` (new) | `WorkDesk`, `Work`, `AssistantTranslator`: translation batches for the assistant |
| `src/utmax/mcp/jobs.py` (new) | `JobBoard`: jobs, states, the two worker threads, the status and video answers |
| `src/utmax/mcp/bridge.py` (new) | `Bridge`: the loopback HTTP server, its refusal rules and routes |
| `src/utmax/mcp/server.py` (modify) | wiring, lifespan, `extension_next`, `extension_deliver`, instructions |
| `extension/manifest.json`, `package.json`, `languages.json`, `icons/*.png` | the extension's data |
| `extension/lib/{video,bridge,choices,view,icons}.js` | logic without the browser |
| `extension/popup.{html,css,js}`, `extension/background.js` | the panel and the service worker |
| `extension/tests/*.test.js` | `node --test` |
| `scripts/extension_icons.py` | draws the icons |
| `tests/mcp/test_{files,assistant,jobs,bridge,extension_tools}.py`, `tests/test_extension_files.py` | Python tests |
| `README.md`, `CHANGELOG.md`, `CLAUDE.md`, `CONTRIBUTING.md`, `docs/extension-checklist.md`, `.github/workflows/ci.yml`, `pyproject.toml` | docs, CI, sdist |

## How Every Task Runs

Commands, from the repository root (uv and git are not on `PATH` on this machine):

- Python: `C:/Python315/python.exe -m uv run pytest <files> -q`, `... -m uv run ruff check <files>`, `... -m uv run ruff format <files>`, `... -m uv run mypy`
- JavaScript: `node --test "extension/tests/*.test.js"`
- git: `ls -d ~/AppData/Local/GitHubDesktop/app-*/resources/app/git/cmd/git.exe | tail -1`

Each task follows the same steps:

- [ ] **Step 1:** Write the task's tests as listed (names and assertions are fixed; fixtures are yours).
- [ ] **Step 2:** Run them and see them fail for the right reason (the missing module or name).
- [ ] **Step 3:** Implement the interfaces of the task's **Produces** block.
- [ ] **Step 4:** Run the task's tests until they pass, then the neighbouring suite named in the task.
- [ ] **Step 5:** `ruff check`, `ruff format` and `mypy` are clean for your files (other tasks may run at the same time: judge only your own files, and run only your own tests).
- [ ] **Step 6:** Commit your files by path, subject in the repository's style (`feat:`, `test:`, `docs:`, `ci:`), with a body that says why.

---

### Task 1: Settings and shared file helpers

**Files:**
- Modify: `src/utmax/mcp/config.py`, `src/utmax/mcp/server.py`
- Create: `src/utmax/mcp/files.py`
- Test: `tests/mcp/test_config.py` (extend), `tests/mcp/test_files.py` (new), `tests/mcp/test_download.py` (follow the moved names)

**Interfaces:**
- Produces:

```python
# config.py
DEFAULT_EXTENSION_PORT = 47813
class Config:  # new field, last
    extension_port: int | None = None  # None: no bridge

# files.py  (moved from server.py: _existing_download, _progress_message, _Counter)
FOLDER_SUGGESTION = "check that UTMAX_DOWNLOAD_DIR names a folder the MCP server can create and write to."
def existing_download(directory: Path, video_id: str, container: Container) -> Path | None: ...
def write_subtitles(directory: Path, transcript: Transcript, format: Literal["srt", "vtt"] = "srt") -> Path: ...
def progress_message(update: Progress) -> str: ...
class Counter:
    def count(self, update: Progress) -> tuple[int, int | None] | None: ...
```

`Config.from_env`: `UTMAX_EXTENSION` unset, empty, `1`, `true`, `yes` or `on` (any case) gives the port; `0`, `false`, `no` or `off` gives `None`; anything else is `InvalidOption`. `UTMAX_EXTENSION_PORT` is an integer from 1 to 65535, else `InvalidOption` whose suggestion names the variable. The module docstring documents both.

`write_subtitles` is the tail of `save_subtitle_file` (make the folder, `"{title} [{id}].{language}.{format}"`, `transcript.save`); `save_subtitle_file` and `tool_errors` now use it and `FOLDER_SUGGESTION`. `server.py` behaves exactly as before.

**Tests:**
- `test_config.py`: `Config().extension_port is None`; `Config.from_env({}).extension_port == 47813`; `"0"`, `"off"`, `"False"`, `" no "` give `None`; `{"UTMAX_EXTENSION_PORT": "5000"}` gives `5000`; off wins over a port; `"maybe"`, port `"0"`, `"65536"`, `"abc"` raise `InvalidOption`.
- `test_files.py`: `existing_download` finds `"{title} [{id}].mp4"` and `"{id}.mp4"`, returns `None` for a missing folder; `write_subtitles` creates the folder and writes `"{title} [{id}].en.srt"`; the `_progress_message` and counter assertions of `test_download.py` move here unchanged.
- Neighbouring suite: `tests/mcp` passes as before.

---

### Task 2: The assistant as a translator

**Files:**
- Create: `src/utmax/mcp/assistant.py`
- Test: `tests/mcp/test_assistant.py`

**Interfaces:**
- Consumes: `utmax.providers.Translator`, `EngineOptions`, `InvalidResponse`; `utmax.core.translate.batching.parse_response(raw, ids)`; `utmax.errors.TranslationError`, `TranslationRefused`.
- Produces:

```python
ASSISTANT = "assistant"
BATCH_ITEMS, BATCH_CHARS = 100, 8000
LISTENING_GRACE, HANDED_OUT_WINDOW = 120.0, 600.0

class WorkGone(LookupError):
    """The work is unknown, already answered, or its job has ended."""

@dataclass(frozen=True, slots=True)
class Work:
    work_id: str
    job_id: str
    video_id: str
    title: str
    cues_done: int
    cues_total: int
    rules: str                 # the engine's system prompt
    request: dict[str, Any]    # the engine's request document, parsed

class WorkDesk:
    def __init__(self, *, clock: Callable[[], float] = time.monotonic) -> None: ...
    def take(self, timeout: float) -> Work | None: ...       # blocks; unanswered work is handed out again
    def answer(self, work_id: str, items: Sequence[Mapping[str, Any]]) -> None: ...  # InvalidResponse, WorkGone
    def fail(self, work_id: str, reason: str) -> None: ...   # WorkGone
    def pending(self) -> int: ...                            # batches waiting, not handed out
    def listening(self) -> bool: ...

class AssistantTranslator(Translator):
    def __init__(self, desk: WorkDesk, *, job_id: str, video_id: str, title: str, cues_total: int,
                 cancel: threading.Event,
                 on_taken: Callable[[], None] | None = None,
                 on_answered: Callable[[int], None] | None = None,   # cues done so far
                 **engine: Unpack[EngineOptions]) -> None: ...
    # name == "assistant"; defaults batch_items=100, batch_chars=8000, concurrency=1
    def generate_json(self, system: str, prompt: str, schema: Mapping[str, Any]) -> str: ...
```

`generate_json` queues one piece of work and blocks until it is answered. It raises `TranslationError` (provider `"assistant"`) when `cancel` is set while it waits, and `TranslationRefused` with the reason after `fail`. `answer` builds `{"items": [...]}` as JSON (`ensure_ascii=False`), checks it with `parse_response` against the request's ids and, when it fails, leaves the work handed out. Work is handed out in the order it arrived. `listening()` is true while a `take` waits, for 600 s after work was handed out and is unanswered, and for 120 s after the last `take`, `answer` or `fail` returned.

**Tests** (`translator.generate_json` runs on a thread in each):
- `test_a_batch_goes_to_the_assistant_and_comes_back`: `take(1.0)` gives work whose `request["items"] == [{"id": 0, "text": "Hello"}, {"id": 1, "text": "World"}]`, `rules` is the system prompt, `cues_done == 0`, `cues_total == 2`; after `answer(work_id, [{"id": 0, "text": "Merhaba"}, {"id": 1, "text": "Dünya"}])` the thread's result parses to exactly those items.
- `test_take_returns_none_when_nothing_arrives`: `take(0.05) is None`.
- `test_a_wrong_answer_is_refused_and_the_work_stays_out`: an answer without id 1 raises `InvalidResponse`; `take(0.05).work_id` is the same; the right answer is then accepted.
- `test_unanswered_work_is_handed_out_again`: two `take` calls give the same `work_id`.
- `test_answering_twice_is_work_gone`: the second `answer` raises `WorkGone`; the job's next batch gets a new `work_id` and is answered normally.
- `test_a_cancelled_job_ends_the_wait_and_is_never_handed_out`: `cancel.set()` makes the waiting thread raise `TranslationError` within 1 s and `take(0.05) is None`; for work already handed out, `answer` then raises `WorkGone`.
- `test_fail_ends_the_job_with_the_assistants_reason`: `TranslationRefused` whose message holds the reason.
- `test_work_is_handed_out_in_arrival_order_and_pending_counts_the_rest`: two jobs wait, `pending() == 2`; `take` gives the first, `pending() == 1`.
- `test_listening_follows_the_calls` (fake clock): `False` at first; `True` after a `take` returned; `True` at +119 s, `False` at +121 s; with unanswered work `True` at +599 s and `False` at +601 s.
- `test_the_engine_translates_a_whole_transcript_through_the_desk`: `Client.translate(transcript, "tr", model=AssistantTranslator(..., batch_items=2), resegment=False)` on a thread with five cues; answering each batch upper-cased gives a transcript with `translator == "assistant"`, the source timings, upper-cased texts, and `cues_done` of 0, 2, 4 on the three pieces of work.
- `test_the_translator_is_named_assistant_and_asks_one_batch_at_a_time`: `name == "assistant"`, `concurrency == 1`, `batch_items == 100`, `batch_chars == 8000`.

---

### Task 3: The extension's data files

**Files:**
- Create: `extension/manifest.json`, `extension/package.json` (`{"private": true, "type": "module"}`), `extension/languages.json`, `scripts/extension_icons.py`, `extension/icons/{on,off}-{16,32,48,128}.png`
- Test: `tests/test_extension_files.py`

**Interfaces:**
- Produces: `languages.json` is a list of `{"code", "name", "native"}`; `scripts/extension_icons.py` has `render(lit: bool, size: int) -> bytes` (a PNG, standard library only, the same bytes on every run) and writes the eight files when run.
- Manifest: `manifest_version` 3, `name` "utmax", `version` "0.3.0", a one-sentence `description`, `permissions` `["activeTab", "alarms", "storage"]`, `host_permissions` `["http://127.0.0.1/*"]`, `action` with `default_title` "utmax", `default_popup` "popup.html" and `default_icon` the four `off` icons, `icons` the four `on` icons, `background` `{"service_worker": "background.js", "type": "module"}`.
- Icons: a light bulb on a transparent background; lit is a warm yellow, off is grey.

**Tests:**
- `test_the_languages_are_english_and_sixty_more`: 61 entries; the first is `{"code": "en", "name": "English", "native": "English"}`; the names after it are sorted (case-folded); the codes are unique and are exactly the 61 of the spec's section 5.7; every code matches `^[A-Za-z]{2,3}(-[A-Za-z0-9]{1,8})*$`; `utmax.core.languages.english_name(code) == name` for every entry; every `native` is non-empty, and `tr` is "Türkçe", `de` "Deutsch", `ja` "日本語", `ar` "العربية", `zh-Hans` "简体中文", `zh-Hant` "繁體中文".
- `test_the_manifest_asks_for_no_more_than_the_design`: the values above; no `content_scripts` key; `version` matches `^\d+\.\d+\.\d+$`.
- `test_the_icons_are_what_the_script_draws`: the eight files start with the PNG signature, their IHDR size equals the size in their name, each equals `render(lit, size)`, and lit differs from off.

---

### Task 4: The extension's logic

**Files:**
- Create: `extension/lib/video.js`, `bridge.js`, `choices.js`, `view.js`, `icons.js`; `extension/tests/{video,bridge,choices,view,icons}.test.js`
- Test also: `tests/test_extension_files.py` (extend)

**Interfaces:**
- Produces:

```js
// video.js
export function videoIdFromUrl(url)            // -> 11-character id or null

// bridge.js
export const DEFAULT_PORT = 47813, PROTOCOL = 1;
export class BridgeError extends Error {}      // .suggestion, .status
export function createBridge({ port = DEFAULT_PORT, fetch = globalThis.fetch, timeoutMs = 3000 } = {})
// -> { status(), video(videoId), addJob(body), cancelJob(id) }
// status() never throws: { connected: true, status } or { connected: false, status: null }
// the others return the parsed body, or throw BridgeError from {"error": {"message", "suggestion"}}

// choices.js
export const DEFAULTS = { format: "mp4", subtitles: "original", language: "en", port: 47813 };
export function normalizeChoices(stored, languages)   // -> { format, subtitles, language, port }

// icons.js
export function iconPaths(connected)           // -> { 16: "icons/on-16.png", 32: ..., 48: ..., 128: ... } or the off set

// view.js
export const COPY;                             // every string of the panel
export function viewModel({ link, videoId, video, videoError, choices })
// link is what status() returned. Returns:
// { bulb: "on" | "off", bulbLabel, title, notice, canChoose, canOriginal, canDownload,
//   canSubtitlesOnly, subtitles, translation, jobs: [{ id, title, label, percent, message,
//   canCancel, path, error, canRetry }] }
```

Every request goes to `http://127.0.0.1:${port}` with the header `X-Utmax-Extension: 1`, and `Content-Type: application/json` on a POST. `status()` reports `connected: false` for a network error, a status other than 200, a body that is not JSON, and a body whose `name` is not `"utmax"`.

`viewModel` rules:
- Not connected: `bulb` "off", `notice` `COPY.notRunning`, every `can…` false, `jobs` empty, `translation` null.
- Connected with `status.protocol !== 1`: as not connected, with `notice` `COPY.updateExtension` (protocol above 1) or `COPY.updateServer`.
- No `videoId`: `notice` `COPY.openVideo`, controls off; running jobs and the translation line still show.
- `videoError`: `notice` is its message and suggestion; no download.
- `canOriginal` is true when the video has at least one track. `subtitles` is the choice, or "none" when the choice needs a track the video does not have. `canDownload` needs a loaded video, or the choice "none". `canSubtitlesOnly` needs `canOriginal` and a `subtitles` other than "none".
- `translation`: `COPY.translationServer(model)`, `COPY.translationListening` or `COPY.translationNotListening`.
- `jobs`: the newest job of this video, then every other job that is `queued`, `waiting_for_assistant`, `translating` or `downloading`. `percent` is `Math.round(progress * 100)` or null. `canCancel` for those four states. `path` for `done`. `error` is the message and suggestion for `failed`. `canRetry` for `done` with `skipped`.

`COPY`:

| Key | Text |
|---|---|
| `connected` / `notConnected` | "connected" / "not connected" |
| `notRunning` | "utmax-mcp is not running. Start your AI assistant (Claude Code, Codex or Claude Desktop) with the utmax MCP server." |
| `updateExtension` / `updateServer` | "This utmax-mcp is newer than the extension. Update the extension." / "This utmax-mcp is older than the extension. Update utmax-mcp." |
| `openVideo` | "Open a YouTube video." |
| `translationServer(model)` | "Translation: server model " + model |
| `translationListening` | "Translation: assistant is listening" |
| `translationNotListening` | "Translation: assistant is not listening. Say \"serve the utmax extension\" to it." |
| `states` | queued "Queued", waiting_for_assistant "Waiting for the assistant", translating "Translating", downloading "Downloading", done "Done", failed "Failed", cancelled "Cancelled" |
| `already` / `again` | "Already downloaded" (the label of a skipped job) / "Download again" |

**Tests** (`node:test`, `node:assert/strict`):
- `video.test.js`: `https://www.youtube.com/watch?v=dQw4w9WgXcQ`, the same with `&list=PL123&t=30s`, with `v` after another parameter, `https://m.youtube.com/watch?v=…`, `https://music.youtube.com/watch?v=…`, `https://youtu.be/dQw4w9WgXcQ?si=abc`, `/shorts/ID`, `/live/ID`, `/embed/ID` and `https://www.youtube-nocookie.com/embed/ID` give the id; `https://www.youtube.com/`, `/results?search_query=x`, `/@RickAstleyYT`, `/playlist?list=PL123`, `/watch?v=short`, `https://example.com/watch?v=dQw4w9WgXcQ`, `chrome://extensions`, `""` and `undefined` give `null`.
- `bridge.test.js` (a fake `fetch` that records its calls): the URL, method, headers and body of each of the four calls; a custom port; `status reports not connected for anything that is not utmax` (a rejected fetch, HTTP 500, a body that is not JSON, `{"name": "other"}`); an error body becomes a `BridgeError` with `message`, `suggestion` and `status`.
- `choices.test.js`: nothing stored gives `DEFAULTS`; an unknown format, subtitle choice or language falls back to its default; a port outside 1 to 65535 gives 47813.
- `view.test.js`: one test per rule above, with the exact `COPY` strings; `a lost connection clears the jobs`; a skipped job has the label "Already downloaded" and `canRetry`.
- `icons.test.js`: both sets, with exact paths.
- `tests/test_extension_files.py`: `test_the_extension_and_the_server_agree`: `bridge.js` names the port `utmax.mcp.config.DEFAULT_EXTENSION_PORT` and `PROTOCOL = 1`, and `choices.js` the same port.

---

### Task 5: Jobs

**Files:**
- Create: `src/utmax/mcp/jobs.py`
- Test: `tests/mcp/test_jobs.py`

**Interfaces:**
- Consumes: Task 1 (`existing_download`, `write_subtitles`, `progress_message`, `Counter`, `FOLDER_SUGGESTION`), Task 2 (`WorkDesk`, `AssistantTranslator`), `utmax.Client` (`fetch`, `list_tracks`, `translate`, `download`), `utmax.core.languages.english_name`.
- Produces:

```python
PROTOCOL = 1
KEEP = 20
ServerTranslate = Callable[[Transcript, str], Transcript]

class JobBoard:
    def __init__(self, client: Client, directory: Path, desk: WorkDesk, *,
                 translator_name: str | None = None,
                 server_translate: ServerTranslate | None = None) -> None: ...
    def start(self) -> None: ...            # the two worker threads; works again after close()
    def close(self) -> None: ...            # cancels what is not finished, stops the threads
    def status(self) -> dict[str, Any]: ... # the GET /v1/status answer of the spec's section 5.3
    def video(self, video: str) -> dict[str, Any]: ...        # {"video": {...}, "tracks": [...]}; UTMaxError
    def add(self, request: Mapping[str, Any]) -> dict[str, Any]: ...  # the job; InvalidOption, InvalidVideoId
    def cancel(self, job_id: str) -> dict[str, Any]: ...      # the job; KeyError for an unknown id
```

A job as JSON has exactly the keys of the spec: `id`, `video_id`, `title`, `output`, `subtitles`, `language`, `state`, `progress`, `message`, `path`, `files`, `skipped`, `error`, `created_at`.

How a job runs (the spec's section 5.4 decides the rest):
- A job with `subtitles: "translated"` goes to the translation thread first, every other job straight to the file thread; each thread takes one job at a time, in order.
- The first thread that takes a media job makes the skip check (`existing_download`, unless `overwrite`) before anything else: a file that is there ends the job as `done` with `skipped: true` and the message "already downloaded".
- Translation thread: the skip check for media jobs; `source = client.fetch(video_id)`; when `english_name(source.language_code) == english_name(language)` and the source is written by people, or another track written by people has that name, that track is the translation and `message` ends with "nothing was translated"; else `server_translate(source, language)` in state `translating`; else state `waiting_for_assistant` and `client.translate(prepared, language, model=AssistantTranslator(...), resegment=False)`, where `prepared` is `source.merge_sentences()` for a generated source and `cues_total` counts its cues with text. `on_taken` sets `translating`; `on_answered` sets `progress` and a message such as "translating: 40 of 120 cues".
- File thread: `output: "subtitles"` writes with `write_subtitles`. Media jobs call `client.download(video_id, directory, format=output, quality="best", subtitles=..., subtitle_mode="embed", default_subtitle=..., overwrite=True, progress=..., cancel=...)` in state `downloading`, with `progress` from `Counter` and `message` from `progress_message`. Subtitles passed: none `[]`; original `[source]`; translated `[source, translation]` for mp4 with the translation as `default_subtitle`, `[translation]` for mp3.
- `title` is filled as soon as the server knows it. `files` lists the media file and its subtitle files.
- Endings: `DownloadCancelled` or a set cancel event is `cancelled`; a `UTMaxError` is `failed` with its message and suggestion; an `OSError` is `failed` with `FOLDER_SUGGESTION`; anything else is `failed` with a generic message and is logged. A worker thread never dies.
- `add` validates: `video` a string that holds a video ID; `output` one of mp4, mp3, subtitles; `subtitles` one of none, original, translated; `language` matching `^[A-Za-z]{2,3}(-[A-Za-z0-9]{1,8})*$` and required for translated; `overwrite` a boolean; "subtitles" with "none" refused.

**Tests** (fake YouTube from `tests/helpers`, the fake ffmpeg for mp3, a helper that waits for a state):
- `test_an_mp4_job_downloads_the_best_mp4_without_subtitles`: `done`, `path` is `"{title} [{id}].mp4"` in the folder, `files == [path]`, `skipped is False`, `progress == 1.0`, the title is filled, and the job was `downloading` on the way.
- `test_the_videos_own_subtitles_are_embedded_in_the_mp4`: one subtitle track, `en`.
- `test_an_mp3_job_writes_the_subtitles_next_to_it`: `files` is the `.mp3` and an `.srt` that exists.
- `test_a_subtitles_job_writes_an_srt_and_never_skips`: `"{title} [{id}].en.srt"`; a second equal job after the first finished is `done` with `skipped is False`.
- `test_a_file_that_is_there_ends_the_job_as_skipped_before_translating`: `done`, `skipped is True`, `desk.pending() == 0`.
- `test_overwrite_downloads_again`.
- `test_a_translation_by_the_server_translator`: the mp4 has the tracks `en` and `tr`, `tr` shown by default; the job was `translating`.
- `test_a_translation_by_the_assistant`: `waiting_for_assistant`, then `translating` after `desk.take`, `progress` between 0 and 1 after the first of two answers, then `done`; the `tr` track holds the answers.
- `test_a_track_written_by_people_in_the_target_language_is_used`: no work reaches the desk; `message` ends with "nothing was translated".
- `test_translating_into_the_videos_own_language_uses_its_track`.
- `test_a_video_without_subtitles_fails_with_the_librarys_message`: `error` has the library's `message` and `suggestion`.
- `test_cancel_in_every_state`: `queued`, `waiting_for_assistant` (then `desk.take(0.05) is None`), `translating` (then `answer` raises `WorkGone`), `downloading`; a finished job stays `done`.
- `test_a_waiting_translation_does_not_hold_up_other_jobs`.
- `test_a_second_equal_job_is_the_first_one`: the same `id` while unfinished; a new `id` once it finished.
- `test_bad_requests_are_refused`: each rule of `add`.
- `test_only_the_newest_twenty_jobs_are_kept`, newest first.
- `test_status_and_video`: the exact status keys; `translation` is `{"mode": "assistant", "model": None, "assistant_listening": False}`, and `{"mode": "server", "model": "gemini=gemini-3.8-flash", ...}` with a translator name.
- `test_an_unwritable_folder_fails_with_the_folder_suggestion`.
- `test_an_unexpected_error_fails_the_job_and_the_worker_goes_on`.
- `test_close_cancels_what_runs_and_start_works_again`.

---

### Task 6: The bridge

**Files:**
- Create: `src/utmax/mcp/bridge.py`
- Test: `tests/mcp/test_bridge.py`

**Interfaces:**
- Consumes: only the four `JobBoard` methods, through a protocol, so the tests use a stub board and this task does not wait for Task 5.
- Produces:

```python
HEADER = "X-Utmax-Extension"
MAX_BODY = 65536

class Board(Protocol):
    def status(self) -> dict[str, Any]: ...
    def video(self, video: str) -> dict[str, Any]: ...
    def add(self, request: Mapping[str, Any]) -> dict[str, Any]: ...
    def cancel(self, job_id: str) -> dict[str, Any]: ...

class Bridge:
    def __init__(self, board: Board, port: int, *, retry_seconds: float = 3.0) -> None: ...
    def start(self) -> None: ...        # binds 127.0.0.1; a taken port is retried in the background
    def close(self) -> None: ...        # works again with start()
    @property
    def serving(self) -> bool: ...
    @property
    def port(self) -> int: ...          # the bound port once serving (port 0 picks a free one)
```

Rules: the spec's section 5.2 and 5.3. The socket is exclusive on every system (on Windows no address reuse, and `SO_EXCLUSIVEADDRUSE`). A request is refused with 403 and no CORS header unless `Host` is `127.0.0.1:<port>` or `localhost:<port>`, the header `X-Utmax-Extension: 1` is there, and `Origin` is absent or starts with `chrome-extension://`. A served request with an `Origin` gets `Access-Control-Allow-Origin` with that origin. `OPTIONS` from an extension origin answers 204 with `Access-Control-Allow-Methods: GET, POST` and `Access-Control-Allow-Headers: content-type, x-utmax-extension`; from any other origin 403. Status codes: 200, 201 for a posted job, 400 for bad JSON or `InvalidOption`/`InvalidVideoId`, 404 for an unknown path or job, 405 for another method, 411 without `Content-Length`, 413 above 65536 bytes, 502 for another `UTMaxError`, 500 for anything else (generic message, logged). Bodies are UTF-8 JSON with `ensure_ascii=False` and `Content-Type: application/json; charset=utf-8`. The handler logs to `utmax.mcp.bridge` at debug level and never to stderr.

**Tests** (a stub board, `Bridge(stub, 0)`, requests with `http.client`):
- `test_status_over_http`: 200, the stub's status, the content type above.
- `test_requests_that_are_not_the_extensions_are_refused` (parametrized): no header; `Origin: https://evil.example`; `Host: evil.example:<port>`; `Host: 127.0.0.1:1`. Each is 403 with an `error` body, without `Access-Control-Allow-Origin`, and a POST reaches no board method.
- `test_localhost_and_an_extension_origin_are_served`: 200 with `Access-Control-Allow-Origin: chrome-extension://abcdefghijklmnop`.
- `test_preflight`: 204 with both allow headers for the extension origin; 403 for a web origin.
- `test_posting_a_job`: 201 and the board got the parsed body; 413 for 65537 bytes; 400 for bad JSON and for a JSON list; 400 with the message and suggestion of an `InvalidOption`; 411 without a length.
- `test_cancelling`: 200; 404 for a `KeyError`.
- `test_a_video`: 200; 502 with message and suggestion for `VideoUnavailable`.
- `test_unknown_paths_and_methods`: 404 and 405.
- `test_non_ascii_titles_survive`: the title "Şarkı ♪ 日本語" comes back equal, and `Content-Length` is the byte length.
- `test_a_taken_port_is_taken_over_when_it_is_free`: a second bridge on the first one's port (`retry_seconds=0.05`) is not serving; within 2 s of closing the first it serves.
- `test_the_port_is_bound_exclusively`: binding a plain socket to the served port raises `OSError`.
- `test_nothing_reaches_stdout_or_stderr` (`capfd`).
- `test_an_unexpected_error_is_a_500_and_is_logged`.
- `test_close_stops_serving_and_start_works_again`.

---

### Task 7: The panel and the service worker

**Files:**
- Create: `extension/popup.html`, `extension/popup.css`, `extension/popup.js`, `extension/background.js`, `extension/tests/syntax.test.js`
- Test also: `tests/test_extension_files.py` (extend)

**Interfaces:**
- Consumes: Task 3 (`languages.json`, icons), Task 4 (all five modules; the panel renders `viewModel` and nothing else decides what shows).
- Produces: element ids `bulb`, `title`, `notice`, `language`, `download`, `subtitles-only`, `jobs`, `translation`, `port`; radio groups named `format` (mp4, mp3) and `subtitles` (none, original, translated).

Behaviour (the spec's section 5.6 decides the rest):
- `popup.js`: reads the tab's URL (`chrome.tabs.query({active: true, currentWindow: true})`), the stored choices and `languages.json`; asks `status()` every second and `video()` once per video; renders `viewModel`; saves every changed choice; posts jobs; "Cancel", "Copy" and "Download again" (`overwrite: true`) on jobs; sets the toolbar icon with `chrome.action.setIcon({path: iconPaths(connected)})` after each status.
- The language select holds English, a disabled separator, then the 60 as `name (native)`.
- A port field under a small "Settings" disclosure; changing it reconnects.
- `background.js`: refreshes the icon from `status()` on install, on browser start, when a tab is activated and on a 30-second alarm.
- `popup.css`: about 340 px wide, system font, light and dark through `prefers-color-scheme`, the bulb drawn in CSS or inline SVG, lit yellow or grey.
- No inline scripts and no remote resources (Manifest V3's content security policy).

**Tests:**
- `syntax.test.js`: `node --check` passes for `popup.js`, `background.js` and every file in `lib/`.
- `tests/test_extension_files.py`: `test_every_file_the_extension_names_exists` (every `src` and `href` of `popup.html`, the popup and the service worker of the manifest); `test_the_panel_has_the_controls_of_the_design` (the ids and radio names above; no `<script>` without `src`; no `http://` or `https://` URL in `popup.html` or `popup.css`).

---

### Task 8: The server: wiring, the two tools, the instructions

**Files:**
- Modify: `src/utmax/mcp/server.py`, `tests/mcp/conftest.py` (add `test_extension_tools.py` to the list), `tests/mcp/test_stdio.py` (the tool list; `UTMAX_EXTENSION=0` in its environment), `tests/mcp/test_server.py` and `test_translate.py` where they pin the instructions
- Test: `tests/mcp/test_extension_tools.py`

**Interfaces:**
- Consumes: Tasks 1, 2, 5, 6.
- Produces:

```python
HEARTBEAT = 15.0      # seconds between progress notifications of extension_next
NEXT_WAIT = 3.0       # seconds extension_deliver waits for the next batch
DEFAULT_WAIT = 1500

class WorkItem(BaseModel):
    id: int
    text: str

class WorkModel(BaseModel):   # the fields of assistant.Work
    ...

class WorkOut(BaseModel):
    work: WorkModel | None
    pending: int
    note: str | None = None

@dataclass
class Extension:
    desk: WorkDesk
    board: JobBoard
    bridge: Bridge | None
    def start(self) -> None: ...
    def close(self) -> None: ...

def build_extension(client: Client, config: Config,
                    translator: Callable[[], Translator] | None = None) -> Extension: ...
def build_server(client: Client | None = None, config: Config | None = None,
                 extension: Extension | None = None) -> MCPServer: ...

# tools, registered after save_subtitles
async def extension_next(wait_seconds: int = 1500, *, ctx: Context) -> WorkOut   # 1 <= wait_seconds <= 3600
async def extension_deliver(work_id: str, items: list[WorkItem] | None = None,
                            error: str | None = None) -> WorkOut
```

- `build_extension` makes the desk, the board (with `server_translate` from `translate_on_server` and `translator_name` when `config.translator` is set) and the bridge when `config.extension_port` is not `None`. `build_server` builds one when none is given, and starts and closes it in the server's lifespan.
- Both tools are a tool error when there is no bridge (the text names `UTMAX_EXTENSION`) or the bridge does not serve (the text names the port and `UTMAX_EXTENSION_PORT`).
- `extension_next`: with `config.translator` set, returns at once with `work=None` and a `note` naming `UTMAX_TRANSLATOR`. Otherwise it calls `desk.take` on a worker thread in slices of `HEARTBEAT`, reporting progress after each slice (best effort), until work arrives or `wait_seconds` have passed; then `work=None` with a `note` to call it again.
- `extension_deliver`: exactly one of `items` and `error`. `InvalidResponse` becomes a tool error with its reason and "send one {id, text} per item, with the same ids in the same order"; `WorkGone` becomes a tool error that says to call `extension_next` again. After an accepted answer it returns `desk.take(NEXT_WAIT)` as `work`.
- Instructions: `instructions(None)` is `INSTRUCTIONS` plus `EXTENSION_INSTRUCTIONS`; `instructions(model)` is today's text plus `EXTENSION_SERVER_INSTRUCTIONS`.

```python
EXTENSION_INSTRUCTIONS = (
    "The utmax browser extension sends its translation work to you. When the user asks you to "
    "serve (or listen to) the utmax extension, call extension_next. When it returns work, "
    "translate the text of every item in work.request into its target_language as work.rules "
    "say, and answer with extension_deliver(work_id, items): one {id, text} per item, with the "
    "same ids in the same order. extension_deliver returns the next work; when it returns none, "
    "call extension_next again. When a call fails with a timeout, call it again with a smaller "
    "wait_seconds. Go on until the user tells you to stop, without reporting after every batch."
)
EXTENSION_SERVER_INSTRUCTIONS = (
    "This server also translates for the utmax browser extension by itself, so you do not need "
    "extension_next or extension_deliver."
)
```

**Tests** (an in-memory MCP client as in `tests/mcp`; HTTP requests to `extension.bridge.port` on a worker thread):
- `test_the_tools_are_listed`: the six names, then `extension_next`, `extension_deliver`.
- `test_without_the_bridge_the_tools_say_so`: `Config()`; the error names `UTMAX_EXTENSION`.
- `test_a_port_held_by_another_bridge_is_reported`: the error names the port and `UTMAX_EXTENSION_PORT`.
- `test_with_a_server_translator_extension_next_returns_at_once`: `work is None`, the note names `UTMAX_TRANSLATOR`.
- `test_extension_next_returns_none_after_the_wait_and_reports_progress`: `HEARTBEAT` patched to 0.05, `wait_seconds=1`; `work is None`, `pending == 0`, at least one progress notification, each larger than the one before.
- `test_a_click_in_the_extension_ends_as_a_file_with_both_tracks`: `POST /v1/jobs` (`mp4`, `translated`, `tr`); `extension_next` returns work whose `request["target_language"] == {"code": "tr", "name": "Turkish"}`; answering every batch upper-cased until `work is None`; `GET /v1/status` then shows the job `done` and `assistant_listening` true; the file has the tracks `en` and `tr`, `tr` shown by default, with the upper-cased text.
- `test_a_wrong_answer_is_a_tool_error_and_can_be_corrected`.
- `test_deliver_needs_items_or_error`: neither and both are tool errors.
- `test_a_cancelled_wait_loses_no_work`: an `extension_next` call is cancelled by the client, then a job is posted; the next `extension_next` returns its work.
- `test_deliver_error_fails_the_job_with_the_text`: the job is `failed` and its error holds the text.
- `test_unknown_work_is_a_tool_error_that_says_to_call_extension_next`.
- `test_the_instructions_describe_the_extension`: both variants, exact constants.
- `test_the_bridge_lives_as_long_as_the_session`: the port answers inside the client's context and refuses connections after it.
- Neighbouring suite: all of `tests/mcp`.

---

### Task 9: Documentation and CI

**Files:**
- Modify: `README.md`, `CHANGELOG.md`, `CLAUDE.md`, `CONTRIBUTING.md`, `.github/workflows/ci.yml`, `pyproject.toml`
- Create: `docs/extension-checklist.md`

Content:
- `README.md`: a "Chrome extension" section after "MCP server": what it is (a remote control for `utmax-mcp`; the bulb), installing (`chrome://extensions`, Developer mode, "Load unpacked", the `extension` folder of a clone), using the panel, the sentence *serve the utmax extension* and what happens without it, `UTMAX_TRANSLATOR` as the fast path, `UTMAX_EXTENSION` and `UTMAX_EXTENSION_PORT` in the settings table, that the bridge listens on `127.0.0.1` only, and that the extension is not in the Chrome Web Store. The feature list at the top gets one line; the MCP section says "eight tools". The diagram gains the extension.
- `CHANGELOG.md`: a `## 0.3.0 — not yet released` section above 0.2.0 with Added lines for the extension, the bridge and its two variables, and the two tools.
- `CLAUDE.md`: the design pointer, `extension/` in the rules (plain JavaScript, no packages, no build step), and `node --test "extension/tests/*.test.js"` in the commands. `CONTRIBUTING.md`: the same command.
- `docs/extension-checklist.md`: the hand checks of the spec's section 7, one checkbox each, including the two risks of section 8 (a long `extension_next` wait in Claude Code; Chrome's local-network permission).
- `ci.yml`: a job `extension` on `ubuntu-latest` with the pinned checkout step and `node --test extension/tests/*.test.js`, using the runner's Node (no new action).
- `pyproject.toml`: `/extension` joins the sdist's `include`, because `tests/test_extension_files.py` reads it.

**Tests:** `uv build` succeeds and the sdist holds `extension/manifest.json`; the wheel still holds only `utmax/`.

---

### Task 10: The whole branch

- [ ] `C:/Python315/python.exe -m uv run pytest --cov --cov-report=term-missing` passes with coverage of at least 90 %, and `coverage report --include="*/utmax/core/*" --fail-under=95` passes.
- [ ] `ruff check .`, `ruff format --check .` and `mypy` are clean.
- [ ] `node --test "extension/tests/*.test.js"` passes.
- [ ] A fresh reviewer reads the branch against the spec and this plan; every finding is fixed or answered.
- [ ] A smoke test with real sockets: start `python -m utmax.mcp` with `UTMAX_EXTENSION_PORT` on a free port, and read `/v1/status` through `extension/lib/bridge.js` in Node.

---

## Addendum: translated subtitles on the player (spec section 5.8)

Added after Tasks 1 to 10 were built and tried by hand. Tasks 11 and 12 touch disjoint files
and run at the same time; the JSON of spec section 5.8 is the contract between them.

### Task 11: Subtitles for the player, on the server

**Files:**
- Modify: `src/utmax/mcp/jobs.py`, `src/utmax/mcp/assistant.py`, `src/utmax/mcp/bridge.py`
- Test: `tests/mcp/test_jobs.py`, `tests/mcp/test_assistant.py`, `tests/mcp/test_bridge.py`, and `tests/mcp/test_extension_tools.py` where the end-to-end test gains the route

**Interfaces:**
- Produces: `Output` with `"player"`; `JobBoard.subtitles(video: str) -> dict[str, Any]` (the answer of spec 5.8; raises as `JobBoard.video` does for a video ID that is not valid); `Board.subtitles` in the bridge's protocol; the route `GET /v1/videos/{video_id}/subtitles`.
- `AssistantTranslator` gains a keyword `on_items: Callable[[Mapping[int, str]], None] | None = None`, called with the ids and texts of each answered batch before `on_answered`. `on_answered` keeps its meaning.

**Tests, each failing first:**
- a `player` job with a fake translator ends `done` with `showing on the video`, `path` null, `files` empty, and nothing is written into the download folder;
- `player` with `subtitles` other than `"translated"` is refused with `InvalidOption`;
- a second job of the same video and language (another output) ends with `used the translation made earlier` and the translator was called once;
- `subtitles()` of a video with no job: nulls, `cues` empty, `pending` false; with a finished translation: `complete` true, every line with `start < end` in order; with a failed or cancelled job only: as with no job;
- half done through the desk: after one answered batch of two, `subtitles()` has exactly that batch's lines with the cue times of the transcript that is translated, `complete` false and `pending` true; after the second, `complete` true and `pending` false;
- two translations of one video: the newest with lines is answered; `pending` is true while a newer one has no line yet;
- the bridge: the route answers the board's JSON, refuses what the other routes refuse, 400 for a video ID that is not valid, 405 for POST.

### Task 12: Subtitles on the player, in the extension

**Files:**
- Create: `extension/content.js`, `extension/content.css`, `extension/lib/cues.js`, `extension/tests/cues.test.js`
- Modify: `extension/manifest.json`, `extension/background.js`, `extension/popup.html`, `extension/popup.js`, `extension/popup.css`, `extension/lib/bridge.js`, `extension/lib/choices.js`, `extension/lib/view.js`, their tests in `extension/tests/`, `tests/test_extension_files.py`, `README.md`, `CHANGELOG.md`, `docs/extension-checklist.md`

**Interfaces:**
- `lib/cues.js`: `normalizeCues(raw) -> [{start, end, text}]` (keeps well-formed cues, sorted by `start`); `cueAt(cues, seconds) -> string | null` (the text of the cue that started last among those covering `seconds`).
- `lib/bridge.js`: `subtitles(videoId)` on the bridge object: the answer of spec 5.8; `null` for 404.
- `lib/choices.js`: `overlay`, true unless stored as `false`.
- `lib/view.js`: `COPY.showOnVideo = "Show on video"`, `COPY.overlay = "Show translated subtitles on the video"`, `COPY.showing = "Showing on the video"`; the view model gains `canShowOnVideo`; a done `player` job has the label `COPY.showing` and no path.
- Messages: the content script sends `{type: "utmax:subtitles", videoId}` to the service worker, which answers `{ok: true, subtitles}` or `{ok: false}`; the panel sends `{type: "utmax:refresh"}` to the tab.
- Element ids: `show-on-video`, `overlay` in the panel; `utmax-subtitles` on the player.

**Tests:** `cueAt` before, between, inside and after cues, at a boundary, with overlapping cues and an empty list; `normalizeCues` with entries that are not cues; `subtitles()` with a fake `fetch` (the path, 404, a failure); the choices; the view model (`canShowOnVideo` in each state of the panel, the `player` job); the syntax test covers `content.js` as a classic script; the Python test checks the manifest (`permissions` unchanged, the content script's match, that every file the manifest names exists).

### Task 13: Review and gates

- [ ] A fresh reviewer reads Tasks 11 and 12 against spec 5.8, with the contract between `bridge.py` and `bridge.js`, and what a content script may do on YouTube's page.
- [ ] Every gate of Task 10 passes.
- [ ] A live check: a `player` job through a real `utmax-mcp`, the lines after the first batch and at the end from `GET /v1/videos/{id}/subtitles`.
- [ ] By hand in Chrome: the checklist's new lines.

---

## Addendum: saved translations (spec section 5.9)

Added after Tasks 11 to 13 were built and tried by hand. Tasks 14 and 15 touch disjoint files
and run at the same time; the JSON of spec section 5.9 is the contract between them.

### Task 14: Saved translations, on the server

**Files:**
- Create: `src/utmax/mcp/translations.py`, `tests/mcp/test_translations.py`
- Modify: `src/utmax/mcp/jobs.py`, `src/utmax/mcp/bridge.py`
- Test: `tests/mcp/test_jobs.py`, `tests/mcp/test_bridge.py`, `tests/mcp/test_extension_tools.py`

**Interfaces:**
- `utmax.mcp.translations`: `FOLDER = "translations"`; `Saved`, a frozen dataclass with `language: str`, `path: Path` and `used_at: float` (the file's modification time); `TranslationStore(directory: Path)`, where `directory` is the download folder:
  - `save(translation: Transcript) -> Path | None` writes with `write_subtitles` into `directory / FOLDER` and removes the other saved files of that video and language; when the folder cannot be written it logs a warning to `utmax.mcp.translations` and returns `None`;
  - `saved(video_id: str) -> list[Saved]`, used last first, empty when the folder is missing;
  - `load(video_id: str, language: str) -> Transcript | None`: `None` when it is not saved, has no cue or cannot be read; its `video` holds the video ID and the title of the file name, its `translator` is `"utmax"`;
  - `touch(video_id: str, language: str) -> None` marks it as used last and does nothing when it is not saved.
- `JobBoard` makes its store from its `directory`, so no caller changes. `JobBoard.translations(video: str) -> dict[str, Any]` is the answer of spec 5.9 and raises as `JobBoard.video` does for a video ID that is not valid. `Board.translations` joins the bridge's protocol and `GET /v1/videos/{video_id}/translations` its routes.
- The note `used the saved translation`.
- The module keeps to `tests/mcp/test_package.py`: utmax's public API and `utmax.core` only.

**Tests, each failing first:**
- the store: a saved translation is listed and loads with the same lines and times (to the millisecond); saving the same video and language again under another title leaves one file; two languages are listed used last first, and `touch` moves one to the front (the tests set the modification times with `os.utime`, never by sleeping); a file without a cue and a missing folder give nothing; a file of a video whose ID differs only by case is not listed; a language that does not match the language-code pattern is not listed; a folder that cannot be written gives `None` and a warning;
- jobs: a translation made by the fake translator, and one made through the desk, is in `translations/`; one written by people or already in the target language is not; a save that fails does not fail the job;
- jobs on a new board with the same folder and a translator that fails when called: `player` ends `done` with `used the saved translation` and the client was asked for no tracks; "subtitles" and `.mp3` write the saved lines; `.mp4` gets the original track and the saved translation;
- a `player` job marks its saved translation as used last, also when the translation came from the board;
- `subtitles()` with no job answers the saved translation used last (`job_id` null, `complete` true); with a job that has lines it answers the job; `translations()` lists them used last first with `showing`, and is empty with `showing` null for a video with none;
- the bridge: the new route answers the board's JSON, refuses what the other routes refuse, 400 for a video ID that is not valid, 405 for POST;
- end to end in `test_extension_tools.py`: after a translation through `extension_next` and `extension_deliver`, a second server on the same folder answers the lines and lists the translation.

### Task 15: Saved translations, in the extension

**Files:**
- Modify: `extension/lib/bridge.js`, `extension/lib/view.js`, `extension/popup.html`, `extension/popup.js`, `extension/popup.css`, their tests in `extension/tests/`, `README.md`, `CHANGELOG.md`, `docs/extension-checklist.md`

**Interfaces:**
- `lib/bridge.js`: `translations(videoId)` on the bridge object: the answer of spec 5.9; `null` for 404.
- `lib/view.js`: `COPY.saved = "Saved translations"`; `viewModel` takes `saved` (the route's answer, or null) and `languages` (the language list) and gives `saved`, an array of `{language, label, showing, path}` in the route's order, and `canShowSaved` (connected and `playerPage === true`). `label` is `"Turkish (Türkçe)"` from the list, or the code.
- Element id: `saved` for the row, hidden without translations; each button carries `data-language`, `title` (the path) and `aria-pressed`.
- A click posts the job of spec 5.9 through the same path as "Show on video", so its errors and the "Reload this YouTube tab" notice read the same.

**Tests:** `translations()` with a fake `fetch` (the path, 404, a failure); the view model (no answer, an empty list, two translations with one showing, a language that is not in the list, `canShowSaved` off a watch page and while not connected); the syntax test still passes. The manifest does not change.

### Task 16: Review and gates

- [ ] A fresh reviewer reads Tasks 14 and 15 against spec 5.9, with the contract between `bridge.py` and `bridge.js`, what a file name from YouTube's titles can hold, and what happens to a job when the folder is read-only or a file is deleted while the server runs.
- [ ] Every gate of Task 10 passes.
- [ ] A live check: a `player` job through a real `utmax-mcp`, the server stopped and started again on the same folder, then `GET /v1/videos/{id}/translations` lists the translation, a `player` job ends at once with `used the saved translation`, and `GET /v1/videos/{id}/subtitles` answers every line.
- [ ] By hand in Chrome: the checklist's new lines.
