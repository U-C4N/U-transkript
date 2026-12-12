"""The assistant as a translator: batches of the engine handed out through the work desk."""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable
from typing import Any

import pytest

from tests.helpers.builders import make_transcript
from utmax import Client
from utmax.core.translate.batching import Batch, Item, build_request
from utmax.core.translate.protocol import response_schema, system_prompt
from utmax.errors import TranslationError, TranslationRefused
from utmax.mcp.assistant import (
    ASSISTANT,
    BATCH_CHARS,
    BATCH_ITEMS,
    AssistantTranslator,
    Work,
    WorkDesk,
    WorkGone,
)
from utmax.models import Language, Segment, Transcript
from utmax.providers import InvalidResponse


class Call:
    """Runs a function on a thread and keeps its result or its exception."""

    def __init__(self, function: Callable[[], Any]) -> None:
        self.result: Any = None
        self.error: BaseException | None = None
        self.thread = threading.Thread(target=self._run, args=(function,), daemon=True)
        self.thread.start()

    def _run(self, function: Callable[[], Any]) -> None:
        try:
            self.result = function()
        except BaseException as error:
            self.error = error

    def join(self, timeout: float = 5.0) -> None:
        self.thread.join(timeout)
        assert not self.thread.is_alive(), "the call did not end"


def wait_until(condition: Callable[[], bool], timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "the condition never held"
        time.sleep(0.005)


def translator(
    desk: WorkDesk,
    *,
    job_id: str = "job-1",
    cues_total: int = 2,
    cancel: threading.Event | None = None,
    **engine: Any,
) -> AssistantTranslator:
    return AssistantTranslator(
        desk,
        job_id=job_id,
        video_id="dQw4w9WgXcQ",
        title="Never Gonna Give You Up",
        cues_total=cues_total,
        cancel=cancel or threading.Event(),
        **engine,
    )


def prompt(*texts: str, start: int = 0) -> str:
    batch = Batch(items=tuple(Item(start + index, text) for index, text in enumerate(texts)))
    return build_request(batch, source=Language("en", "English"), target=Language("tr", "Turkish"))


def ask(assistant: AssistantTranslator, *texts: str, start: int = 0) -> Call:
    request = prompt(*texts, start=start)
    return Call(lambda: assistant.generate_json(system_prompt(), request, response_schema()))


def test_a_batch_goes_to_the_assistant_and_comes_back() -> None:
    desk = WorkDesk()
    call = ask(translator(desk), "Hello", "World")

    work = desk.take(1.0)

    assert isinstance(work, Work)
    assert work.request["items"] == [{"id": 0, "text": "Hello"}, {"id": 1, "text": "World"}]
    assert work.rules == system_prompt()
    assert (work.job_id, work.video_id, work.title) == (
        "job-1",
        "dQw4w9WgXcQ",
        "Never Gonna Give You Up",
    )
    assert work.cues_done == 0
    assert work.cues_total == 2
    desk.answer(work.work_id, [{"id": 0, "text": "Merhaba"}, {"id": 1, "text": "Dünya"}])
    call.join()
    assert call.error is None
    assert json.loads(call.result) == {
        "items": [{"id": 0, "text": "Merhaba"}, {"id": 1, "text": "Dünya"}]
    }


def test_take_returns_none_when_nothing_arrives() -> None:
    assert WorkDesk().take(0.05) is None


def test_a_wrong_answer_is_refused_and_the_work_stays_out() -> None:
    desk = WorkDesk()
    call = ask(translator(desk), "Hello", "World")
    work = desk.take(1.0)
    assert work is not None

    with pytest.raises(InvalidResponse):
        desk.answer(work.work_id, [{"id": 0, "text": "Merhaba"}])

    again = desk.take(0.05)
    assert again is not None
    assert again.work_id == work.work_id
    desk.answer(work.work_id, [{"id": 0, "text": "Merhaba"}, {"id": 1, "text": "Dünya"}])
    call.join()
    assert call.error is None


def test_unanswered_work_is_handed_out_again() -> None:
    desk = WorkDesk()
    cancel = threading.Event()
    call = ask(translator(desk, cancel=cancel), "Hello")

    first = desk.take(1.0)
    second = desk.take(1.0)

    assert first is not None
    assert second is not None
    assert first.work_id == second.work_id
    cancel.set()
    call.join()


def test_answering_twice_is_work_gone() -> None:
    desk = WorkDesk()
    assistant = translator(desk)
    request = (prompt("Hello"), prompt("World", start=1))
    call = Call(
        lambda: [
            assistant.generate_json(system_prompt(), part, response_schema()) for part in request
        ]
    )
    work = desk.take(1.0)
    assert work is not None
    desk.answer(work.work_id, [{"id": 0, "text": "Merhaba"}])

    with pytest.raises(WorkGone):
        desk.answer(work.work_id, [{"id": 0, "text": "Merhaba"}])

    following = desk.take(1.0)
    assert following is not None
    assert following.work_id != work.work_id
    assert following.cues_done == 1
    desk.answer(following.work_id, [{"id": 1, "text": "Dünya"}])
    call.join()
    assert call.error is None
    assert [json.loads(raw)["items"][0]["text"] for raw in call.result] == ["Merhaba", "Dünya"]


def test_a_cancelled_job_ends_the_wait_and_is_never_handed_out() -> None:
    desk = WorkDesk()
    cancel = threading.Event()
    call = ask(translator(desk, cancel=cancel), "Hello")
    wait_until(lambda: desk.pending() == 1)

    cancel.set()
    started = time.monotonic()
    call.join(timeout=1.0)

    assert time.monotonic() - started < 1.0
    assert isinstance(call.error, TranslationError)
    assert call.error.provider == ASSISTANT
    assert desk.take(0.05) is None

    out = threading.Event()
    handed = ask(translator(desk, job_id="job-2", cancel=out), "Hello")
    work = desk.take(1.0)
    assert work is not None
    out.set()
    handed.join(timeout=1.0)
    assert isinstance(handed.error, TranslationError)
    with pytest.raises(WorkGone):
        desk.answer(work.work_id, [{"id": 0, "text": "Merhaba"}])
    assert desk.take(0.05) is None


def test_fail_ends_the_job_with_the_assistants_reason() -> None:
    desk = WorkDesk()
    call = ask(translator(desk), "Hello")
    work = desk.take(1.0)
    assert work is not None

    desk.fail(work.work_id, "the text is not a language I can read")
    call.join()

    assert isinstance(call.error, TranslationRefused)
    assert "the text is not a language I can read" in call.error.message
    assert call.error.provider == ASSISTANT
    with pytest.raises(WorkGone):
        desk.fail(work.work_id, "again")
    with pytest.raises(WorkGone):
        desk.fail("unknown", "never handed out")


def test_work_is_handed_out_in_arrival_order_and_pending_counts_the_rest() -> None:
    desk = WorkDesk()
    first_cancel, second_cancel = threading.Event(), threading.Event()
    first = ask(translator(desk, job_id="job-1", cancel=first_cancel), "Hello")
    wait_until(lambda: desk.pending() == 1)
    second = ask(translator(desk, job_id="job-2", cancel=second_cancel), "World")
    wait_until(lambda: desk.pending() == 2)

    work = desk.take(1.0)

    assert work is not None
    assert work.job_id == "job-1"
    assert desk.pending() == 1
    first_cancel.set()
    second_cancel.set()
    first.join()
    second.join()
    assert desk.pending() == 0


def test_listening_follows_the_calls() -> None:
    now = [0.0]
    desk = WorkDesk(clock=lambda: now[0])
    assert desk.listening() is False

    assert desk.take(0.0) is None
    assert desk.listening() is True
    now[0] = 119.0
    assert desk.listening() is True
    now[0] = 121.0
    assert desk.listening() is False

    cancel = threading.Event()
    call = ask(translator(desk, cancel=cancel), "Hello")
    wait_until(lambda: desk.pending() == 1)
    now[0] = 1000.0
    assert desk.take(1.0) is not None
    now[0] = 1599.0
    assert desk.listening() is True
    now[0] = 1601.0
    assert desk.listening() is False
    cancel.set()
    call.join()


def test_listening_while_a_take_waits() -> None:
    desk = WorkDesk(clock=lambda: 0.0)
    call = Call(lambda: desk.take(0.3))
    wait_until(desk.listening)
    call.join()
    assert call.result is None


def test_closing_the_desk_ends_the_waiting_takes_until_it_opens_again() -> None:
    desk = WorkDesk()
    call = Call(lambda: desk.take(30.0))
    wait_until(desk.listening)
    started = time.monotonic()

    desk.close()

    call.join(1.0)
    assert call.result is None
    assert time.monotonic() - started < 1.0
    assert desk.take(30.0) is None  # at once while closed
    desk.open()
    waiting = ask(translator(desk), "Hello")
    work = desk.take(1.0)
    assert work is not None
    desk.answer(work.work_id, [{"id": 0, "text": "Merhaba"}])
    waiting.join()


def test_the_callbacks_report_taking_and_answering() -> None:
    desk = WorkDesk()
    taken: list[str] = []
    answered: list[int] = []
    assistant = AssistantTranslator(
        desk,
        job_id="job-1",
        video_id="dQw4w9WgXcQ",
        title="Never Gonna Give You Up",
        cues_total=2,
        cancel=threading.Event(),
        on_taken=lambda: taken.append("taken"),
        on_answered=answered.append,
    )
    call = ask(assistant, "Hello", "World")
    work = desk.take(1.0)
    assert work is not None
    assert desk.take(1.0) is not None
    desk.answer(work.work_id, [{"id": 0, "text": "Merhaba"}, {"id": 1, "text": "Dünya"}])
    call.join()

    assert taken == ["taken"]
    assert answered == [2]


def test_on_items_gets_the_lines_of_each_answered_batch_before_on_answered() -> None:
    desk = WorkDesk()
    reported: list[tuple[str, Any]] = []
    assistant = AssistantTranslator(
        desk,
        job_id="job-1",
        video_id="dQw4w9WgXcQ",
        title="Never Gonna Give You Up",
        cues_total=5,
        cancel=threading.Event(),
        on_items=lambda items: reported.append(("items", dict(items))),
        on_answered=lambda done: reported.append(("answered", done)),
    )
    call = ask(assistant, "Hello", "World", start=3)
    work = desk.take(1.0)
    assert work is not None
    desk.answer(work.work_id, [{"id": 3, "text": " Merhaba "}, {"id": 4, "text": "Dünya"}])
    call.join()

    assert call.error is None
    assert reported == [("items", {3: "Merhaba", 4: "Dünya"}), ("answered", 2)]


def test_a_failing_on_items_does_not_stop_the_translation() -> None:
    desk = WorkDesk()

    def broken(items: Any) -> None:
        raise RuntimeError("broken")

    assistant = translator(desk, on_items=broken)
    call = ask(assistant, "Hello")
    work = desk.take(1.0)
    assert work is not None
    desk.answer(work.work_id, [{"id": 0, "text": "Merhaba"}])
    call.join()

    assert call.error is None


def test_the_engine_translates_a_whole_transcript_through_the_desk() -> None:
    desk = WorkDesk()
    words = ("one", "two", "three", "four", "five")
    source = make_transcript(
        *(Segment(start=float(index), duration=1.0, text=word) for index, word in enumerate(words))
    )
    assistant = translator(desk, cues_total=len(words), batch_items=2)
    with Client() as client:
        call = Call(lambda: client.translate(source, "tr", model=assistant, resegment=False))
        done: list[int] = []
        while len(done) < 3:
            work = desk.take(1.0)
            assert work is not None
            done.append(work.cues_done)
            items = [
                {"id": item["id"], "text": item["text"].upper()} for item in work.request["items"]
            ]
            desk.answer(work.work_id, items)
        call.join()

    assert call.error is None
    result: Transcript = call.result
    assert result.translator == "assistant"
    assert [(cue.start, cue.duration) for cue in result.segments] == [
        (cue.start, cue.duration) for cue in source.segments
    ]
    assert [cue.text for cue in result.segments] == [word.upper() for word in words]
    assert done == [0, 2, 4]
    assert desk.take(0.05) is None


def test_a_refused_batch_ends_the_translation_and_no_later_batch_is_handed_out() -> None:
    desk = WorkDesk()
    words = ("one", "two", "three", "four", "five")
    source = make_transcript(
        *(Segment(start=float(index), duration=1.0, text=word) for index, word in enumerate(words))
    )
    assistant = translator(desk, cues_total=len(words), batch_items=2)
    with Client() as client:
        call = Call(lambda: client.translate(source, "tr", model=assistant, resegment=False))
        work = desk.take(1.0)
        assert work is not None
        assert [item["id"] for item in work.request["items"]] == [0, 1]

        desk.fail(work.work_id, "the text is not a language I can read")
        call.join()

    assert isinstance(call.error, TranslationRefused)
    assert "the text is not a language I can read" in call.error.message
    assert desk.pending() == 0
    assert desk.take(0.05) is None
    # A later batch of the same translator is refused at once, without reaching the desk.
    later = ask(assistant, "six", start=5)
    later.join()
    assert isinstance(later.error, TranslationRefused)
    assert "the text is not a language I can read" in later.error.message
    assert desk.take(0.05) is None


def test_the_translator_is_named_assistant_and_asks_one_batch_at_a_time() -> None:
    assistant = translator(WorkDesk())

    assert assistant.name == "assistant" == ASSISTANT
    assert assistant.provider == "assistant"
    assert assistant.concurrency == 1
    assert assistant.batch_items == BATCH_ITEMS == 100
    assert assistant.batch_chars == BATCH_CHARS == 8000
