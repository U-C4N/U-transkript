"""The assistant as one more translator of utmax's engine, for the browser extension's jobs.

A job translates with ``client.translate(source, language, model=AssistantTranslator(...))``
on its own thread. The engine cuts the transcript into batches as for any translator; each
batch becomes a piece of :class:`Work` on the :class:`WorkDesk`, and ``generate_json`` blocks
until the assistant answers it through the ``extension_next`` and ``extension_deliver`` tools.
So the engine's batching, context lines, checking and joining are reused, and the assistant
never handles timing lines or whole subtitle files.

Work is handed out in the order it arrived. Work that was handed out and is not answered is
handed out again by the next :meth:`WorkDesk.take`; there is no timer. Cancelling a job ends its
waiting ``generate_json`` with a :class:`~utmax.errors.TranslationError`, and its work is never
handed out again. A batch the assistant refuses ends the job's translation with a
:class:`~utmax.errors.TranslationRefused`, and no later batch of the job reaches the desk.
"""

from __future__ import annotations

import contextlib
import itertools
import json
import logging
import threading
import time
import uuid
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Unpack

from utmax.core.translate.batching import parse_response
from utmax.errors import TranslationError, TranslationRefused
from utmax.providers import EngineOptions, InvalidResponse, Translator

__all__ = [
    "ASSISTANT",
    "BATCH_CHARS",
    "BATCH_ITEMS",
    "HANDED_OUT_WINDOW",
    "LISTENING_GRACE",
    "AssistantTranslator",
    "Work",
    "WorkDesk",
    "WorkGone",
]

log = logging.getLogger("utmax.mcp")

ASSISTANT = "assistant"
BATCH_ITEMS, BATCH_CHARS = 100, 8000
LISTENING_GRACE, HANDED_OUT_WINDOW = 120.0, 600.0

# How often a waiting generate_json looks at its job's cancel event.
_CANCEL_POLL = 0.05
_REFUSED_SUGGESTION = "Try again, or set UTMAX_TRANSLATOR so the server translates."


class WorkGone(LookupError):
    """The work is unknown, already answered, or its job has ended."""


@dataclass(frozen=True, slots=True)
class Work:
    """One batch of the engine for the assistant to translate.

    ``rules`` is the engine's system prompt and ``request`` its request document
    (``source_language``, ``target_language``, ``instructions``, ``context_before``, ``items``,
    ``context_after``). The answer is one ``{"id", "text"}`` per item of ``request["items"]``.
    """

    work_id: str
    job_id: str
    video_id: str
    title: str
    cues_done: int
    cues_total: int
    rules: str
    request: dict[str, Any]


@dataclass(eq=False, slots=True)
class _Entry:
    work: Work
    ids: tuple[int, ...]
    cancel: threading.Event
    order: int
    on_taken: Callable[[], None] | None
    handed_at: float | None = None
    answer: str | None = None
    refusal: str | None = None
    ended: bool = False


class WorkDesk:
    """Pieces of translation work, from the jobs' threads to the assistant's tool calls.

    Args:
        clock: the clock behind :meth:`listening`, in seconds.
    """

    def __init__(self, *, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._changed = threading.Condition(self._lock)
        self._queued: deque[_Entry] = deque()
        self._out: dict[str, _Entry] = {}
        self._order = itertools.count()
        self._waiting = 0
        self._last_call: float | None = None
        self._closed = False

    def take(self, timeout: float) -> Work | None:
        """The next piece of work, waiting up to ``timeout`` seconds for one; else ``None``.

        Work that was handed out earlier and is still unanswered comes first, so abandoned work
        comes back; then the waiting work, in the order it arrived. While the desk is closed it
        returns ``None`` at once.
        """
        deadline = time.monotonic() + max(timeout, 0.0)
        first_time = False
        with self._changed:
            self._waiting += 1
            try:
                while True:
                    if self._closed:
                        return None
                    entry, first_time = self._next()
                    if entry is not None:
                        entry.handed_at = self._clock()
                        break
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        return None
                    self._changed.wait(remaining)
            finally:
                self._waiting -= 1
                self._last_call = self._clock()
        if first_time and entry.on_taken is not None:
            _report(entry.on_taken)
        return entry.work

    def answer(self, work_id: str, items: Sequence[Mapping[str, Any]]) -> None:
        """Answer the work ``work_id`` with one ``{"id", "text"}`` per requested item.

        Raises:
            InvalidResponse: the items are not the requested ids in order with a text each; the
                work stays handed out, to be answered again.
            WorkGone: the work is unknown, already answered, or its job has ended.
        """
        with self._changed:
            try:
                entry = self._handed_out(work_id)
                try:
                    raw = json.dumps({"items": [dict(item) for item in items]}, ensure_ascii=False)
                except (TypeError, ValueError):
                    raise InvalidResponse("the items are not JSON objects") from None
                parse_response(raw, entry.ids)
                entry.answer = raw
                self._end(entry)
            finally:
                self._last_call = self._clock()

    def fail(self, work_id: str, reason: str) -> None:
        """End the job of the work ``work_id``: the assistant cannot translate it, for ``reason``.

        Raises:
            WorkGone: the work is unknown, already answered, or its job has ended.
        """
        with self._changed:
            try:
                entry = self._handed_out(work_id)
                entry.refusal = reason
                self._end(entry)
            finally:
                self._last_call = self._clock()

    def close(self) -> None:
        """End every waiting :meth:`take` at once with ``None``, and every later one until
        :meth:`open`; so a take that a cancelled tool call left behind does not keep the
        process alive. Work on the desk stays."""
        with self._changed:
            self._closed = True
            self._changed.notify_all()

    def open(self) -> None:
        """Hand out work again after :meth:`close`."""
        with self._lock:
            self._closed = False

    def pending(self) -> int:
        """How many pieces of work wait and were never handed out."""
        with self._lock:
            return sum(not entry.cancel.is_set() for entry in self._queued)

    def listening(self) -> bool:
        """Whether an assistant serves the desk.

        True while a :meth:`take` waits, for ``HANDED_OUT_WINDOW`` seconds after work was handed
        out and is still unanswered, and for ``LISTENING_GRACE`` seconds after the last
        :meth:`take`, :meth:`answer` or :meth:`fail` returned.
        """
        with self._lock:
            if self._waiting:
                return True
            now = self._clock()
            for entry in self._out.values():
                handed_at = entry.handed_at
                if (
                    not entry.cancel.is_set()
                    and handed_at is not None
                    and now - handed_at < HANDED_OUT_WINDOW
                ):
                    return True
            return self._last_call is not None and now - self._last_call < LISTENING_GRACE

    def _submit(
        self,
        work: Work,
        ids: tuple[int, ...],
        cancel: threading.Event,
        on_taken: Callable[[], None] | None,
    ) -> str:
        """Queue ``work`` and wait for its answer; the raw answer, else an error."""
        with self._changed:
            entry = _Entry(work, ids, cancel, next(self._order), on_taken)
            self._queued.append(entry)
            self._changed.notify_all()
            while entry.answer is None and entry.refusal is None:
                if cancel.is_set():
                    self._end(entry)
                    raise TranslationError(
                        f"The translation of {work.video_id} was cancelled.",
                        provider=ASSISTANT,
                        video_id=work.video_id,
                        suggestion="Start the job again from the extension.",
                    )
                self._changed.wait(_CANCEL_POLL)
        if entry.refusal is not None:
            raise TranslationRefused(
                f"The assistant could not translate {work.video_id}: {entry.refusal}",
                provider=ASSISTANT,
                video_id=work.video_id,
                suggestion=_REFUSED_SUGGESTION,
            )
        assert entry.answer is not None
        return entry.answer

    def _next(self) -> tuple[_Entry | None, bool]:
        """The entry to hand out and whether it was never handed out before; lock held."""
        self._drop_cancelled()
        if self._out:
            return min(self._out.values(), key=lambda entry: entry.order), False
        if self._queued:
            entry = self._queued.popleft()
            self._out[entry.work.work_id] = entry
            return entry, True
        return None, False

    def _handed_out(self, work_id: str) -> _Entry:
        """The handed-out, unanswered entry ``work_id`` of a running job; lock held."""
        entry = self._out.get(work_id)
        if entry is None or entry.ended:
            raise WorkGone(work_id)
        if entry.cancel.is_set():
            self._end(entry)
            raise WorkGone(work_id)
        return entry

    def _drop_cancelled(self) -> None:
        """Forget the work of cancelled jobs; lock held."""
        for entry in [entry for entry in self._queued if entry.cancel.is_set()]:
            self._end(entry)
        for entry in [entry for entry in self._out.values() if entry.cancel.is_set()]:
            self._end(entry)

    def _end(self, entry: _Entry) -> None:
        """Take ``entry`` off the desk and wake whoever waits for it; lock held."""
        entry.ended = True
        self._out.pop(entry.work.work_id, None)
        with contextlib.suppress(ValueError):
            self._queued.remove(entry)
        self._changed.notify_all()


class AssistantTranslator(Translator):
    """Translates the batches of one job by handing them to the assistant through ``desk``.

    Args:
        desk: where the work waits for the assistant.
        job_id, video_id, title: what the work names, so the assistant knows what it translates.
        cues_total: the cues of the whole translation, for the work's progress.
        cancel: set when the job is cancelled; a waiting batch then fails at once.
        on_taken: called when a batch is handed out for the first time.
        on_items: called with the ids and texts of every answered batch, before
            ``on_answered``; the ids are the engine's, the positions of the cues with text.
        on_answered: called with the cues answered so far after every answered batch.
        engine: the engine options; batches of ``BATCH_ITEMS`` cues and ``BATCH_CHARS``
            characters, one at a time, unless given.
    """

    def __init__(
        self,
        desk: WorkDesk,
        *,
        job_id: str,
        video_id: str,
        title: str,
        cues_total: int,
        cancel: threading.Event,
        on_taken: Callable[[], None] | None = None,
        on_items: Callable[[Mapping[int, str]], None] | None = None,
        on_answered: Callable[[int], None] | None = None,
        **engine: Unpack[EngineOptions],
    ) -> None:
        engine.setdefault("batch_items", BATCH_ITEMS)
        engine.setdefault("batch_chars", BATCH_CHARS)
        engine.setdefault("concurrency", 1)
        super().__init__(**engine)
        self.desk = desk
        self.job_id = job_id
        self.video_id = video_id
        self.title = title
        self.cues_total = cues_total
        self.cancel = cancel
        self.on_taken = on_taken
        self.on_items = on_items
        self.on_answered = on_answered
        self._done = 0
        # The message of the batch the assistant refused; every later batch is refused with it.
        self._refused: str | None = None
        self._lock = threading.Lock()

    @property
    def name(self) -> str:
        return ASSISTANT

    def generate_json(self, system: str, prompt: str, schema: Mapping[str, Any]) -> str:
        """Hand the batch ``prompt`` to the assistant and wait for its answer.

        Once the assistant refused a batch, every later batch is refused at once and never
        reaches the desk: the engine may already have started the next batch when the refusal
        arrives, and that batch would wait on the desk for an answer that never comes.

        Raises:
            TranslationError: the job was cancelled while the batch waited.
            TranslationRefused: the assistant said it cannot translate this batch or an earlier
                one of the job.
        """
        request = json.loads(prompt)
        ids = tuple(int(item["id"]) for item in request["items"])
        with self._lock:
            done, refused = self._done, self._refused
        if refused is not None:
            raise TranslationRefused(
                refused,
                provider=ASSISTANT,
                video_id=self.video_id,
                suggestion=_REFUSED_SUGGESTION,
            )
        work = Work(
            work_id=uuid.uuid4().hex,
            job_id=self.job_id,
            video_id=self.video_id,
            title=self.title,
            cues_done=done,
            cues_total=self.cues_total,
            rules=system,
            request=request,
        )
        try:
            raw = self.desk._submit(work, ids, self.cancel, self.on_taken)
        except TranslationRefused as error:
            with self._lock:
                self._refused = error.message
            raise
        with self._lock:
            self._done += len(ids)
            done = self._done
        lines = self.on_items
        if lines is not None:
            # The desk checked the answer already; this is the engine's own reading of it.
            _report(lambda: lines(parse_response(raw, ids)))
        callback = self.on_answered
        if callback is not None:
            _report(lambda: callback(done))
        return raw


def _report(callback: Callable[[], object]) -> None:
    """Run a progress callback; a failing one is logged and never stops the translation."""
    try:
        callback()
    except Exception:
        log.exception("a translation progress callback failed")
