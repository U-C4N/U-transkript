# Chrome extension checklist

What to check by hand in Chrome before a release that changes the extension or the bridge, and
after a larger change to either. The automated tests cover the logic; these checks cover what
only a real browser, a real assistant and YouTube show. Write the results (date, Chrome
version, client, pass or fail, notes) into the pull request or the GitHub release notes.

Set up: `utmax-mcp` from this branch in an MCP client (Claude Code first), `UTMAX_TRANSLATOR`
not set unless a check says so, and an empty download folder. The README's commands install
the release from PyPI, which has no bridge before 0.3.0; to run the branch in Claude Code, from
the clone:

```bash
claude mcp add utmax -- uv run --directory "$(pwd)" --extra mcp utmax-mcp
```

Run Claude Code in the clone: the default local scope keeps this server to that folder, and
a `utmax` server set up for all projects stays as it is elsewhere. Remove it afterwards with
`claude mcp remove utmax`.

## Loading and the bulb

- [ ] **Loading:** in `chrome://extensions`, with Developer mode on, "Load unpacked" with the
  `extension` folder loads utmax without errors, and the toolbar icon is grey.
- [ ] **Chrome's local-network permission:** opening the panel for the first time reaches
  `127.0.0.1`. Note whether Chrome asks for a permission (and its exact wording), and check
  that the README says what Chrome asks.
- [ ] **The bulb on:** with the assistant running, the panel's bulb is lit and says
  "connected", and the toolbar icon turns lit within 30 seconds, also after a browser restart.
- [ ] **The bulb off:** after the assistant quits, the bulb goes off within a few seconds,
  every control is disabled, the panel says that `utmax-mcp` is not running, and the toolbar
  icon turns grey.
- [ ] **Not a video:** in a tab that is not a YouTube video the controls are disabled and the
  panel says to open one; the bulb still shows the connection.

## Downloads

- [ ] **MP4:** "Download" with MP4 and no subtitles writes the best `.mp4` into the download
  folder; the job shows "Downloading" with a moving bar, then the file's path, and "Copy"
  copies it.
- [ ] **MP3:** the same with MP3 writes an `.mp3` (ffmpeg on `PATH`).
- [ ] **Original subtitles:** "The video's own" embeds the spoken-language track in the
  `.mp4`, and writes an `.srt` next to an `.mp3`. A video without subtitles disables "The
  video's own" and "Translate to".
- [ ] **Subtitles only:** writes `"{title} [{id}].{language}.srt"`, also when the file is
  already there; it is disabled with "None".
- [ ] **A file that is already there:** a second "Download" of the same video and format ends
  at once as "Already downloaded"; "Download again" downloads it again.
- [ ] **Closing the panel:** a job goes on while the panel is closed, and opening it again
  shows its progress or its result.
- [ ] **Cancelling:** "Cancel" stops a running download and the job shows "Cancelled"; a new
  job for the same video resumes from the partial files.

## Translation

- [ ] **Not listening:** "Translate to" Turkish without a listening assistant leaves the job
  "Waiting for the assistant", and the translation line says to say *serve the utmax
  extension*. A download of another video started meanwhile is not held up.
- [ ] **Translated subtitles through the assistant:** after saying *serve the utmax
  extension*, the line reads "assistant is listening", the job turns "Translating" with a
  moving bar, and the `.mp4` has the original track and the Turkish one, Turkish on by
  default. The assistant goes on without reporting after every batch.
- [ ] **A long wait in Claude Code:** with nothing to do for more than two minutes,
  `extension_next` keeps waiting or moves to the background; a job posted after that still
  reaches the assistant. When a call fails with a timeout, the assistant calls it again with a
  smaller `wait_seconds`. Note what Claude Code did.
- [ ] **A track written by people:** translating into a language the video already has a track
  for, written by people, uses that track; the job says nothing was translated.
- [ ] **Cancelling a translation:** "Cancel" while the assistant translates ends the job as
  "Cancelled", and the assistant's next `extension_deliver` is told to call `extension_next`
  again.
- [ ] **The server translates:** with `UTMAX_TRANSLATOR` set, the line reads "server model
  <model>" and a translation starts at once without the assistant.

## Sessions and safety

- [ ] **A second session:** a second assistant session starts its own `utmax-mcp`. The panel
  stays connected to the first; `extension_next` in the second says that another process holds
  the port. After the first session quits, the second takes the port over within a few
  seconds and the bulb is lit again.
- [ ] **Another port:** with `UTMAX_EXTENSION_PORT` set, the bulb lights after the same port
  is set under the panel's Settings. With `UTMAX_EXTENSION=0`, nothing listens on the port.
- [ ] **A web page cannot reach the bridge:** in the DevTools console of an ordinary web page,
  `fetch("http://127.0.0.1:47813/v1/status")` and the same request with the header
  `X-Utmax-Extension: 1` both fail, and a `POST` to `/v1/jobs` from there starts no job.
