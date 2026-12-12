"""The browser extension's jobs: downloads and subtitle files the extension asks for.

A job downloads a video as ``.mp4`` or ``.mp3``, or writes its subtitles as an ``.srt``, with
no subtitles, the video's own, or a translation. It reuses what the ``download`` and
``save_subtitles`` tools use, so file names, the download folder, the default subtitle track and
the error texts are the same as there. A ``player`` job only translates, for YouTube's player:
it writes no file, and :meth:`JobBoard.subtitles` answers its lines, also while the assistant
is still translating them. A job that needs a translation uses the whole translation of an
earlier job of the same video and language when the board has one, else the translation saved
in the download folder (:mod:`utmax.mcp.translations`) when there is one. Every translation a
translator makes is saved there as soon as it is whole; :meth:`JobBoard.translations` lists the
saved translations of a video.

Three worker threads run the jobs, each one job at a time in order. A job with a translation
goes to the translation thread first: it makes the skip check, fetches the source and uses a
track written by people in the target language when the video has one, or the source itself
when it is in the target language, else the server's translator (``UTMAX_TRANSLATOR``). Only a
job that needs the assistant goes on to the assistant thread, which translates through the
:class:`~utmax.mcp.assistant.WorkDesk` one job at a time, in the order the jobs were made.
Every other job, and every job whose translation is finished, goes to the file thread. So a
job that waits for the assistant does not hold up the others.

Jobs live in memory; the newest ``KEEP`` are kept. The board logs to ``utmax.mcp.jobs``.
"""

from __future__ import annotations

import logging
import queue
import threading
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, cast, get_args

from utmax import Client, __version__
from utmax.core.ids import parse_video_id
from utmax.core.languages import english_name
from utmax.errors import DownloadCancelled, InvalidOption, TranscriptsDisabled, UTMaxError
from utmax.mcp.assistant import AssistantTranslator, WorkDesk
from utmax.mcp.files import (
    FOLDER_SUGGESTION,
    Counter,
    existing_download,
    progress_message,
    write_subtitles,
)
from utmax.mcp.translations import LANGUAGE_CODE as _LANGUAGE_CODE
from utmax.mcp.translations import TranslationStore
from utmax.models import Container, Progress, Segment, Track, TrackList, Transcript

__all__ = ["KEEP", "PROTOCOL", "JobBoard", "ServerTranslate"]

log = logging.getLogger("utmax.mcp.jobs")

PROTOCOL = 1
KEEP = 20
ServerTranslate = Callable[[Transcript, str], Transcript]

Output = Literal["mp4", "mp3", "subtitles", "player"]
Subtitles = Literal["none", "original", "translated"]
State = Literal[
    "queued", "waiting_for_assistant", "translating", "downloading", "done", "failed", "cancelled"
]

_OUTPUTS: tuple[str, ...] = get_args(Output)
_SUBTITLES: tuple[str, ...] = get_args(Subtitles)
_FINAL = frozenset({"done", "failed", "cancelled"})
# Jobs whose translation the player never shows.
_ENDED_BADLY = frozenset({"failed", "cancelled"})
_SHOWING = "showing on the video"
_EARLIER = "used the translation made earlier"
_SAVED = "used the saved translation"
# Seconds close() waits for a worker thread to stop.
_JOIN_TIMEOUT = 5.0
_UNEXPECTED = {
    "message": "The job failed unexpectedly.",
    "suggestion": "Try again; if it keeps failing, restart your AI assistant and report the problem.",
}


@dataclass(eq=False)
class _Job:
    """One job and what its threads learned so far; the board's lock guards it."""

    id: str
    video_id: str
    output: Output
    subtitles: Subtitles
    language: str | None
    overwrite: bool
    created_at: str
    cancel: threading.Event = field(default_factory=threading.Event)
    title: str | None = None
    state: State = "queued"
    progress: float | None = None
    message: str | None = None
    path: str | None = None
    files: list[str] = field(default_factory=list)
    skipped: bool = False
    error: dict[str, str] | None = None
    # Said when the job is done instead of "finished", such as that nothing was translated.
    note: str | None = None
    # Whether the skip check was made, by the first thread that took the job.
    checked: bool = False
    # Whether the job waits for the assistant or is being translated by it.
    asks_assistant: bool = False
    source: Transcript | None = None
    translation: Transcript | None = None
    # While the assistant translates: the cues it translates (those of the prepared source
    # with text, in the engine's order) and the lines answered so far, by the engine's ids.
    cues: tuple[Segment, ...] = ()
    lines: dict[int, str] = field(default_factory=dict)

    @property
    def final(self) -> bool:
        return self.state in _FINAL

    @property
    def key(self) -> tuple[str, str, str, str | None]:
        """What makes two jobs equal: the same video, output, subtitles and language."""
        return (self.video_id, self.output, self.subtitles, self.language)

    def as_json(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "video_id": self.video_id,
            "title": self.title,
            "output": self.output,
            "subtitles": self.subtitles,
            "language": self.language,
            "state": self.state,
            "progress": self.progress,
            "message": self.message,
            "path": self.path,
            "files": list(self.files),
            "skipped": self.skipped,
            "error": None if self.error is None else dict(self.error),
            "created_at": self.created_at,
        }


class JobBoard:
    """The extension's jobs, their three worker threads, and the bridge's answers.

    Args:
        client: what downloads, fetches and translates.
        directory: the download folder.
        desk: where translation work waits for the assistant.
        translator_name: the ``UTMAX_TRANSLATOR`` value, shown in the status.
        server_translate: translates a transcript into a language on the server; when given,
            the assistant is never asked.
    """

    def __init__(
        self,
        client: Client,
        directory: Path,
        desk: WorkDesk,
        *,
        translator_name: str | None = None,
        server_translate: ServerTranslate | None = None,
    ) -> None:
        self._client = client
        self._directory = directory
        self._desk = desk
        self._translator_name = translator_name
        self._server_translate = server_translate
        # Used without the lock: it reads and writes files, and guards itself.
        self._store = TranslationStore(directory)
        self._lock = threading.Lock()
        self._jobs: dict[str, _Job] = {}  # oldest first
        self._translations: queue.SimpleQueue[_Job | None] = queue.SimpleQueue()
        self._assistant: queue.SimpleQueue[_Job | None] = queue.SimpleQueue()
        self._files: queue.SimpleQueue[_Job | None] = queue.SimpleQueue()
        self._threads: list[threading.Thread] = []

    def start(self) -> None:
        """Start the three worker threads; works again after :meth:`close`."""
        with self._lock:
            if self._threads:
                return
            self._threads = [
                threading.Thread(
                    target=self._work, args=(jobs, run), name=f"utmax-jobs-{name}", daemon=True
                )
                for name, jobs, run in (
                    ("translations", self._translations, self._translate),
                    ("assistant", self._assistant, self._assist),
                    ("files", self._files, self._write),
                )
            ]
            for thread in self._threads:
                thread.start()

    def close(self) -> None:
        """Cancel every job that is not finished and stop the worker threads.

        A download that runs stops and keeps its partial files; a translation that waits for
        the assistant ends at once.
        """
        with self._lock:
            for job in self._jobs.values():
                self._cancel(job)
            threads, self._threads = self._threads, []
            # Jobs added from now on wait in new queues for the next start().
            for jobs in (self._translations, self._assistant, self._files):
                jobs.put(None)
            self._translations = queue.SimpleQueue()
            self._assistant = queue.SimpleQueue()
            self._files = queue.SimpleQueue()
        for thread in threads:
            if thread is not threading.current_thread():
                thread.join(_JOIN_TIMEOUT)

    def status(self) -> dict[str, Any]:
        """The ``GET /v1/status`` answer: the server, the translation, and the newest jobs."""
        listening = self._desk.listening()
        with self._lock:
            jobs = [job.as_json() for job in reversed(self._jobs.values())][:KEEP]
        return {
            "name": "utmax",
            "version": __version__,
            "protocol": PROTOCOL,
            "download_dir": str(self._directory),
            "translation": {
                "mode": "assistant" if self._server_translate is None else "server",
                "model": self._translator_name,
                "assistant_listening": listening,
            },
            "jobs": jobs,
        }

    def assistant_jobs(self, *, excluding: str | None = None) -> int:
        """How many jobs wait for the assistant or are being translated by it, apart from the
        job ``excluding``."""
        with self._lock:
            return sum(
                job.asks_assistant and not job.final and job.id != excluding
                for job in self._jobs.values()
            )

    def video(self, video: str) -> dict[str, Any]:
        """The ``GET /v1/videos/{video_id}`` answer: the video and its subtitle tracks, which
        are none for a video without subtitles.

        Raises:
            UTMaxError: the video ID is not valid, or YouTube did not answer.
        """
        video_id = parse_video_id(video)
        try:
            tracks = self._client.list_tracks(video_id)
        except TranscriptsDisabled:
            info = self._client.video_info(video_id)
            listed: list[dict[str, Any]] = []
        else:
            info = tracks.video
            listed = [
                {
                    "language_code": track.language_code,
                    "language": track.language,
                    "is_generated": track.is_generated,
                }
                for track in tracks
            ]
        return {
            "video": {
                "video_id": info.video_id,
                "title": info.title,
                "channel": info.channel,
                "duration_seconds": info.duration,
            },
            "tracks": listed,
        }

    def subtitles(self, video: str) -> dict[str, Any]:
        """The ``GET /v1/videos/{video_id}/subtitles`` answer: the translated lines to show on
        YouTube's player.

        They come from the newest translation of the video, of a job that did not fail and was
        not cancelled, that has lines: its whole translation (``complete``) or the lines the
        assistant answered so far. Without such a job they come from the saved translation used
        last, with ``job_id`` null. ``pending`` is true while such a job is unfinished and its
        translation is not whole yet.

        Raises:
            InvalidVideoId: ``video`` holds no video ID.
        """
        video_id = parse_video_id(video)
        answer: dict[str, Any] = {
            "video_id": video_id,
            "job_id": None,
            "language": None,
            "complete": False,
            "pending": False,
            "cues": [],
        }
        found: list[tuple[float, float, str]] = []
        with self._lock:
            jobs = [
                job
                for job in reversed(self._jobs.values())
                if job.video_id == video_id
                and job.subtitles == "translated"
                and job.state not in _ENDED_BADLY
            ]
            answer["pending"] = any(not job.final and job.translation is None for job in jobs)
            for job in jobs:
                if job.translation is not None:
                    found = [(cue.start, cue.end, cue.text) for cue in job.translation.segments]
                elif job.lines:
                    found = [
                        (job.cues[i].start, job.cues[i].end, text) for i, text in job.lines.items()
                    ]
                else:
                    continue
                answer.update(
                    job_id=job.id, language=job.language, complete=job.translation is not None
                )
                break
        # The files are read without the lock, which the status, asked every second, needs.
        if answer["job_id"] is None:
            saved = self._saved_translation(video_id)
            if saved is not None:
                found = [(cue.start, cue.end, cue.text) for cue in saved.segments]
                answer.update(language=saved.language_code, complete=True)
        answer["cues"] = [
            {"start": round(start, 3), "end": round(end, 3), "text": text}
            for start, end, text in sorted(found, key=lambda cue: cue[0])
            if text.strip()
        ]
        return answer

    def translations(self, video: str) -> dict[str, Any]:
        """The ``GET /v1/videos/{video_id}/translations`` answer: the saved translations of the
        video, used last first, and the language :meth:`subtitles` shows (``showing``). Asks
        YouTube nothing.

        Raises:
            InvalidVideoId: ``video`` holds no video ID.
        """
        video_id = parse_video_id(video)
        saved = self._store.saved(video_id)
        return {
            "video_id": video_id,
            "showing": self.subtitles(video_id)["language"],
            "translations": [{"language": item.language, "path": str(item.path)} for item in saved],
        }

    def _saved_translation(self, video_id: str) -> Transcript | None:
        """The saved translation of ``video_id`` used last that can be read."""
        for saved in self._store.saved(video_id):
            translation = self._store.load(video_id, saved.language)
            if translation is not None:
                return translation
        return None

    def add(self, request: Mapping[str, Any]) -> dict[str, Any]:
        """Make the job ``request`` asks for (``video``, ``output``, ``subtitles``,
        ``language``, ``overwrite``); an equal job that is not finished is answered instead.

        Raises:
            InvalidOption: a field is missing or not one of its values.
            InvalidVideoId: ``video`` holds no video ID.
        """
        video_id, output, subtitles, language, overwrite = _validate(request)
        with self._lock:
            for job in self._jobs.values():
                if not job.final and job.key == (video_id, output, subtitles, language):
                    return job.as_json()
            job = _Job(
                id=uuid.uuid4().hex,
                video_id=video_id,
                output=output,
                subtitles=subtitles,
                language=language,
                overwrite=overwrite,
                created_at=datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z"),
            )
            self._jobs[job.id] = job
            self._forget_old()
            log.debug("job %s is %s", job.id, job.state)
            (self._translations if subtitles == "translated" else self._files).put(job)
            return job.as_json()

    def cancel(self, job_id: str) -> dict[str, Any]:
        """Cancel the job ``job_id`` unless it is finished; the job.

        Raises:
            KeyError: there is no such job.
        """
        with self._lock:
            job = self._jobs[job_id]
            self._cancel(job)
            return job.as_json()

    # The worker threads.

    def _work(self, jobs: queue.SimpleQueue[_Job | None], run: Callable[[_Job], None]) -> None:
        """Run the jobs of ``jobs`` one at a time until it hands out ``None``."""
        while True:
            job = jobs.get()
            if job is None:
                return
            with self._lock:
                if job.final:
                    continue
            try:
                run(job)
            except Exception as error:
                self._fail(job, error)

    def _translate(self, job: _Job) -> None:
        """The translation thread: the skip check, a translation made earlier, a saved
        translation, the source, then a track written by people, the source itself when it is
        in the target language, or the server's translation, which is saved; a job that needs
        the assistant goes on to its thread. Nothing here waits for the assistant."""
        kind = _media(job.output)
        if kind is not None and self._skipped(job, kind):
            return
        if self._reused(job):
            return
        language = job.language or ""
        saved = self._store.load(job.video_id, language)
        if saved is not None:
            # Only a download asks YouTube, which names the job; the others take the file's name.
            if kind is None:
                self._update(job, title=saved.video.title)
            self._translated(job, None, saved, _SAVED)
            return
        self._update(job, message="fetching the subtitles")
        tracks = self._client.list_tracks(job.video_id)
        self._update(job, title=tracks.video.title)
        source = tracks.find().fetch()
        name = english_name(language)
        written = _written_by_people(tracks, source, language)
        if written is not None:
            translation = written if isinstance(written, Transcript) else written.fetch()
            note = f"used the {name} subtitles written by people; nothing was translated"
            self._translated(job, source, translation, note)
        elif name is not None and english_name(source.language_code) == name:
            note = f"the subtitles are already in {name}; nothing was translated"
            self._translated(job, source, source, note)
        elif self._server_translate is not None:
            self._update(job, state="translating", message="translating")
            translation = self._server_translate(source, language)
            self._store.save(translation)
            self._translated(job, source, translation, None)
        else:
            with self._lock:
                if job.final:
                    return
                job.source, job.asks_assistant = source, True
                self._set(job, "waiting_for_assistant", message="waiting for the assistant")
                assistant = self._assistant
            assistant.put(job)

    def _assist(self, job: _Job) -> None:
        """The assistant thread: the job's translation, written by the assistant and saved,
        unless a job that was translated meanwhile made it already."""
        source = job.source
        assert source is not None
        try:
            if self._reused(job):
                return
            translation = self._ask_assistant(job, source, job.language or "")
        finally:
            with self._lock:
                job.asks_assistant = False
        self._store.save(translation)
        self._translated(job, source, translation, None)

    def _reused(self, job: _Job) -> bool:
        """Whether ``job`` is taken care of: ended, or given the whole translation of another
        job of the same video and language, whatever became of that job's files. That job may
        have no source, when its translation was a saved one."""
        with self._lock:
            if job.final:
                return True
            earlier = next(
                (
                    other
                    for other in reversed(self._jobs.values())
                    if other is not job
                    and other.translation is not None
                    and other.video_id == job.video_id
                    and other.language == job.language
                ),
                None,
            )
            if earlier is None:
                return False
            source, translation, title = earlier.source, earlier.translation, earlier.title
        assert translation is not None
        self._update(job, title=title)
        self._translated(job, source, translation, _EARLIER)
        return True

    def _translated(
        self, job: _Job, source: Transcript | None, translation: Transcript, note: str | None
    ) -> None:
        """The translation of ``job`` is ready: on to the file thread, or done for the player,
        which marks its saved translation as used last. ``source`` is ``None`` for a saved
        translation; an ``.mp4`` fetches it then."""
        with self._lock:
            if job.final:
                return
            job.source, job.translation, job.note = source, translation, note
            files: queue.SimpleQueue[_Job | None] | None = None
            if job.output == "player":
                self._set(
                    job,
                    "done",
                    progress=1.0,
                    message=note or _SHOWING,
                    path=None,
                    files=[],
                    skipped=False,
                )
            else:
                self._set(job, "queued", progress=None, message="waiting for the download")
                files = self._files
        if files is None:
            self._store.touch(job.video_id, job.language or "")
        else:
            files.put(job)

    def _ask_assistant(self, job: _Job, source: Transcript, language: str) -> Transcript:
        """``source`` translated by the assistant, batch by batch through the desk."""
        prepared = source.merge_sentences() if source.is_generated else source
        # The engine numbers the cues with text in order; its ids are positions in ``cues``.
        cues = tuple(segment for segment in prepared.segments if segment.text.strip())
        total = len(cues)
        with self._lock:
            job.cues, job.lines = cues, {}

        def answered(items: Mapping[int, str]) -> None:
            with self._lock:
                if job.final:
                    return
                for index, text in items.items():
                    if 0 <= index < total:
                        job.lines[index] = text

        def translated(done: int) -> None:
            if done >= total:
                with self._lock:
                    job.asks_assistant = False
            self._update(
                job,
                state="translating",
                progress=done / total if total else None,
                message=f"translating: {done} of {total} cues",
            )

        translator = AssistantTranslator(
            self._desk,
            job_id=job.id,
            video_id=job.video_id,
            title=job.title or job.video_id,
            cues_total=total,
            cancel=job.cancel,
            on_taken=lambda: self._taken(job, total),
            on_items=answered,
            on_answered=translated,
        )
        return self._client.translate(prepared, language, model=translator, resegment=False)

    def _taken(self, job: _Job, total: int) -> None:
        """The assistant took a batch of ``job``: it is translating."""
        with self._lock:
            if job.final or job.state == "translating":
                return
            self._set(job, "translating", progress=0.0, message=f"translating: 0 of {total} cues")

    def _write(self, job: _Job) -> None:
        """The file thread: the skip check unless made, then the file."""
        kind = _media(job.output)
        if kind is not None and not job.checked and self._skipped(job, kind):
            return
        self._update(job, state="downloading", progress=None, message="starting")
        if kind is None:
            transcript = job.translation or self._source(job)
            path = str(write_subtitles(self._directory, transcript))
            self._finish(job, path=path, files=[path])
            return
        chosen, shown = self._subtitles(job)
        self._directory.mkdir(parents=True, exist_ok=True)
        counter = Counter()
        result = self._client.download(
            job.video_id,
            self._directory,
            format=kind,
            quality="best",
            subtitles=chosen,
            subtitle_mode="embed",
            default_subtitle=shown,
            # The skip check kept a finished download; what is left in the way is a subtitle
            # file of an earlier download, or the file to replace.
            overwrite=True,
            progress=lambda update: self._progress(job, counter, update),
            cancel=job.cancel,
        )
        path = str(result.path)
        self._finish(
            job,
            path=path,
            files=[path, *(str(sidecar) for sidecar in result.sidecars)],
            title=result.video.title,
        )

    def _subtitles(self, job: _Job) -> tuple[list[str | Transcript], str | None]:
        """The subtitles of a media job and the track shown by default."""
        if job.subtitles == "none":
            return [], None
        if job.subtitles == "original":
            return [self._source(job)], None
        translation = job.translation
        assert translation is not None
        if job.output != "mp4":
            return [translation], None
        # The original track stays, fetched now for a saved translation; the translation is
        # the one shown.
        source = self._source(job)
        shown = translation.language_code
        if translation is source:
            return [source], shown
        return [source, translation], shown

    def _source(self, job: _Job) -> Transcript:
        """The spoken-language track of the job's video, written by people when there is one."""
        if job.source is None:
            self._update(job, message="fetching the subtitles")
            tracks = self._client.list_tracks(job.video_id)
            self._update(job, title=tracks.video.title)
            job.source = tracks.find().fetch()
        return job.source

    def _skipped(self, job: _Job, kind: Container) -> bool:
        """End ``job`` as skipped when its ``kind`` of file is in the download folder already."""
        job.checked = True
        if job.overwrite:
            return False
        existing = existing_download(self._directory, job.video_id, kind)
        if existing is None:
            return False
        name = existing.name.removesuffix(f".{kind}").removesuffix(f" [{job.video_id}]")
        path = str(existing)
        self._finish(
            job, path=path, files=[path], skipped=True, message="already downloaded", title=name
        )
        return True

    def _progress(self, job: _Job, counter: Counter, update: Progress) -> None:
        """Runs on a download thread: the share of the download and its phase in words."""
        with self._lock:
            if job.final:
                return
            counted = counter.count(update)
            if counted is None:
                return
            done, total = counted
            if total:
                job.progress = min(done / total, 1.0)
            job.message = progress_message(update)

    # Changes of state; every one is logged at debug level.

    def _update(
        self,
        job: _Job,
        *,
        state: State | None = None,
        title: str | None = None,
        **values: Any,
    ) -> None:
        """Change ``job`` unless it has ended."""
        with self._lock:
            if job.final:
                return
            if title and not job.title:
                job.title = title
            if state is not None:
                self._set(job, state, **values)
            else:
                for name, value in values.items():
                    setattr(job, name, value)

    def _set(self, job: _Job, state: State, **values: Any) -> None:
        """Move ``job`` to ``state``; lock held."""
        for name, value in values.items():
            setattr(job, name, value)
        if job.state != state:
            job.state = state
            log.debug("job %s is %s", job.id, state)

    def _finish(
        self,
        job: _Job,
        *,
        path: str | None,
        files: list[str],
        skipped: bool = False,
        message: str | None = None,
        title: str | None = None,
    ) -> None:
        with self._lock:
            if job.final:
                return
            if title and not job.title:
                job.title = title
            self._set(
                job,
                "done",
                progress=1.0,
                message=message or job.note or "finished",
                path=path,
                files=files,
                skipped=skipped,
            )

    def _fail(self, job: _Job, error: Exception) -> None:
        """End ``job`` after ``error``: cancelled, or failed with what to do about it."""
        if job.cancel.is_set() or isinstance(error, DownloadCancelled):
            with self._lock:
                self._cancel(job)
            return
        if isinstance(error, UTMaxError):
            failure = {"message": error.message, "suggestion": error.suggestion}
        elif isinstance(error, OSError):
            failure = {"message": str(error), "suggestion": FOLDER_SUGGESTION}
        else:
            log.exception("an extension job failed unexpectedly: %s", job.id)
            failure = dict(_UNEXPECTED)
        with self._lock:
            if not job.final:
                self._set(job, "failed", progress=None, message="failed", error=failure)

    def _cancel(self, job: _Job) -> None:
        """Cancel ``job`` unless it has ended; lock held."""
        if job.final:
            return
        job.cancel.set()
        self._set(job, "cancelled", progress=None, message="cancelled")

    def _forget_old(self) -> None:
        """Forget the oldest finished jobs beyond ``KEEP``; lock held. Unfinished jobs stay, so
        they can still be cancelled."""
        excess = len(self._jobs) - KEEP
        for job in [job for job in self._jobs.values() if job.final][: max(excess, 0)]:
            del self._jobs[job.id]


def _media(output: Output) -> Container | None:
    """The kind of media file a job of ``output`` downloads; ``None`` when it downloads none."""
    if output in {"mp4", "mp3"}:
        return output
    return None


def _written_by_people(
    tracks: TrackList, source: Transcript, language: str
) -> Track | Transcript | None:
    """A track written by people in ``language``: ``source`` itself when it is one, else
    another of ``tracks``; ``None`` when the video has none."""
    name = english_name(language)
    if name is None:
        return None
    if not source.is_generated and english_name(source.language_code) == name:
        return source
    for track in tracks.manual:
        if english_name(track.language_code) == name:
            return track
    return None


def _validate(
    request: Mapping[str, Any],
) -> tuple[str, Output, Subtitles, str | None, bool]:
    """The fields of a job request, checked."""
    video = request.get("video")
    if not isinstance(video, str):
        raise InvalidOption(
            "A job needs its video, as a YouTube URL or video ID.",
            suggestion='Send "video" as a string, such as the URL of the YouTube tab.',
        )
    video_id = parse_video_id(video)
    output = request.get("output")
    if output not in _OUTPUTS:
        raise InvalidOption(
            f"output must be mp4, mp3, subtitles or player, not {output!r}.",
            suggestion='Send "output" as "mp4", "mp3", "subtitles" or "player".',
        )
    subtitles = request.get("subtitles")
    if subtitles not in _SUBTITLES:
        raise InvalidOption(
            f"subtitles must be none, original or translated, not {subtitles!r}.",
            suggestion='Send "subtitles" as "none", "original" or "translated".',
        )
    if output == "player" and subtitles != "translated":
        raise InvalidOption(
            f'A "player" job needs a translation: subtitles "translated", not {subtitles!r}.',
            suggestion='Choose "Translate to" and a language for "Show on video".',
        )
    if output == "subtitles" and subtitles == "none":
        raise InvalidOption(
            'A "subtitles" job needs subtitles: "original" or "translated", not "none".',
            suggestion='Choose the video\'s own subtitles or a translation for "Subtitles only".',
        )
    language = request.get("language")
    if language is not None and not (
        isinstance(language, str) and _LANGUAGE_CODE.fullmatch(language)
    ):
        raise InvalidOption(
            f'language must be a language code such as "tr" or "pt-BR", not {language!r}.',
            suggestion="Pick the language from the extension's list.",
        )
    if subtitles == "translated" and language is None:
        raise InvalidOption(
            "A translation needs its language.",
            suggestion='Send "language" with "translated", such as "tr".',
        )
    overwrite = request.get("overwrite", False)
    if not isinstance(overwrite, bool):
        raise InvalidOption(
            f"overwrite must be true or false, not {overwrite!r}.",
            suggestion='Send "overwrite" as true or false, or leave it out.',
        )
    return (
        video_id,
        cast(Output, output),
        cast(Subtitles, subtitles),
        language if subtitles == "translated" else None,
        overwrite,
    )
