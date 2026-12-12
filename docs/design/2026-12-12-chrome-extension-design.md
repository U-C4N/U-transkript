# The Chrome extension and its bridge — design

> Status: the approach and the design below were approved by the maintainer in conversation on
> 2026-12-12. Milestone M14. The implementation plan lives in `docs/design/plans/`.

## 1. Intent

On a YouTube video page the user opens the extension's panel and, with one click, downloads the
video (MP4) or its audio (MP3) in the highest quality, with the video's own subtitles or with
subtitles translated into a language picked from a list.

The extension does none of the work itself. It is a remote control for the `utmax-mcp` process
that an AI assistant (Claude Code, Codex, Claude Desktop) already runs on the same machine. A
light bulb in the panel is lit while the extension is connected to that process. Translations
are written by the assistant in the user's session ("the harness translates"), not through an
API key.

Why: to use utmax from inside YouTube without typing a request to the assistant, and without
paying for a separate API key for translation.

This replaces the 2026-09-27 decision that the extension would be "subtitle/translation only"
and would translate by itself with `core/translate/data/*`. The Chrome Web Store does not accept
YouTube downloaders, so this extension is installed with "Load unpacked" and is not published
there.

## 2. Goals, non-goals, anti-goals

Goals:

1. The panel shows whether the extension is connected to `utmax-mcp` (the bulb), and everything
   else is disabled while it is not.
2. Download the video in the current tab as `.mp4` or `.mp3`, in the highest quality.
3. Subtitles: none, the video's own, or translated into a target language. The language list
   has English first and 60 more languages below it.
4. The assistant translates through MCP tools. When `UTMAX_TRANSLATOR` is set, the server
   translates instead, at once.
5. The panel shows the progress and the result of every job, also after it was closed and
   opened again.
6. No web page can read or trigger anything through the bridge.

Non-goals of this version:

- Showing subtitles on top of the YouTube player.
- Pickers for quality or resolution, other file types (`.mkv`, `.webm`, `.m4a`, `.mov`),
  playlists and channels.
- Publishing in the Chrome Web Store; Firefox and other browsers.
- Waking an assistant that is not listening (see section 9).
- Starting the download while the translation is still being written.
- Keeping jobs after the server process ends.

Anti-goals (a build that does any of these has failed, even if it works):

- A web page can reach the bridge.
- The extension talks to YouTube or to an AI provider itself, or stores API keys.
- A new runtime dependency in `src/utmax`, or an npm package or build step in the extension.
- The MCP server behaves differently for users who do not use the extension, apart from the
  listening socket and the two new tools.

## 3. Constraints

- The rules in `CLAUDE.md`: standard library only in `src/utmax`, the library never prints,
  `mypy --strict`, English everywhere, a `CHANGELOG.md` line, offline tests, coverage ≥ 90 %.
- In MCP only the assistant calls the server; the server cannot give the assistant work. So a
  click in the extension cannot wake the assistant: the assistant has to be waiting in a tool
  call.
- MCP clients limit long tool calls. Claude Code moves a call that takes more than 2 minutes to
  the background and fails a call that is silent for 30 minutes. Codex has a tool timeout (the
  README already recommends `tool_timeout_sec = 1800`).
- Manifest V3: the service worker sleeps and the popup closes when it loses focus. So all state
  lives in the server, and the extension polls.
- On Windows a listening socket must be bound exclusively. With address reuse, two processes
  can bind the same port there.
- `.mp3` needs ffmpeg, as today.

## 4. Approaches

Three ways for a click in the extension to end in a translation were considered.

1. **The listening assistant (picked).** The user tells the assistant once to serve the
   extension. The assistant waits in a new tool, receives each translation request, translates
   and hands the result back. No API key, works in every MCP client, and it is the flow the
   maintainer described. The price: a translation request waits while no assistant listens, and
   a long video takes minutes because the assistant writes every line.
2. **The server runs the harness headless.** `utmax-mcp` would run `claude -p` for each batch.
   One click and fast, but it works only with Claude Code, starts a process per batch and
   breaks when the CLI changes. Not built now.
3. **The server translates with an API key** (`UTMAX_TRANSLATOR`, exists since 0.2.0). The
   fastest, but it needs a key. It costs nothing to keep: when it is set, extension jobs use
   it.

Ruled out: MCP sampling (deprecated in the 2026-07-28 specification, and Claude Code does not
document support); Claude Code channels as the main path (a research preview that needs
`--dangerously-load-development-channels` at every start and exists only in the CLI); Chrome
native messaging (needs an installer and still a connection to the MCP process).

The maintainer picked approach 1 with approach 3 kept, on 2026-12-12.

## 5. Design

### 5.1 Parts

```
YouTube tab
   |  the tab's URL
extension (popup + service worker)
   |  HTTP + JSON on 127.0.0.1:47813          "the bridge"
utmax-mcp process  <---- stdio, MCP ---->  assistant (Claude Code, Codex, Claude Desktop)
   |
utmax library  ->  YouTube, files in the download folder
```

### 5.2 The bridge

The bridge is a small HTTP server inside the `utmax-mcp` process, in the `utmax.mcp` package.

- It starts and stops with the MCP server. The `utmax-mcp` command has it on by default;
  `UTMAX_EXTENSION=0` turns it off, and then no socket is opened. `UTMAX_EXTENSION_PORT`
  changes the port (default 47813). In code it is one setting, `Config.extension_port`, whose
  default `None` means off, so a `Config()` made by hand opens no socket.
- It listens on `127.0.0.1` only, bound exclusively.
- When the port is taken (usually by the `utmax-mcp` of another session) the process keeps
  trying every few seconds, so it takes over when the other one exits. A process that does not
  hold the port answers the two extension tools with an error that says so.
- Standard library only. It must not block the MCP event loop, and nothing is written to
  stdout.
- A request is served only when all of these hold, otherwise it gets 403 and no CORS headers:
  - the `Host` header is `127.0.0.1:<port>` or `localhost:<port>`;
  - the request has the header `X-Utmax-Extension: 1` (a web page cannot send it without a
    preflight, and preflights of web origins are refused);
  - an `Origin` header, when present, starts with `chrome-extension://`.
- Bodies are JSON and at most 64 KiB. Errors are `{"error": {"message", "suggestion"}}`, with
  the library's own message and suggestion where there is one.

### 5.3 The bridge API (protocol 1)

| Request | Answer |
|---|---|
| `GET /v1/status` | `name` ("utmax"), `version`, `protocol` (1), `download_dir`, `translation` (`mode`: "server" or "assistant"; `model`: the `UTMAX_TRANSLATOR` value or null; `assistant_listening`), `jobs` (the newest 20, newest first) |
| `GET /v1/videos/{video_id}` | `video` (`video_id`, `title`, `channel`, `duration_seconds`) and `tracks` (`language_code`, `language`, `is_generated`) |
| `POST /v1/jobs` | body: `video` (ID or URL), `output` ("mp4", "mp3" or "subtitles"), `subtitles` ("none", "original" or "translated"), `language` (required for "translated"), `overwrite` (default false). Answers 201 with the job. `output: "subtitles"` with `subtitles: "none"` is a 400. |
| `POST /v1/jobs/{id}/cancel` | the job |

A job has: `id`, `video_id`, `title`, `output`, `subtitles`, `language`, `state`, `progress`
(0 to 1, or null), `message`, `path`, `files`, `skipped`, `error`, `created_at`.

States: `queued`, `waiting_for_assistant`, `translating`, `downloading`, `done`, `failed`,
`cancelled`. `message` names the phase in words, such as "downloading: 12.3 of 80.1 MB",
"muxing" or "converting to MP3".

### 5.4 Jobs

- A job reuses the functions behind the `download` and `save_subtitles` tools, so file names,
  the download folder, the default subtitle track and the error texts are the same as there.
- "mp4" is always an `.mp4` in `quality="best"`. "mp3" is an `.mp3`. "subtitles" is an `.srt`.
- An `.mp4` or `.mp3` that is already in the download folder ends the job at once as `done`
  with `skipped: true`, before anything is translated. This is the check the `download` tool
  makes, on the media file only. `overwrite: true` downloads it again. A "subtitles" job never
  skips: it writes its `.srt` again, as `save_subtitles` does, so it is also the way to add a
  translation to a file that is already there.
- "original" means the spoken-language track, written by people when there is one: embedded in
  the `.mp4`, an `.srt` next to the `.mp3`.
- "translated" goes through these steps:
  1. The server fetches the source transcript (the spoken language). A video without subtitles
     fails here with the library's message.
  2. When the video has a track written by people in the target language, that track is used
     and nothing is translated. The job's message says so. Otherwise a source track already in
     the target language, even auto-generated and with `en-US` counting as `en`, is used as it
     is, with the message `the subtitles are already in English; nothing was translated`.
  3. Otherwise, with `UTMAX_TRANSLATOR` set, the server translates as `translate_to` does
     today (`translating`).
  4. Otherwise the assistant translates (section 5.5). The job is `waiting_for_assistant`
     until the assistant is handed its first batch, then `translating`.
  5. An `.mp4` gets the original track and the translation, with the translation shown by
     default. For this the job names the source language in `subtitles`; without it the
     translation would replace the original track. An `.mp3` gets the translation as an
     `.srt` next to it.
- In `translating`, `progress` is the share of cues translated; in `downloading`, the share of
  the download.
- Jobs that need no translation, and jobs whose translation is finished, run one at a time in
  the order they became ready. A job that waits for the assistant does not hold up the others.
  The assistant translates one job at a time, in the order the jobs were made.
- A job can be cancelled in every state that is not final. Cancelling a running download keeps
  its partial files, so a later job resumes it.
- Posting a job equal to one that is not finished (the same video, output, subtitles and
  language) answers with that job and makes no second one, so a double click is harmless.
- Jobs live in memory. The newest 20 are kept.

### 5.5 The MCP tools for the assistant

The assistant is one more translator of the library's own engine. `utmax.mcp` gets a
`Translator` subclass whose `generate_json` puts the batch it is given into a queue and blocks
until the assistant has answered it through a tool. A job translates with
`client.translate(source, language, model=<that translator>)` on its own thread, so the
engine's batching, context lines, checking, retrying and joining are reused, and every cue is
translated or the job fails. The translator works on one batch at a time and uses larger
batches than the API translators (about 100 cues). The translation's `translator` is
`"assistant"`, as for translations the assistant passes to `download` today.

A piece of work is one batch: `work_id`, `job_id`, `video_id`, `title`, `cues_done`,
`cues_total`, `rules` (the library's system prompt) and `request` (the engine's request
document: `source_language`, `target_language`, `instructions`, `context_before`, `items`,
`context_after`). The assistant never handles timing lines or whole subtitle files.

Two new tools, always registered:

- `extension_next(wait_seconds=1500)` waits for the next piece of work and returns `work`
  (or null), `pending` (how many jobs wait for the assistant) and `note`.
  - While it waits it sends a progress notification about every 15 seconds.
  - When the wait ends without work it returns `work: null`, and the assistant calls it again.
  - When it is called while a piece of work handed out earlier is still unanswered, that
    piece is handed out again. This is how abandoned work comes back; there is no timer.
  - When the client cancels the call, no work is lost.
  - With `UTMAX_TRANSLATOR` set it returns at once with `work: null` and a `note` that the
    server translates by itself.
- `extension_deliver(work_id, items=None, error=None)` answers a piece of work.
  - `items` is the answer in the engine's shape: one `{"id", "text"}` per item of the
    request. It is checked at once with the engine's own check (the same IDs in the same
    order, no empty text). When it fails, the tool error says what is wrong and the work
    stays handed out, so the assistant corrects the answer and sends it again.
  - It returns `work` and `pending` like `extension_next`: the next batch when one is ready
    within a few seconds, else `work: null`. So a job of N batches takes about N calls.
  - `error` fails the job with that text, for a translation the assistant cannot make.
  - An unknown `work_id`, or one of a finished or cancelled job, is a tool error that says to
    call `extension_next` again.

Cancelling a job from the panel ends the blocked `generate_json` with a translation error, so
the job's thread stops.

The server's `instructions` gain a paragraph: when the user asks to serve (or listen to) the
utmax browser extension, call `extension_next`; when it returns work, translate the `text` of
every item of `request` as `rules` say and answer with `extension_deliver`; go on with the
work that call returns, and call `extension_next` again when it returns none; when a call
fails with a timeout, call it again with a smaller `wait_seconds`; go on until the user says
to stop. With `UTMAX_TRANSLATOR` set the paragraph says instead that the server translates for
the extension by itself.

`assistant_listening` in the status is true while an `extension_next` call waits, for 600
seconds after a piece of work was handed out and is still unanswered, and for 120 seconds
after the last call of either tool ended.

### 5.6 The extension

It lives in `extension/` at the repository root: Manifest V3, plain JavaScript, no build step
and no packages.

- Permissions: `activeTab` (the current tab's URL when the user opens the panel), `storage`,
  `alarms`, and the host permission `http://127.0.0.1/*`. No content script.
- The panel is the toolbar popup:

```
+ utmax --------------------- (bulb) connected +
| Rick Astley - Never Gonna Give You Up        |
|                                              |
| Format     (o) MP4    ( ) MP3                |
| Subtitles  ( ) None                          |
|            (o) The video's own               |
|            ( ) Translate to [English      v] |
|                                              |
| [ Download ]          [ Subtitles only ]     |
| ########------- 62%  downloading             |
| Translation: assistant is listening          |
+----------------------------------------------+
```

- On opening it reads the video ID from the tab's URL (watch, shorts, live, embed and youtu.be
  links). In a tab without a YouTube video the controls are disabled and the panel says to
  open one; the bulb still shows the connection.
- It asks `GET /v1/status` every second while it is open. The bulb is lit when the last
  request succeeded, the answer's `name` is "utmax" and its `protocol` is 1. With another
  `protocol` the bulb stays off and the panel says which side to update.
- The bulb is off: every control is disabled, and the panel says that `utmax-mcp` is not
  running and that starting the assistant starts it.
- The title and the tracks come from `GET /v1/videos/{video_id}`. A video without subtitles
  disables "The video's own" and "Translate to".
- The language list: English first, a separator, then the 60 languages of section 5.7 in
  alphabetical order, each as its English name and its own name, such as "Turkish (Türkçe)".
  English is the default.
- The last format, subtitle choice and language are remembered (`chrome.storage.local`).
- "Download" posts a job with `output` "mp4" or "mp3". "Subtitles only" posts `output`
  "subtitles" and is disabled with "None".
- The job area shows the newest job of this video and every other running job: state,
  progress bar and message, and "Cancel" while it runs. A finished job shows the file's path
  with a "Copy" button; a failed one its message and suggestion; a skipped one "Already
  downloaded" with "Download again".
- The translation line reads one of: "server model <model>", "assistant is listening", or
  "assistant is not listening" with what to say to it: *serve the utmax extension*.
- The toolbar icon is grey while there is no connection and lit while there is. It is
  refreshed by the open panel, at browser start, when a tab is activated and by a 30-second
  alarm.
- The port can be changed in the extension (default 47813).
- All text is English. The panel follows the system's light or dark mode.
- The icons are PNG files that a script in `scripts/` draws (a lit and a grey bulb in four
  sizes); nobody has to draw them by hand.

### 5.7 The languages

English (`en`) first, then these 60, sorted by English name:

Afrikaans `af`, Albanian `sq`, Arabic `ar`, Armenian `hy`, Azerbaijani `az`, Bengali `bn`,
Bulgarian `bg`, Burmese `my`, Catalan `ca`, Chinese (Simplified) `zh-Hans`,
Chinese (Traditional) `zh-Hant`, Croatian `hr`, Czech `cs`, Danish `da`, Dutch `nl`,
Estonian `et`, Filipino `fil`, Finnish `fi`, French `fr`, Georgian `ka`, German `de`,
Greek `el`, Gujarati `gu`, Hebrew `he`, Hindi `hi`, Hungarian `hu`, Indonesian `id`,
Italian `it`, Japanese `ja`, Kannada `kn`, Kazakh `kk`, Korean `ko`, Latvian `lv`,
Lithuanian `lt`, Macedonian `mk`, Malay `ms`, Malayalam `ml`, Marathi `mr`, Nepali `ne`,
Norwegian `no`, Persian `fa`, Polish `pl`, Portuguese `pt`, Punjabi `pa`, Romanian `ro`,
Russian `ru`, Serbian `sr`, Slovak `sk`, Slovenian `sl`, Spanish `es`, Swahili `sw`,
Swedish `sv`, Tamil `ta`, Telugu `te`, Thai `th`, Turkish `tr`, Ukrainian `uk`, Urdu `ur`,
Uzbek `uz`, Vietnamese `vi`.

The list is one JSON file in `extension/` (code, English name, own name) that the panel loads
and a Python test checks.

### 5.8 Translated subtitles on the player

Added after the first build was tried by hand. The maintainer translated a video with
"Subtitles only" and expected the translation on YouTube's player while watching; the first
build only wrote it into files. "Adding translated subtitles to the video" meant the player
too.

**What the user sees.** A third button, "Show on video", next to "Download" and "Subtitles
only". It translates the video's subtitles into the chosen language and shows them on
YouTube's player, without writing a file. While the assistant translates, the lines that are
translated already show, so the first lines appear after the first answered batch. A
checkbox, "Show translated subtitles on the video" (on by default), hides and shows them. A
translation made for a download or for "Subtitles only" shows on the player as well.

**The server.**

- A job's `output` may be `"player"`. It needs `subtitles: "translated"`. It makes no skip
  check and writes no file: it ends `done` with the message `showing on the video` (or the
  note of the job, such as that a track written by people was used), `path` null and `files`
  empty.
- A job that needs a translation first looks for another job on the board, of the same video
  and language, that has its whole translation, and uses that one, with the note
  `used the translation made earlier`. So "Show on video" after a download with the same
  translation, or the other way round, asks the assistant nothing.
- While the assistant translates a job, the job keeps the lines answered so far.
- `GET /v1/videos/{video_id}/subtitles` answers what the player shows:

  ```json
  {"video_id": "aqz-KE-bpKQ", "job_id": "c585…", "language": "en",
   "complete": false, "pending": true,
   "cues": [{"start": 0.079, "end": 2.559, "text": "Hello, and welcome back."}]}
  ```

  It looks at the jobs of that video with `subtitles: "translated"` that did not fail and
  were not cancelled, newest first, and answers from the first one that has lines: its whole
  translation (`complete: true`) or the lines translated so far. `cues` are in order of
  `start`, in seconds, and lines without text are left out. `pending` is true while any such
  job of the video is unfinished and its translation is not whole yet: the extension asks
  again. With no such job, or none with lines, `job_id` and `language` are null and `cues` is
  empty. A video ID that is not valid answers 400, as `GET /v1/videos/{video_id}` does.
  The protocol number stays 1: an older server answers 404 for the route, which the
  extension takes as "no subtitles".

**The extension.**

- The manifest gains a content script for `https://www.youtube.com/*` (`content.js` and
  `content.css`, at `document_idle`) and `web_accessible_resources`, matched to the same
  origin, for the modules of `extension/lib/` that the script imports. No entry joins
  `permissions`; Chrome asks for "read and change your data on www.youtube.com" when the
  extension is reloaded.
- The content script never talks to the bridge, which refuses web origins: it asks the
  service worker with `chrome.runtime.sendMessage`, and the worker asks the bridge with the
  port of the choices and answers with the subtitles, or that it has none.
- It asks on a watch page after the page loads and after each of YouTube's own navigations,
  when the panel tells it that a job was added, and every 2 seconds while the last answer
  said `pending`. It does not poll otherwise.
- The overlay is an element inside YouTube's player element, so it also shows in theatre and
  full-screen mode: bottom centre, above the controls, light text on a translucent dark box,
  sized with the player, never catching clicks. It shows the cue at the video's current
  time, follows seeking and the playback rate, and is hidden while an ad plays, while the
  checkbox is off, and on pages that are not watch pages. Text from the server is set as
  text, never as HTML.
- Whole translations are kept in `chrome.storage.local`, for the 10 videos shown last, so a
  video's translation shows again while `utmax-mcp` is not running. An answer of the server
  with lines replaces what is kept.
- The choices gain `overlay` (true by default), which the checkbox sets.
- "Show on video" is enabled when the video has subtitles, "Translate to" is chosen and the
  tab is a watch page on www.youtube.com (not a Short). It posts
  `{video, output: "player", subtitles: "translated", language}`, turns the checkbox on and
  tells the tab's content script. A done `player` job reads "Showing on the video" and has
  no path.
- When the tab's content script does not answer (the tab was open before the extension was
  loaded or reloaded), the panel says "Reload this YouTube tab to show the subtitles on it."
  When an older `utmax-mcp` refuses the output `player`, it says that `utmax-mcp` is older
  than the extension and to restart the assistant.
- The content script keeps a whole translation once, not again at every poll that answers
  the same one, and leaves the page alone for a video without lines. While the video plays
  it looks again when the next line starts or ends, not at every frame.

**Testing.** The server as the other jobs and routes, including the lines of a translation
that is half done. In Node: finding the cue at a time, the bridge client's new call, the
choices and what the panel shows. The content script is syntax-checked, and a Python test
checks that the files the manifest names exist. YouTube's page is tried by hand; the
checklist gains those checks.

**Risk.** YouTube can change its page. The script finds the player by `#movie_player`, then
by `.html5-video-player`, and does nothing when neither is there.

### 5.9 Saved translations

Added after section 5.8 was tried by hand. The maintainer had the assistant translate a
54-minute video (1430 lines) for the player and asked whether the translation was downloaded:
he wants to see it when he opens the video again, and to pick it. In section 5.8 a
translation lives in the server's memory, which ends with the assistant's session, and in the
browser, for 10 videos and one language each, and nothing lists it.

**What the user sees.** Every translation that is made is saved as a subtitle file in the
folder `translations` inside the download folder, named like the other subtitle files
(`{title} [{video_id}].{language}.srt`). The panel lists the saved translations of the tab's
video under "Saved translations", one button per language, such as "Turkish (Türkçe)", with
the one that shows on the player marked. A click shows that translation on the player at
once: nothing is translated and the assistant is not needed. A video that is opened again
shows the translation that showed last. "Download", "Subtitles only" and "Show on video" with
a saved language use the saved translation.

**Approaches.** Keeping more in the browser and listing that (lost with the browser's data,
one browser, no file); a JSON store in a data folder (exact, but not a file the user can
use); subtitle files in the download folder (chosen: the user has real `.srt` files, the
store needs no format of its own, and deleting a file forgets the translation).

**The server.**

- A translation made by a translator (the assistant or the server's model) is saved when it
  is whole, before the job goes on: `write_subtitles` into `<download folder>/translations`.
  Tracks from YouTube that a job uses instead of a translation (written by people, or already
  in the target language) are not saved. Another saved file of the same video and language is
  removed, so there is one file per video and language, also after the video's title
  changed. A translation that cannot be saved is logged, and the job goes on.
- The saved translations of a video are the files in that folder named
  `{anything} [{video_id}].{language}.srt` or `{video_id}.{language}.srt`, where `language`
  matches the server's language-code pattern. The video ID is compared exactly, also on file
  systems that ignore case. The translation used last is the file modified last.
- A job that needs a translation looks on the board first (section 5.8), then among the saved
  translations, and uses the saved one with the note `used the saved translation`. It then
  asks YouTube only for what its file needs: a `player` job asks nothing, and an `.mp4`
  fetches the original track it keeps. A saved file without a cue, or one that cannot be
  read, counts as not saved. The loaded translation's `translator` is `"utmax"` (who made it
  is not in the file), and a job that asks YouTube nothing has the title of the file name.
- A `player` job still has no `path`: the saved file belongs to the store, not to the job.
  A `player` job that ends `done` with a translation that is saved marks it as used last
  (it sets the file's modification time to now), whether the translation came from the file
  or from the board or was just made.
- `GET /v1/videos/{video_id}/subtitles` answers as in section 5.8 from the jobs on the board.
  When no job of the video has lines, it answers the saved translation used last: `job_id`
  null, its `language`, `complete` true, and `pending` as before.
- `GET /v1/videos/{video_id}/translations` answers what the panel lists:

  ```json
  {"video_id": "M7lc1UVf-VE", "showing": "tr",
   "translations": [{"language": "tr",
                     "path": "C:\\Users\\me\\Downloads\\utmax\\translations\\Title [M7lc1UVf-VE].tr.srt"}]}
  ```

  `translations` holds the saved translations of the video, the one used last first.
  `showing` is the `language` that `GET /v1/videos/{video_id}/subtitles` answers at this
  moment, or null. The route reads file names only and asks YouTube nothing. A video ID that
  is not valid answers 400. The protocol number stays 1: an older server answers 404, which
  the extension takes as "no saved translations".

**The extension.**

- The bridge client gains `translations(videoId)`: the answer, or null for 404.
- The panel asks for the saved translations when it opens on a video, after a job it posted,
  and when a job of that video ends. With at least one it shows the row "Saved
  translations": one button per translation, labelled with the language's name from the
  language list (the code when the list does not have it), the path as its tooltip, and
  pressed (`aria-pressed`) when it is the one showing. Without any the row is hidden.
- A click posts `{video, output: "player", subtitles: "translated", language}`, turns the
  checkbox "Show translated subtitles on the video" on and tells the tab's content script,
  as "Show on video" does. It changes none of the other choices. The buttons are enabled
  while the panel is connected and the tab is a watch page on www.youtube.com; they do not
  need the video's tracks.
- The content script and the service worker stay as they are: they ask
  `GET /v1/videos/{video_id}/subtitles`, which now answers saved translations too. What the
  browser keeps (section 5.8) still shows a translation while `utmax-mcp` is not running.

**Testing.** The store by itself in a temporary folder: saving, replacing a file that has
another title, listing, the order by use, loading, a file without cues, and a video ID that
differs only by case. The jobs: a translation is saved; a new board on the same folder uses
it for `player`, "subtitles" and `.mp3` without a translator and for `.mp4` with the original
track; YouTube's tracks are not saved. The two routes. In Node: the bridge client's new call
and what the panel lists. The tests set modification times themselves and never sleep. By
hand: the checklist gains translating, restarting the assistant, opening the video again and
picking the translation.

## 6. Repository, documentation, release

- The work happens on the local branch `m14-chrome-extension`. Nothing is pushed or merged
  without the maintainer's word.
- `CHANGELOG.md` gets a `0.3.0 — not yet released` section. The version number stays as it is
  until the release.
- `README.md` gets a "Chrome extension" section: installing with "Load unpacked", what the
  panel does, the sentence to say to the assistant, the two new environment variables, and
  that the extension is not in the Chrome Web Store.
- `extension/` is not part of the wheel.

## 7. Testing

- Python, offline: the jobs and their states, the bridge over a real loopback socket on a free
  port, every refusal rule of section 5.2, the two tools with a fake client as in `tests/mcp`
  (a whole translation through `extension_next` and `extension_deliver`, a wrong answer that
  is corrected, abandoned work that comes back, a cancelled job), the instructions text, and
  the takeover of a taken port. No test uses the default port, and the existing tests that
  start the server turn the bridge off or give it a free port.
- `utmax.mcp` keeps to the rules `tests/mcp/test_package.py` checks: it uses utmax through
  its public API and `utmax.core`, and importing `utmax.mcp` loads only the standard library.
- A Python test reads the extension's language file (61 entries, English first, the rest
  sorted by English name, unique codes that `utmax.core.languages` knows and that match the
  server's language-code pattern) and the manifest (version 3, exactly the permissions of
  section 5.6).
- JavaScript: the logic without the browser (URL to video ID, status to what the panel shows,
  the bridge client with a fake `fetch`) is tested with `node --test`, Node's built-in runner.
  CI gets a job for it that uses the Node the runner already has, so no new action is added.
- By hand in Chrome, as a checklist in the docs: loading the extension, the bulb on and off,
  MP4, MP3, original subtitles, translated subtitles through an assistant, cancelling, a file
  that is already there, a second session, and a web page that cannot reach the bridge.

## 8. Risks

| Risk | What is done about it |
|---|---|
| A long `extension_next` wait may not return to the assistant in some client (Claude Code moves calls over 2 minutes to the background) | `wait_seconds` is an argument with one default constant; the instructions tell the assistant to shorten it after a timeout; the checklist tries it in Claude Code |
| Chrome's local-network checks may ask for a permission before the popup can reach `127.0.0.1` | The checklist tries it; the README documents what Chrome asks |
| The assistant translates a long video slowly | The panel shows the state; `UTMAX_TRANSLATOR` is the fast path and is used when set |
| The port is taken by another program | `UTMAX_EXTENSION_PORT` and the port setting in the extension |
| Another installed extension can use the bridge | Accepted: it can only start downloads into the download folder; pinning the extension's ID is a later hardening |

## 9. Later

Waking the assistant without it listening (Claude Code channels, or `claude -p` as a
translator); YouTube's own machine translation (`youtube_translation`) as an instant choice
when no assistant listens; downloading while the translation is written; a quality picker;
styling the subtitles on the player (size, place, colours); a list of every saved translation,
across videos; saving the translations the assistant passes to `download` and
`save_subtitles`; removing a saved translation from the panel; pinning the extension's ID; a
zip of the extension in GitHub releases; Firefox.

## 10. Calls made by the designer

The maintainer approved the approach, the panel and the rules of section 5.6. These calls
were made while writing the design and are his to overturn:

- The bridge is on by default, on port 47813.
- The panel is the toolbar popup, not a side panel.
- The 60 languages of section 5.7, and showing each with its own name.
- A track written by people in the target language is used instead of a translation.
- A source track already in the target language, even auto-generated, is used instead of a
  translation (found in a hand test: an English video, left at "English", asked the
  assistant to translate 1430 cues from English into English).
- An `.mp4` with a translation keeps the original track as well.
- The skip check looks at the media file only; "Subtitles only" always writes its file.
- The assistant answers batches of the library's translation engine instead of handing back
  a whole subtitle file (found by the builder check: a long video's file does not fit into
  one tool call).
- Any Chrome extension's origin is accepted; web origins are refused.
- Section 5.8, after the maintainer said the translation must show on the player: "Show on
  video" is its own button and writes no file; every translation of the video shows on the
  player, the newest first; half-done translations show; the 10 videos shown last are kept
  in the browser; a translation that is on the board is used again.
- Section 5.9, after the maintainer asked whether the translation was downloaded and said he
  must see it and pick it when he opens the video again: translations are saved as `.srt`
  files in `translations` inside the download folder; the panel lists those of the tab's
  video and a click shows one; the translation used last shows by itself; only translations
  that were made are saved, not YouTube's tracks.

## 11. Left to the builder

The split into modules and their names; which standard-library server the bridge uses; the
exact wording of the panel and of the instructions; polling intervals; the look of the panel
within the sketch; how the icons are produced; caching of `GET /v1/videos`; the layout of the
extension's files.
