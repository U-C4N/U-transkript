<h1 align="center">
  <img src="https://raw.githubusercontent.com/U-C4N/U-transkript/main/docs/readme/hero.webp" alt="u-transcript max" width="100%">
</h1>

<p align="center">
  <a href="https://pypi.org/project/u-transcript-max/"><img src="https://img.shields.io/pypi/v/u-transcript-max" alt="PyPI"></a>
  <a href="https://pypi.org/project/u-transcript-max/"><img src="https://img.shields.io/pypi/pyversions/u-transcript-max" alt="Python"></a>
  <a href="https://github.com/U-C4N/U-transkript/actions/workflows/ci.yml"><img src="https://github.com/U-C4N/U-transkript/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
</p>

<p align="center">
  <b>YouTube transcripts, AI translation and downloads for Python — with zero dependencies.</b><br>
  Its MCP server lets Claude, Codex and other AI assistants use them too.
</p>

<p align="center">
  <a href="https://github.com/U-C4N/U-transkript#install">Install</a> ·
  <a href="https://github.com/U-C4N/U-transkript#quickstart">Quickstart</a> ·
  <a href="https://github.com/U-C4N/U-transkript#mcp-server">MCP server</a> ·
  <a href="https://github.com/U-C4N/U-transkript#chrome-extension">Chrome extension</a> ·
  <a href="https://github.com/U-C4N/U-transkript#how-it-works">How it works</a>
</p>

> **Beta.** 0.2 is settled enough to build on. Changes until 1.0 are listed in the
> [CHANGELOG](https://github.com/U-C4N/U-transkript/blob/main/CHANGELOG.md); the design lives
> in [docs/design](https://github.com/U-C4N/U-transkript/tree/main/docs/design).

- **Transcripts** of any video, playlist or channel: every language, written by people or
  generated, as SRT, WebVTT, JSON or text.
- **AI translation** that keeps every timing (Claude, Gemini, Grok, OpenAI and compatible
  servers such as Ollama, OpenRouter), and bilingual subtitles.
- **Downloads in the best quality** a file holds: AV1 or H.264 up to 8K, HDR and 60 fps in
  `.mp4`; every picture and Opus audio in `.mkv`, including VP9 in 4K when YouTube has no AV1
  of that size (also `.webm`, `.mov`, `.m4a`, `.mp3`). Subtitles are switchable tracks, and
  dubbed videos keep their original audio. Parallel and resumable; no ffmpeg needed except
  for `.mp3`.
- **A drop-in replacement** for youtube-transcript-api.
- **An MCP server** for Claude, Codex and other AI assistants.
- **A Chrome extension** for the YouTube video in the current tab: one click downloads it as
  `.mp4` or `.mp3` with its own or translated subtitles, or shows translated subtitles on
  YouTube's player while you watch. It works through the MCP server and saves every
  translation, so you can pick it again later.

## Install

From [PyPI](https://pypi.org/project/u-transcript-max/), on Python 3.11 or newer:

```bash
pip install u-transcript-max          # the library, no dependencies
pip install "u-transcript-max[mcp]"   # plus the MCP server, utmax-mcp
```

AI translation calls the provider's official SDK with your own API key: add the `claude`,
`gemini`, `grok`, `openai` or `openrouter` extra, or `ai` for all of them. Any model id works;
these are the newest:

| Provider | Models | Key |
|---|---|---|
| `claude` | `claude-opus-5-5` and the other Claude 5 models | `ANTHROPIC_API_KEY` |
| `gemini` | `gemini-3.8-flash`, `gemini-4-argon` | `GEMINI_API_KEY` |
| `grok` | `grok-4.7` | `XAI_API_KEY` |
| `openai` | `gpt-6-astra`, or any model of an OpenAI-compatible server | `OPENAI_API_KEY` |
| `openrouter` | any OpenRouter model, such as `anthropic/claude-opus-5.5` | `OPENROUTER_API_KEY` |

`effort="low"` makes the thinking models answer faster.

## Quickstart

```python
import utmax

transcript = utmax.fetch("https://youtu.be/dQw4w9WgXcQ")  # the spoken language, manual first
transcript.save("rick.srt")  # also .vtt, .json and .txt

turkish = utmax.translate(transcript, "tr", model="claude=claude-opus-5-5")  # needs [claude]
utmax.bilingual(transcript, turkish).save("rick.en+tr.srt")

utmax.download("dQw4w9WgXcQ", "rick.mp4")  # the best picture (AV1 up to 8K), English subtitles
utmax.download("dQw4w9WgXcQ", "rick.mkv")  # every picture YouTube has (VP9 too) with Opus audio
utmax.download("dQw4w9WgXcQ", "rick-medium.mp4", quality="medium")  # at most 720p
utmax.download("dQw4w9WgXcQ", "rick-low.mp4", quality="low")  # at most 360p, smaller audio
utmax.download("dQw4w9WgXcQ", "rick-1080.mp4", resolution=1080)  # at most 1080p
utmax.download("dQw4w9WgXcQ", "rick.mp4", quality="compat")  # H.264 up to 1080p, plays anywhere
utmax.download("dQw4w9WgXcQ", "rick.m4a")  # the audio only
print([f.label for f in utmax.list_formats("dQw4w9WgXcQ") if f.kind == "video"])

videos = utmax.list_videos("@RickAstleyYT", kind="videos", limit=20)
utmax.fetch_many(videos, out_dir="subs")  # one .srt per video
```

Coming from youtube-transcript-api? Change one import:

```python
from utmax.compat import YouTubeTranscriptApi
```

## MCP server

`utmax-mcp` gives an AI assistant eight tools: `list_tracks`, `get_transcript`,
`list_formats`, `list_videos`, `download` and `save_subtitles`, and `extension_next` and
`extension_deliver` for the Chrome extension below. It needs no API key. Ask it to download a video
and it starts at once, in the highest quality (as `.mp4`, or `.mkv` when only that holds the
largest picture) with subtitles in the spoken language; say
"medium quality" (at most 720p), "low quality" (at most 360p), a resolution, a file type or
other subtitles when you want them. Ask for a translation and it translates the subtitles
itself. Things to ask:

- *"Download https://youtu.be/ZcDFZzsp3_Y with Turkish subtitles."* The assistant
  translates the English subtitles itself and downloads a 4K `.mp4` with English and Turkish
  tracks (Turkish on by default).
- *"Download this video in low quality."*
- *"Save the subtitles of this video, translated into German."*
- *"List the last 20 videos of @RickAstleyYT and summarize the newest one."*

Files go to `~/Downloads/utmax`. The commands below start the server with `uvx` from
[uv](https://docs.astral.sh/uv/getting-started/installation/), which installs it from PyPI;
`@latest` makes it move to each new release the next time the client starts the server.

### Claude Code

```bash
claude mcp add --scope user utmax -- uvx --from "u-transcript-max[mcp]@latest" utmax-mcp
```

`claude mcp get utmax` should say `Connected`; inside Claude Code, `/mcp` lists the server.

### Codex

```bash
codex mcp add utmax -- uvx --from "u-transcript-max[mcp]@latest" utmax-mcp
```

A long download can outlast Codex's default tool timeout, and the first start installs the
server, so give it more time in `~/.codex/config.toml` (the CLI and the IDE extension share this
file):

```toml
[mcp_servers.utmax]
command = "uvx"
args = ["--from", "u-transcript-max[mcp]@latest", "utmax-mcp"]
startup_timeout_sec = 60
tool_timeout_sec = 1800
```

### Claude Desktop

Open Settings → Developer → Edit Config, add the server to `claude_desktop_config.json` and
restart Claude Desktop:

```json
{
  "mcpServers": {
    "utmax": {
      "command": "uvx",
      "args": ["--from", "u-transcript-max[mcp]@latest", "utmax-mcp"]
    }
  }
}
```

If Claude Desktop cannot find `uvx`, put its full path in `command` (`which uvx`, or
`where uvx` on Windows).

### Other clients and settings

Any MCP client that starts stdio servers can run the same command, or `utmax-mcp` after
`pip install "u-transcript-max[mcp]"`. Environment variables change the defaults:

| Variable | Default | Meaning |
|---|---|---|
| `UTMAX_DOWNLOAD_DIR` | `~/Downloads/utmax` | where `download` saves files, and the extension's translations in its folder `translations` |
| `UTMAX_PROXY` | none | an `http://[user:password@]host:port` proxy for YouTube |
| `UTMAX_FFMPEG` | `ffmpeg` on `PATH` | the ffmpeg that makes `.mp3` files |
| `UTMAX_TRANSLATOR` | none | a model the server translates subtitles with, such as `gemini=gemini-3.8-flash` |
| `UTMAX_TRANSLATOR_EFFORT` | `low` | how long that model thinks: `low` is the fastest; `default` leaves it to the model |
| `UTMAX_EXTENSION` | on | `0` turns off the bridge for the Chrome extension, and the server opens no port |
| `UTMAX_EXTENSION_PORT` | `47813` | the port of that bridge, on `127.0.0.1` |

Set them with `-e NAME=value` in Claude Code, `--env NAME=value` in Codex, or an `"env"` object
in Claude Desktop.

### Faster translated subtitles

Without `UTMAX_TRANSLATOR`, the assistant writes every translation itself, which takes a while
for a long video. With it, the server translates through the provider's API, many lines at
once. Add the provider's extra and its key, for example Gemini in Claude Code:

```bash
claude mcp add --scope user utmax -e UTMAX_TRANSLATOR=gemini=gemini-3.8-flash \
  -e GEMINI_API_KEY=... -- uvx --from "u-transcript-max[mcp,gemini]@latest" utmax-mcp
```

Any provider works the same way: `grok=grok-4.7` with `[mcp,grok]` and `XAI_API_KEY`,
`openai=gpt-6-astra` with `[mcp,openai]` and `OPENAI_API_KEY`, or `claude=claude-opus-5-5`
with `[mcp,claude]` and `ANTHROPIC_API_KEY`.

## Chrome extension

The extension works on the YouTube video in the current tab:

- it downloads the video as `.mp4` or `.mp3` in the highest quality, with the video's own
  subtitles or with subtitles translated into one of 61 languages;
- it shows translated subtitles on YouTube's own player while you watch, also while they are
  still being translated;
- it saves every translation as an `.srt` file, so when you open the video again you pick the
  translation in the panel and it shows at once.

<p align="center">
  <img src="https://raw.githubusercontent.com/U-C4N/U-transkript/main/docs/readme/extension.webp" alt="A video player with translated subtitles beside the extension's panel: its bulb is lit, four saved translations are listed, and each one that is picked shows its line on the player" width="100%">
</p>

It does none of the work itself: it is a remote control for the `utmax-mcp` that your AI
assistant already runs, and a light bulb in its panel is lit while it is connected to it. So
it needs no API key, and the files go to the same folder as the `download` tool's.

The Chrome Web Store does not accept YouTube downloaders, so the extension is not there; you
load it from a clone of this repository. It needs `utmax-mcp` 0.3.0 or newer, set up as above.

1. Get the `extension` folder: `git clone https://github.com/U-C4N/U-transkript`, or download
   the repository as a ZIP and unpack it.
2. Open `chrome://extensions` and turn on "Developer mode" (top right).
3. Click "Load unpacked" and pick the `extension` folder.
4. Pin utmax to the toolbar from the puzzle-piece menu.

Chrome runs the extension from that folder, so keep it; after a `git pull`, click the reload
arrow on the extension's card. If Chrome asks whether utmax may connect to apps and services
on this device, allow it: that is how the panel reaches `utmax-mcp`.

A clone can be ahead of the release on PyPI. To run the `utmax-mcp` of the same clone, so that
it always matches the extension, start it with `uv run` instead of `uvx`, for example in
Claude Code:

```bash
claude mcp add --scope user utmax -- uv run --directory /path/to/U-transkript --extra mcp utmax-mcp
```

On a video page, click the utmax icon. The panel shows the video's title and lets you pick:

- **Format:** MP4 or MP3.
- **Subtitles:** none, the video's own (embedded in the `.mp4`, an `.srt` next to the `.mp3`),
  or translated into a language from the list. A translated `.mp4` keeps the original track
  too, with the translation on by default.
- **Download**, or **Subtitles only**, which writes just the `.srt`.
- **Show on video**, which translates the subtitles into the chosen language and shows them on
  YouTube's player; the translation is saved, so it can be shown again later.
- **Saved translations**, a row with one button per language the video is translated into
  already: a click shows that translation on the player at once.

The panel shows the progress of every job, also after you close it and open it again, and the
file's path when it is done. A file that is already there ends the job at once as "Already
downloaded", with "Download again" next to it. The panel remembers your choices. While the bulb
is off, everything is disabled: start your assistant, and it starts `utmax-mcp` with it.

**Translations.** When the video has a track written by people in that language, it is used
and nothing is translated; so is the video's own track, even auto-generated, when it is in
that language already. Otherwise the assistant translates, in your session, so say this to it
once:

> *serve the utmax extension*

It then waits for work, translates each batch of lines and goes on until you tell it to stop.
Until you say it, a translation job waits ("Waiting for the assistant") and the panel says the
assistant is not listening; downloads without a translation do not wait. In Codex, the
`tool_timeout_sec = 1800` above also covers the wait, which lasts up to 25 minutes per call.
With `UTMAX_TRANSLATOR` set, the server translates at once instead, which is much faster for a
long video, and you need not say anything.

**On the player.** "Show on video" shows the translation on YouTube's own player, also in
theatre and full-screen mode, in time with the video. While the assistant translates, the
lines it has translated already show, so the first ones appear after its first batch. A
translation made for a download or for "Subtitles only" shows on the player as well, and the
checkbox "Show translated subtitles on the video" turns them off and on. The extension keeps
the whole translations of the last 10 videos, so they show again while `utmax-mcp` is not
running. Lines show on watch pages (`youtube.com/watch` and `/live/`), not on Shorts, where
"Show on video" is disabled.

For this the extension reads YouTube's pages: when you reload it after an update, Chrome asks
whether utmax may read and change your data on www.youtube.com; allow it, or the button does
nothing. Reload the YouTube tabs that were open once, so the new extension reaches them; the
panel says so when "Show on video" cannot reach the tab. Restart your assistant too, so it
starts the new `utmax-mcp`: an older one refuses "Show on video", and the panel says that it is
older than the extension.

**Saved translations.** Every translation that is made is saved as a subtitle file in the
folder `translations` inside the download folder (`~/Downloads/utmax/translations`, or under
`UTMAX_DOWNLOAD_DIR`), named like the other subtitle files,
`{title} [{video_id}].{language}.srt`, one file per video and language. It stays there when
the assistant restarts. When you open the video again, the panel lists its saved translations
under "Saved translations", one button per language, such as "Turkish (Türkçe)", with the one
that shows on the player marked; hover over a button to see its file. A click shows that
translation on the player at once: nothing is translated, so the assistant need not be
listening. A video you open again shows the translation that showed last. Delete a file to
forget its translation once the assistant restarts; until then the running server still
remembers it. An older `utmax-mcp` saves nothing, and the panel lists nothing.

A translation is made once per video and language: a job that needs one uses the whole
translation an earlier job of the same video and language made ("used the translation made
earlier") or the saved one ("used the saved translation"), and asks the assistant nothing. So
"Download", "Subtitles only" and "Show on video" in a language that is translated already, in
any order and also after a restart, finish without the assistant.

**The bridge.** The extension talks to `utmax-mcp` over HTTP on `127.0.0.1:47813`. The bridge
listens on that loopback address only and serves only browser extensions: web pages are
refused. When two sessions run `utmax-mcp`, the first one holds the port and the next one takes
it over when the first ends. `UTMAX_EXTENSION=0` turns the bridge off, and
`UTMAX_EXTENSION_PORT` moves it (set the same port under the panel's Settings).

## How it works

The library has no runtime dependencies: it talks to YouTube with the standard library and
writes `.mp4`, `.mov`, `.m4a`, `.mkv` and `.webm` files with its own muxers. The extras add
only the AI providers' SDKs and the MCP SDK.

<p align="center">
  <img src="https://raw.githubusercontent.com/U-C4N/U-transkript/main/docs/readme/architecture.webp" alt="The parts of u-transcript max: the Chrome extension talks to utmax.mcp over HTTP on 127.0.0.1; the interfaces utmax, utmax.compat and utmax.mcp use the services, which use the pure core and the adapters" width="100%">
</p>

<details>
<summary>The same as text</summary>

```
                                                    +------------------+
                                                    | Chrome extension |
                                                    +--------+---------+
                                           HTTP on 127.0.0.1 |
+------------------------------------------------------------v---------+
| Interfaces   utmax (library)     utmax.compat          utmax.mcp     |
|              fetch, translate,   youtube-transcript-   MCP server    |
|              download, ...       api drop-in           and bridge,   |
|                                                        [mcp] extra   |
+-----------------------------------+----------------------------------+
                                    |
+-----------------------------------v----------------------------------+
| Services     transcripts   translation   download   collections      |
+------------------+------------------------------------+--------------+
                   | uses                               | uses
+------------------v-----------------+  +---------------v--------------+
| Pure core (no I/O)                 |  | Adapters (all I/O)           |
|  ids player captions streams       |  |  http: urllib, retry, proxy  |
|  selection formats bilingual       |  |  innertube  watch_page       |
|  media: fmp4 mp4-muxer tx3g        |  |  downloader: parallel+resume |
|         webm matroska              |  |  files  ffmpeg (mp3 only)    |
|  translate: protocol, batches      |  |  providers: claude gemini    |
|                                    |  |   grok openai openrouter     |
+------------------------------------+  +------------------------------+
```

</details>

The pictures on this page are [Three.js](https://threejs.org/) scenes, and the panel in them
is the extension's own. [docs/readme](https://github.com/U-C4N/U-transkript/tree/main/docs/readme) holds the scenes and the
script that renders them.

## Legal

utmax is for personal use, with content you have the right to download or translate. Respect
YouTube's Terms of Service and the rights of the people who made the videos. utmax does not
download DRM-protected streams or videos that need a sign-in. It is not affiliated with or
endorsed by YouTube or Google.

## License

MIT
