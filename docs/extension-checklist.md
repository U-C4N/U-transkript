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

## Subtitles on the player

Before these checks, reload the extension (Chrome asks for access to www.youtube.com: allow
it), reload the YouTube tab once, and restart the assistant so it runs `utmax-mcp` from this
branch.

- [ ] **Lines while translating:** "Show on video" with "Translate to" Turkish, the assistant
  listening, on a video of several minutes: the job reads "Translating", the first Turkish
  lines appear on the player after the first answered batch, in time with the speech, and the
  rest fill in while the job runs. When it is done, the job reads "Showing on the video" with
  no path, and no file is in the download folder.
- [ ] **Seeking and speed:** jumping forward and back shows the line of the new moment at
  once; at 2x speed the lines keep in time. Paused, the line stays.
- [ ] **Full screen and theatre mode:** the lines show in both, bottom centre, sized with the
  player, above the controls while they show and lower when they hide. Clicks on the video
  still pause it, and the settings menu is not covered.
- [ ] **An ad:** while an ad plays, no line shows; after it, the lines come back.
- [ ] **The checkbox:** turning off "Show translated subtitles on the video" hides the lines
  in the open YouTube tab at once; turning it on shows them again.
- [ ] **Another video in the same tab:** clicking another video (and going back with the
  browser's back button) shows no line of the first video; the second shows its own
  translation, or none.
- [ ] **A translation made before:** "Download" with "Translate to" Turkish of a video already
  shown on the player asks the assistant nothing (the job says it used the translation made
  earlier), and the other way round; a "Subtitles only" translation shows on the player too.
- [ ] **Without utmax-mcp:** after the assistant quits, reloading the tab of a video translated
  before still shows its translation.
- [ ] **Not a watch page:** on the home page, a channel and a Short, nothing shows and the
  page works as before; on a Short, "Show on video" is disabled. In the DevTools console of a
  YouTube tab no error of utmax appears.
- [ ] **Reloading the extension:** after the extension is reloaded, a YouTube tab that was
  open shows no error in its console. "Show on video" in it says "Reload this YouTube tab to
  show the subtitles on it."; after reloading the tab the lines show.
- [ ] **An older utmax-mcp:** with the assistant still running a `utmax-mcp` started before
  this branch, "Show on video" says that utmax-mcp is older than the extension and to restart
  the assistant.

## Saved translations

- [ ] **Saved when made:** "Show on video" with "Translate to" Turkish, the assistant
  listening: when the job is done, `translations/{title} [{id}].tr.srt` is in the download
  folder, and the panel shows "Saved translations" with the button "Turkish (Türkçe)" pressed;
  its tooltip is the file's path. A video with no saved translation shows no such row.
- [ ] **After a restart:** quit the assistant and start it again (do not say *serve the utmax
  extension*), open the video again: the Turkish lines show on the player without a click, and
  the panel lists Turkish. "Download" or "Subtitles only" with "Translate to" Turkish asks the
  assistant nothing; the job says it used the saved translation.
- [ ] **Picking a translation:** with two languages saved for one video, the one shown last is
  pressed; a click on the other shows its lines on the player at once, presses it, turns on
  "Show translated subtitles on the video" when it was off, and changes no other choice. Off a
  watch page, such as a Short, the buttons are disabled.
- [ ] **Translated once:** "Show on video" in a language that is saved ends at once with "used
  the saved translation", and the assistant is asked nothing. A track written by people in the
  target language is used and not saved.
- [ ] **Deleting a file:** delete a saved file and restart the assistant; opening the panel on
  the video no longer lists that language, and "Show on video" in it translates again.
- [ ] **A folder that cannot be written:** with `UTMAX_DOWNLOAD_DIR` on a read-only folder, a
  translation still shows on the player and the job ends done; nothing is listed.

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
