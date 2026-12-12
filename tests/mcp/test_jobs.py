"""The extension's jobs: what each one writes, its states on the way, and how it ends."""

from __future__ import annotations

import logging
import os
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from tests.helpers.downloads import FakeFFmpegRuns, FakeYouTube, read_movie, streaming_data_for
from tests.helpers.fake_translator import FakeTranslator
from tests.helpers.fake_transport import json_response
from tests.helpers.youtube import VIDEO_ID, json3_payload, player_payload
from utmax import Client, __version__
from utmax.core.media.progressive import Track
from utmax.errors import DownloadCancelled, InvalidOption, InvalidVideoId, TranscriptsDisabled
from utmax.mcp.assistant import Work, WorkDesk, WorkGone
from utmax.mcp.files import FOLDER_SUGGESTION
from utmax.mcp.jobs import KEEP, PROTOCOL, JobBoard
from utmax.models import Transcript
from utmax.transport import HttpRequest, HttpResponse

TITLE = "Rick Astley - Never Gonna Give You Up (Official Video)"
NAME = f"{TITLE} [{VIDEO_ID}]"
MODEL = "gemini=gemini-3.8-flash"
ALREADY_IN_ENGLISH = "the subtitles are already in English; nothing was translated"
FINAL = ("done", "failed", "cancelled")
JOB_KEYS = {
    "id",
    "video_id",
    "title",
    "output",
    "subtitles",
    "language",
    "state",
    "progress",
    "message",
    "path",
    "files",
    "skipped",
    "error",
    "created_at",
}


class LongCaptions(FakeYouTube):
    """A fake YouTube whose English track has ``cues`` cues, enough for two batches; they all
    fall within the four seconds of the fake video, so an mp4 keeps every one."""

    def __init__(self, cues: int = 150, **options: Any) -> None:
        super().__init__(**options)
        self.payload = json3_payload(*((i * 25, 20, f"Line {i}") for i in range(cues)))

    def send(self, request: HttpRequest) -> HttpResponse:
        if "lang=en&fmt=json3" in request.url:
            return json_response(self.payload)
        return super().send(request)


class GeneratedCaptions(FakeYouTube):
    """A fake YouTube whose only track is English and auto-generated: ``sentences`` sentences,
    each said in two cues with a line without text between them, so merging the sentences
    leaves one cue for each, enough for two batches."""

    def __init__(self, sentences: int = 150, **options: Any) -> None:
        super().__init__(**options)
        tracks = (("en", "English (auto-generated)", True),)
        self.player = player_payload(streaming_data=streaming_data_for(self.media), tracks=tracks)
        events: list[dict[str, Any]] = []
        for i in range(sentences):
            start = i * 2000
            said = [{"utf8": "Sentence"}, {"utf8": f" {i}", "tOffsetMs": 300}]
            ended = [{"utf8": "ends"}, {"utf8": " here.", "tOffsetMs": 300}]
            events.append({"tStartMs": start, "dDurationMs": 800, "segs": said})
            events.append({"tStartMs": start + 800, "aAppend": 1, "segs": [{"utf8": "\n"}]})
            events.append({"tStartMs": start + 900, "dDurationMs": 800, "segs": ended})
        self.payload = {"wireMagic": "pb3", "events": events}

    def send(self, request: HttpRequest) -> HttpResponse:
        if "/youtubei/v1/player" in request.url:
            return json_response(self.player)
        if "kind=asr" in request.url:
            return json_response(self.payload)
        return super().send(request)


class Downloads(Client):
    """A client whose downloads can be held until they are cancelled, or fail once."""

    def __init__(self, youtube: FakeYouTube, *, hold: bool = False, fail: bool = False) -> None:
        super().__init__(transport=youtube)
        self.hold = hold
        self.fail = fail
        self.started = threading.Event()

    def download(self, video: str, path: Any, **options: Any) -> Any:
        self.started.set()
        if self.fail:
            self.fail = False
            raise RuntimeError("something nobody expected")
        if self.hold:
            if not options["cancel"].wait(10):
                raise AssertionError("the download was never cancelled")
            raise DownloadCancelled("Stopped.")
        return super().download(video, path, **options)


@pytest.fixture
def boards() -> Iterator[list[JobBoard]]:
    made: list[JobBoard] = []
    yield made
    for board in made:
        board.close()


@pytest.fixture(autouse=True)
def job_log(caplog: pytest.LogCaptureFixture) -> pytest.LogCaptureFixture:
    caplog.set_level(logging.DEBUG, logger="utmax.mcp.jobs")
    return caplog


def board_for(
    boards: list[JobBoard],
    client: Client,
    directory: Path,
    desk: WorkDesk | None = None,
    *,
    start: bool = True,
    **options: Any,
) -> JobBoard:
    board = JobBoard(client, directory, desk or WorkDesk(), **options)
    boards.append(board)
    if start:
        board.start()
    return board


def job_of(board: JobBoard, job_id: str) -> dict[str, Any]:
    (job,) = [job for job in board.status()["jobs"] if job["id"] == job_id]
    return job


def wait_for(board: JobBoard, job_id: str, *states: str, timeout: float = 10.0) -> dict[str, Any]:
    """The job once it is in one of ``states`` (by default a final one)."""
    wanted = states or FINAL
    deadline = time.monotonic() + timeout
    while True:
        job = job_of(board, job_id)
        if job["state"] in wanted:
            return job
        if time.monotonic() > deadline:
            raise AssertionError(f"the job is still {job['state']}: {job}")
        time.sleep(0.005)


def states_of(caplog: pytest.LogCaptureFixture, job_id: str) -> list[str]:
    """Every state the job went through, from the board's debug log."""
    return [
        str(record.args[1])
        for record in caplog.records
        if record.name == "utmax.mcp.jobs"
        and isinstance(record.args, tuple)
        and len(record.args) == 2
        and record.args[0] == job_id
    ]


def take(desk: WorkDesk, timeout: float = 10.0) -> Work:
    work = desk.take(timeout)
    assert work is not None
    return work


def upper(work: Work) -> list[dict[str, Any]]:
    return [{"id": item["id"], "text": item["text"].upper()} for item in work.request["items"]]


def subtitle_tracks(path: Path) -> list[Track]:
    return list(read_movie(path).tracks[2:])


def texts(path: Path, track: Track) -> list[str]:
    """The cue texts of an embedded tx3g track."""
    data = path.read_bytes()
    found = []
    for sample in track.samples:
        raw = data[sample.offset : sample.offset + sample.size]
        length = int.from_bytes(raw[:2], "big")
        if length:
            found.append(raw[2 : 2 + length].decode("utf-8"))
    return found


def server_translate(client: Client, translator: FakeTranslator) -> Any:
    def translate(source: Transcript, language: str) -> Transcript:
        return client.translate(source, language, model=translator)

    return translate


def test_an_mp4_job_downloads_the_best_mp4_without_subtitles(
    tmp_path: Path, boards: list[JobBoard], job_log: pytest.LogCaptureFixture
) -> None:
    board = board_for(boards, Client(transport=FakeYouTube()), tmp_path)

    job = board.add({"video": f"https://youtu.be/{VIDEO_ID}", "output": "mp4", "subtitles": "none"})
    assert set(job) == JOB_KEYS
    assert (job["state"], job["video_id"], job["language"]) == ("queued", VIDEO_ID, None)
    done = wait_for(board, job["id"])

    path = tmp_path / f"{NAME}.mp4"
    assert done["state"] == "done", done
    assert done["path"] == str(path)
    assert done["files"] == [str(path)]
    assert done["skipped"] is False
    assert done["progress"] == 1.0
    assert done["title"] == TITLE
    assert done["error"] is None
    assert subtitle_tracks(path) == []
    assert "downloading" in states_of(job_log, job["id"])


def test_the_videos_own_subtitles_are_embedded_in_the_mp4(
    tmp_path: Path, boards: list[JobBoard]
) -> None:
    board = board_for(boards, Client(transport=FakeYouTube()), tmp_path)

    job = board.add({"video": VIDEO_ID, "output": "mp4", "subtitles": "original"})
    done = wait_for(board, job["id"])

    assert done["state"] == "done", done
    tracks = subtitle_tracks(Path(done["path"]))
    assert [track.extended_language for track in tracks] == ["en"]


def test_an_mp3_job_writes_the_subtitles_next_to_it(tmp_path: Path, boards: list[JobBoard]) -> None:
    youtube = FakeYouTube()
    client = Client(transport=youtube)
    client._downloads = FakeFFmpegRuns().service(youtube)
    board = board_for(boards, client, tmp_path)

    job = board.add({"video": VIDEO_ID, "output": "mp3", "subtitles": "original"})
    done = wait_for(board, job["id"])

    assert done["state"] == "done", done
    assert done["files"] == [str(tmp_path / f"{NAME}.mp3"), str(tmp_path / f"{NAME}.en.srt")]
    assert all(Path(file).is_file() for file in done["files"])
    assert done["path"] == done["files"][0]


def test_a_subtitles_job_writes_an_srt_and_never_skips(
    tmp_path: Path, boards: list[JobBoard]
) -> None:
    youtube = FakeYouTube()
    board = board_for(boards, Client(transport=youtube), tmp_path)

    first = wait_for(
        board, board.add({"video": VIDEO_ID, "output": "subtitles", "subtitles": "original"})["id"]
    )
    second = wait_for(
        board, board.add({"video": VIDEO_ID, "output": "subtitles", "subtitles": "original"})["id"]
    )

    srt = tmp_path / f"{NAME}.en.srt"
    assert first["state"] == "done", first
    assert (first["path"], first["files"]) == (str(srt), [str(srt)])
    assert "We're no strangers to love" in srt.read_text(encoding="utf-8")
    assert second["id"] != first["id"]
    assert (second["state"], second["skipped"]) == ("done", False)
    assert youtube.media.requests == []


def test_a_file_that_is_there_ends_the_job_as_skipped_before_translating(
    tmp_path: Path, boards: list[JobBoard]
) -> None:
    existing = tmp_path / f"{NAME}.mp4"
    existing.write_bytes(b"a finished download")
    youtube = FakeYouTube()
    desk = WorkDesk()
    board = board_for(boards, Client(transport=youtube), tmp_path, desk)

    job = board.add(
        {"video": VIDEO_ID, "output": "mp4", "subtitles": "translated", "language": "tr"}
    )
    done = wait_for(board, job["id"])

    assert (done["state"], done["skipped"], done["message"]) == ("done", True, "already downloaded")
    assert (done["path"], done["files"]) == (str(existing), [str(existing)])
    assert desk.pending() == 0
    assert desk.take(0.05) is None
    assert youtube.media.requests == []
    assert existing.read_bytes() == b"a finished download"


def test_overwrite_downloads_again(tmp_path: Path, boards: list[JobBoard]) -> None:
    existing = tmp_path / f"{NAME}.mp4"
    existing.write_bytes(b"a finished download")
    board = board_for(boards, Client(transport=FakeYouTube()), tmp_path)

    job = board.add({"video": VIDEO_ID, "output": "mp4", "subtitles": "none", "overwrite": True})
    done = wait_for(board, job["id"])

    assert (done["state"], done["skipped"], done["path"]) == ("done", False, str(existing))
    assert existing.read_bytes() != b"a finished download"


def test_a_translation_by_the_server_translator(
    tmp_path: Path, boards: list[JobBoard], job_log: pytest.LogCaptureFixture
) -> None:
    client = Client(transport=FakeYouTube())
    translator = FakeTranslator(name=MODEL)
    desk = WorkDesk()
    board = board_for(
        boards,
        client,
        tmp_path,
        desk,
        translator_name=MODEL,
        server_translate=server_translate(client, translator),
    )

    job = board.add(
        {"video": VIDEO_ID, "output": "mp4", "subtitles": "translated", "language": "tr"}
    )
    done = wait_for(board, job["id"])

    assert done["state"] == "done", done
    tracks = subtitle_tracks(Path(done["path"]))
    assert [(track.extended_language, track.flags & 1) for track in tracks] == [
        ("en", 0),
        ("tr", 1),
    ]
    assert translator.requests
    assert desk.take(0.05) is None
    assert "translating" in states_of(job_log, job["id"])
    assert "waiting_for_assistant" not in states_of(job_log, job["id"])


def test_a_translation_by_the_assistant(
    tmp_path: Path, boards: list[JobBoard], job_log: pytest.LogCaptureFixture
) -> None:
    desk = WorkDesk()
    board = board_for(boards, Client(transport=LongCaptions(150)), tmp_path, desk)

    job = board.add(
        {"video": VIDEO_ID, "output": "mp4", "subtitles": "translated", "language": "tr"}
    )
    waiting = wait_for(board, job["id"], "waiting_for_assistant")
    assert waiting["title"] == TITLE
    first = take(desk)
    assert (first.job_id, first.video_id, first.title) == (job["id"], VIDEO_ID, TITLE)
    assert (first.cues_done, first.cues_total) == (0, 150)
    assert first.request["target_language"]["code"] == "tr"
    assert job_of(board, job["id"])["state"] == "translating"
    desk.answer(first.work_id, upper(first))
    second = take(desk)
    halfway = job_of(board, job["id"])
    assert halfway["state"] == "translating"
    assert 0 < halfway["progress"] < 1
    assert halfway["message"] == f"translating: {second.cues_done} of 150 cues"
    desk.answer(second.work_id, upper(second))
    done = wait_for(board, job["id"])

    assert done["state"] == "done", done
    path = Path(done["path"])
    english, turkish = subtitle_tracks(path)
    assert [english.extended_language, turkish.extended_language] == ["en", "tr"]
    assert turkish.flags & 1
    assert texts(path, turkish) == [f"LINE {i}" for i in range(150)]
    assert states_of(job_log, job["id"]) == [
        "queued",
        "waiting_for_assistant",
        "translating",
        "queued",
        "downloading",
        "done",
    ]


def test_a_track_written_by_people_in_the_target_language_is_used(
    tmp_path: Path, boards: list[JobBoard]
) -> None:
    desk = WorkDesk()
    board = board_for(boards, Client(transport=FakeYouTube()), tmp_path, desk)

    job = board.add(
        {"video": VIDEO_ID, "output": "subtitles", "subtitles": "translated", "language": "de"}
    )
    done = wait_for(board, job["id"])

    assert done["state"] == "done", done
    assert done["message"].endswith("nothing was translated")
    assert done["path"] == str(tmp_path / f"{NAME}.de-DE.srt")
    assert "Wir sind keine Fremden" in Path(done["path"]).read_text(encoding="utf-8")
    assert desk.take(0.05) is None


def test_translating_into_the_videos_own_language_uses_its_track(
    tmp_path: Path, boards: list[JobBoard]
) -> None:
    desk = WorkDesk()
    board = board_for(boards, Client(transport=FakeYouTube()), tmp_path, desk)

    job = board.add(
        {"video": VIDEO_ID, "output": "mp4", "subtitles": "translated", "language": "en"}
    )
    done = wait_for(board, job["id"])

    assert done["state"] == "done", done
    assert done["message"].endswith("nothing was translated")
    tracks = subtitle_tracks(Path(done["path"]))
    assert [(track.extended_language, track.flags & 1) for track in tracks] == [("en", 1)]
    assert desk.take(0.05) is None


def test_an_mp4_in_the_language_of_its_auto_generated_track_gets_that_track_once(
    tmp_path: Path, boards: list[JobBoard]
) -> None:
    desk = WorkDesk()
    board = board_for(boards, Client(transport=GeneratedCaptions(2)), tmp_path, desk)

    job = board.add(
        {"video": VIDEO_ID, "output": "mp4", "subtitles": "translated", "language": "en"}
    )
    done = wait_for(board, job["id"])

    assert done["state"] == "done", done
    assert done["message"] == ALREADY_IN_ENGLISH
    tracks = subtitle_tracks(Path(done["path"]))
    assert [(track.extended_language, track.flags & 1) for track in tracks] == [("en", 1)]
    assert desk.take(0.05) is None


@pytest.mark.parametrize("output", ["subtitles", "mp3"])
def test_a_regional_variant_of_the_tracks_language_is_the_same_language(
    tmp_path: Path, boards: list[JobBoard], output: str
) -> None:
    youtube = GeneratedCaptions(2)
    client = Client(transport=youtube)
    client._downloads = FakeFFmpegRuns().service(youtube)
    desk = WorkDesk()
    board = board_for(boards, client, tmp_path, desk)

    job = board.add(
        {"video": VIDEO_ID, "output": output, "subtitles": "translated", "language": "en-US"}
    )
    done = wait_for(board, job["id"])

    assert done["state"] == "done", done
    assert done["message"] == ALREADY_IN_ENGLISH
    srt = tmp_path / f"{NAME}.en.srt"
    assert str(srt) in done["files"]
    assert "Sentence 0" in srt.read_text(encoding="utf-8")
    assert desk.take(0.05) is None


def test_another_language_than_the_auto_generated_tracks_is_translated(
    tmp_path: Path, boards: list[JobBoard]
) -> None:
    client = Client(transport=GeneratedCaptions(2))
    translator = FakeTranslator(name=MODEL)
    board = board_for(
        boards, client, tmp_path, server_translate=server_translate(client, translator)
    )

    job = board.add(
        {"video": VIDEO_ID, "output": "subtitles", "subtitles": "translated", "language": "tr"}
    )
    done = wait_for(board, job["id"])

    assert done["state"] == "done", done
    assert done["message"] == "finished"
    assert translator.requests
    assert "SENTENCE 0" in Path(done["path"]).read_text(encoding="utf-8")


def test_a_video_without_subtitles_fails_with_the_librarys_message(
    tmp_path: Path, boards: list[JobBoard]
) -> None:
    with pytest.raises(TranscriptsDisabled) as expected:
        Client(transport=FakeYouTube(captions=False)).fetch(VIDEO_ID)
    board = board_for(boards, Client(transport=FakeYouTube(captions=False)), tmp_path)

    job = board.add(
        {"video": VIDEO_ID, "output": "mp4", "subtitles": "translated", "language": "tr"}
    )
    failed = wait_for(board, job["id"])

    assert failed["state"] == "failed"
    assert failed["error"] == {
        "message": expected.value.message,
        "suggestion": expected.value.suggestion,
    }
    assert failed["path"] is None


def test_cancel_in_every_state(tmp_path: Path, boards: list[JobBoard]) -> None:
    youtube = LongCaptions(150)
    client = Downloads(youtube, hold=True)
    desk = WorkDesk()
    idle = board_for(boards, client, tmp_path, desk, start=False)
    queued = idle.add({"video": VIDEO_ID, "output": "mp4", "subtitles": "none"})
    assert idle.cancel(queued["id"])["state"] == "cancelled"
    idle.start()
    assert desk.pending() == 0

    waiting = idle.add(
        {"video": VIDEO_ID, "output": "mp3", "subtitles": "translated", "language": "tr"}
    )
    wait_for(idle, waiting["id"], "waiting_for_assistant")
    assert idle.cancel(waiting["id"])["state"] == "cancelled"
    assert desk.take(0.05) is None

    translating = idle.add(
        {"video": VIDEO_ID, "output": "mp4", "subtitles": "translated", "language": "tr"}
    )
    work = take(desk)
    assert job_of(idle, translating["id"])["state"] == "translating"
    assert idle.cancel(translating["id"])["state"] == "cancelled"
    with pytest.raises(WorkGone):
        desk.answer(work.work_id, upper(work))

    downloading = idle.add({"video": VIDEO_ID, "output": "mp3", "subtitles": "none"})
    wait_for(idle, downloading["id"], "downloading")
    assert client.started.wait(10)
    cancelled = idle.cancel(downloading["id"])
    assert (cancelled["state"], cancelled["message"]) == ("cancelled", "cancelled")

    client.hold = False
    finished = wait_for(
        idle, idle.add({"video": VIDEO_ID, "output": "subtitles", "subtitles": "original"})["id"]
    )
    assert finished["state"] == "done", finished
    assert idle.cancel(finished["id"])["state"] == "done"
    for job in (queued, waiting, translating, downloading):
        assert job_of(idle, job["id"])["state"] == "cancelled"
    with pytest.raises(KeyError):
        idle.cancel("no such job")


def test_a_waiting_translation_does_not_hold_up_other_jobs(
    tmp_path: Path, boards: list[JobBoard]
) -> None:
    desk = WorkDesk()
    board = board_for(boards, Client(transport=FakeYouTube()), tmp_path, desk)

    waiting = board.add(
        {"video": VIDEO_ID, "output": "mp4", "subtitles": "translated", "language": "tr"}
    )
    wait_for(board, waiting["id"], "waiting_for_assistant")
    other = board.add({"video": VIDEO_ID, "output": "subtitles", "subtitles": "original"})
    media = board.add({"video": VIDEO_ID, "output": "mp4", "subtitles": "none"})

    assert wait_for(board, other["id"])["state"] == "done"
    assert wait_for(board, media["id"])["state"] == "done"
    assert job_of(board, waiting["id"])["state"] == "waiting_for_assistant"
    assert desk.pending() == 1


def test_jobs_that_need_no_assistant_pass_a_job_that_waits_for_it(
    tmp_path: Path, boards: list[JobBoard]
) -> None:
    desk = WorkDesk()
    board = board_for(boards, Client(transport=FakeYouTube()), tmp_path, desk)
    waiting = board.add(
        {"video": VIDEO_ID, "output": "mp4", "subtitles": "translated", "language": "tr"}
    )
    wait_for(board, waiting["id"], "waiting_for_assistant")
    later = board.add(
        {"video": VIDEO_ID, "output": "subtitles", "subtitles": "translated", "language": "it"}
    )
    wait_for(board, later["id"], "waiting_for_assistant")
    (tmp_path / f"{NAME}.mp3").write_bytes(b"a finished download")

    there = board.add(
        {"video": VIDEO_ID, "output": "mp3", "subtitles": "translated", "language": "fr"}
    )
    written = board.add(
        {"video": VIDEO_ID, "output": "subtitles", "subtitles": "translated", "language": "de"}
    )

    skipped = wait_for(board, there["id"])
    assert (skipped["state"], skipped["skipped"]) == ("done", True)
    german = wait_for(board, written["id"])
    assert german["state"] == "done", german
    assert german["message"].endswith("nothing was translated")
    assert job_of(board, waiting["id"])["state"] == "waiting_for_assistant"
    # The assistant translates one job at a time, in the order the jobs were made.
    assert job_of(board, later["id"])["state"] == "waiting_for_assistant"
    assert board.assistant_jobs() == 2
    work = take(desk)
    assert work.job_id == waiting["id"]
    assert board.assistant_jobs(excluding=work.job_id) == 1
    desk.answer(work.work_id, upper(work))
    assert take(desk).job_id == later["id"]
    assert wait_for(board, waiting["id"])["state"] == "done"
    assert board.assistant_jobs() == 1
    board.cancel(later["id"])
    assert board.assistant_jobs() == 0


def test_a_second_equal_job_is_the_first_one(tmp_path: Path, boards: list[JobBoard]) -> None:
    board = board_for(boards, Client(transport=FakeYouTube()), tmp_path, start=False)
    request = {"video": VIDEO_ID, "output": "subtitles", "subtitles": "original"}

    first = board.add(request)
    again = board.add({**request, "video": f"https://www.youtube.com/watch?v={VIDEO_ID}"})
    other = board.add({**request, "subtitles": "translated", "language": "tr"})
    board.start()
    wait_for(board, first["id"])
    later = board.add(request)

    assert again["id"] == first["id"]
    assert other["id"] != first["id"]
    assert later["id"] != first["id"]
    assert len(board.status()["jobs"]) == 3


@pytest.mark.parametrize(
    ("request_", "error", "words"),
    [
        ({"output": "mp4", "subtitles": "none"}, InvalidOption, "video"),
        ({"video": 42, "output": "mp4", "subtitles": "none"}, InvalidOption, "video"),
        (
            {"video": "not a video", "output": "mp4", "subtitles": "none"},
            InvalidVideoId,
            "video ID",
        ),
        ({"video": VIDEO_ID, "output": "mkv", "subtitles": "none"}, InvalidOption, "output"),
        ({"video": VIDEO_ID, "subtitles": "none"}, InvalidOption, "output"),
        ({"video": VIDEO_ID, "output": "mp4", "subtitles": "all"}, InvalidOption, "subtitles"),
        ({"video": VIDEO_ID, "output": "mp4"}, InvalidOption, "subtitles"),
        (
            {"video": VIDEO_ID, "output": "mp4", "subtitles": "translated"},
            InvalidOption,
            "language",
        ),
        (
            {"video": VIDEO_ID, "output": "mp4", "subtitles": "translated", "language": "../x"},
            InvalidOption,
            "language",
        ),
        (
            {"video": VIDEO_ID, "output": "mp4", "subtitles": "translated", "language": 7},
            InvalidOption,
            "language",
        ),
        (
            {"video": VIDEO_ID, "output": "mp4", "subtitles": "none", "overwrite": "yes"},
            InvalidOption,
            "overwrite",
        ),
        (
            {"video": VIDEO_ID, "output": "subtitles", "subtitles": "none"},
            InvalidOption,
            "needs subtitles",
        ),
        (
            {"video": VIDEO_ID, "output": "player", "subtitles": "none"},
            InvalidOption,
            "player.*needs a translation",
        ),
        (
            {"video": VIDEO_ID, "output": "player", "subtitles": "original"},
            InvalidOption,
            "player.*needs a translation",
        ),
    ],
)
def test_bad_requests_are_refused(
    tmp_path: Path,
    boards: list[JobBoard],
    request_: dict[str, Any],
    error: type[Exception],
    words: str,
) -> None:
    youtube = FakeYouTube()
    board = board_for(boards, Client(transport=youtube), tmp_path)

    with pytest.raises(error, match=words):
        board.add(request_)

    assert board.status()["jobs"] == []
    assert youtube.api.requests == []


def test_only_the_newest_twenty_jobs_are_kept(tmp_path: Path, boards: list[JobBoard]) -> None:
    board = board_for(boards, Client(transport=FakeYouTube()), tmp_path, start=False)
    languages = ["de", "fr", "es", "it", "ja", "ko", "nl", "pl", "pt", "ru", "sv"]
    requests = [
        {"video": VIDEO_ID, "output": output, "subtitles": "translated", "language": code}
        for code in languages
        for output in ("mp4", "mp3")
    ]
    made = [board.add(request) for request in requests[: KEEP + 1]]

    shown = [job["id"] for job in board.status()["jobs"]]
    assert shown == [job["id"] for job in reversed(made)][:KEEP]
    oldest = made[0]["id"]
    assert board.cancel(oldest)["state"] == "cancelled"  # unfinished jobs are never forgotten
    board.add({"video": VIDEO_ID, "output": "mp4", "subtitles": "none"})
    with pytest.raises(KeyError):
        board.cancel(oldest)


def test_status_and_video(tmp_path: Path, boards: list[JobBoard]) -> None:
    client = Client(transport=FakeYouTube())
    board = board_for(boards, client, tmp_path, start=False)
    status = board.status()
    assert status == {
        "name": "utmax",
        "version": __version__,
        "protocol": PROTOCOL,
        "download_dir": str(tmp_path),
        "translation": {"mode": "assistant", "model": None, "assistant_listening": False},
        "jobs": [],
    }
    assert PROTOCOL == 1

    serving = board_for(
        boards,
        client,
        tmp_path,
        start=False,
        translator_name=MODEL,
        server_translate=server_translate(client, FakeTranslator(name=MODEL)),
    )
    assert serving.status()["translation"] == {
        "mode": "server",
        "model": MODEL,
        "assistant_listening": False,
    }

    video = board.video(f"https://youtu.be/{VIDEO_ID}")
    assert video["video"] == {
        "video_id": VIDEO_ID,
        "title": TITLE,
        "channel": "Rick Astley",
        "duration_seconds": 213.0,
    }
    assert video["tracks"][:3] == [
        {"language_code": "en", "language": "English", "is_generated": False},
        {"language_code": "en", "language": "English (auto-generated)", "is_generated": True},
        {"language_code": "de-DE", "language": "German (Germany)", "is_generated": False},
    ]
    silent = board_for(boards, Client(transport=FakeYouTube(captions=False)), tmp_path)
    assert silent.video(VIDEO_ID)["tracks"] == []
    assert silent.video(VIDEO_ID)["video"]["title"] == TITLE
    with pytest.raises(InvalidVideoId):
        board.video("not a video")


def test_the_status_says_when_the_assistant_listens(tmp_path: Path, boards: list[JobBoard]) -> None:
    desk = WorkDesk()
    board = board_for(boards, Client(transport=FakeYouTube()), tmp_path, desk, start=False)
    assert desk.take(0.01) is None
    assert board.status()["translation"]["assistant_listening"] is True


def test_an_unwritable_folder_fails_with_the_folder_suggestion(
    tmp_path: Path, boards: list[JobBoard]
) -> None:
    blocked = tmp_path / "file.txt"
    blocked.write_text("not a folder", encoding="utf-8")
    board = board_for(boards, Client(transport=FakeYouTube()), blocked)

    media = wait_for(
        board, board.add({"video": VIDEO_ID, "output": "mp4", "subtitles": "none"})["id"]
    )
    srt = wait_for(
        board, board.add({"video": VIDEO_ID, "output": "subtitles", "subtitles": "original"})["id"]
    )

    for job in (media, srt):
        assert job["state"] == "failed"
        assert "file.txt" in job["error"]["message"]
        assert job["error"]["suggestion"] == FOLDER_SUGGESTION


def test_an_unexpected_error_fails_the_job_and_the_worker_goes_on(
    tmp_path: Path, boards: list[JobBoard], job_log: pytest.LogCaptureFixture
) -> None:
    board = board_for(boards, Downloads(FakeYouTube(), fail=True), tmp_path)

    failed = wait_for(
        board, board.add({"video": VIDEO_ID, "output": "mp4", "subtitles": "none"})["id"]
    )
    after = wait_for(
        board, board.add({"video": VIDEO_ID, "output": "mp4", "subtitles": "none"})["id"]
    )

    assert failed["state"] == "failed"
    assert "something nobody expected" not in failed["error"]["message"]
    assert failed["error"]["suggestion"]
    assert after["state"] == "done", after
    logged = [record for record in job_log.records if record.exc_info is not None]
    assert logged
    assert logged[0].levelno == logging.ERROR
    assert logged[0].exc_info is not None
    assert logged[0].exc_info[0] is RuntimeError


def test_close_cancels_what_runs_and_start_works_again(
    tmp_path: Path, boards: list[JobBoard]
) -> None:
    desk = WorkDesk()
    board = board_for(boards, Client(transport=FakeYouTube()), tmp_path, desk)
    waiting = board.add(
        {"video": VIDEO_ID, "output": "mp4", "subtitles": "translated", "language": "tr"}
    )
    wait_for(board, waiting["id"], "waiting_for_assistant")

    board.close()
    assert job_of(board, waiting["id"])["state"] == "cancelled"
    assert desk.take(0.05) is None
    late = board.add({"video": VIDEO_ID, "output": "subtitles", "subtitles": "original"})
    assert job_of(board, late["id"])["state"] == "queued"
    board.start()

    assert wait_for(board, late["id"])["state"] == "done"
    board.close()
    board.close()  # closing twice is harmless


# Translated subtitles on the player (spec section 5.8).

PLAYER = {"video": VIDEO_ID, "output": "player", "subtitles": "translated", "language": "tr"}
NO_SUBTITLES = {
    "video_id": VIDEO_ID,
    "job_id": None,
    "language": None,
    "complete": False,
    "pending": False,
    "cues": [],
}


def cues_of(transcript: Transcript, texts: dict[int, str] | None = None) -> list[dict[str, Any]]:
    """The answer's cues for the cues of ``transcript`` that have text, with ``texts`` by
    position when given."""
    cues = [segment for segment in transcript.segments if segment.text.strip()]
    chosen = texts if texts is not None else {i: cue.text for i, cue in enumerate(cues)}
    return [
        {"start": round(cues[i].start, 3), "end": round(cues[i].end, 3), "text": text}
        for i, text in sorted(chosen.items())
    ]


def wait_until(condition: Any, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "the condition never held"
        time.sleep(0.005)


def test_a_player_job_shows_the_translation_and_writes_no_file(
    tmp_path: Path, boards: list[JobBoard]
) -> None:
    existing = tmp_path / f"{NAME}.mp4"
    existing.write_bytes(b"a finished download")
    youtube = FakeYouTube()
    client = Client(transport=youtube)
    translator = FakeTranslator(name=MODEL)
    board = board_for(
        boards, client, tmp_path, server_translate=server_translate(client, translator)
    )

    job = board.add(PLAYER)
    assert set(job) == JOB_KEYS
    assert job["output"] == "player"
    done = wait_for(board, job["id"])

    assert done["state"] == "done", done
    assert done["message"] == "showing on the video"
    assert (done["path"], done["files"], done["skipped"]) == (None, [], False)
    assert done["title"] == TITLE
    assert translator.requests
    # Only the saved translation is written (spec section 5.9).
    assert sorted(tmp_path.iterdir()) == [existing, tmp_path / "translations"]
    assert existing.read_bytes() == b"a finished download"
    assert youtube.media.requests == []


def test_a_player_job_with_a_track_written_by_people_says_so(
    tmp_path: Path, boards: list[JobBoard]
) -> None:
    desk = WorkDesk()
    board = board_for(boards, Client(transport=FakeYouTube()), tmp_path, desk)

    done = wait_for(board, board.add({**PLAYER, "language": "de"})["id"])

    assert done["state"] == "done", done
    assert done["message"].endswith("nothing was translated")
    assert (done["path"], done["files"]) == (None, [])
    assert desk.take(0.05) is None
    answer = board.subtitles(VIDEO_ID)
    assert answer["complete"] is True
    assert [cue["text"] for cue in answer["cues"]] == ["Wir sind keine Fremden"]


@pytest.mark.parametrize("server", [False, True], ids=["assistant", "server translator"])
def test_a_player_job_in_the_language_of_its_auto_generated_track_translates_nothing(
    tmp_path: Path, boards: list[JobBoard], server: bool
) -> None:
    desk = WorkDesk()
    client = Client(transport=GeneratedCaptions())
    translator = FakeTranslator(name=MODEL)
    options = {"server_translate": server_translate(client, translator)} if server else {}
    board = board_for(boards, client, tmp_path, desk, **options)

    job = board.add({**PLAYER, "language": "en"})
    done = wait_for(board, job["id"])

    assert done["state"] == "done", done
    assert done["message"] == ALREADY_IN_ENGLISH
    assert (done["path"], done["files"]) == (None, [])
    assert translator.requests == []
    assert desk.take(0.05) is None
    answer = board.subtitles(VIDEO_ID)
    assert (answer["job_id"], answer["language"]) == (job["id"], "en")
    assert (answer["complete"], answer["pending"]) == (True, False)
    assert answer["cues"] == cues_of(client.fetch(VIDEO_ID))


def test_a_second_job_uses_the_translation_made_earlier(
    tmp_path: Path, boards: list[JobBoard]
) -> None:
    client = Client(transport=FakeYouTube())
    translator = FakeTranslator(name=MODEL)
    board = board_for(
        boards, client, tmp_path, server_translate=server_translate(client, translator)
    )
    shown = wait_for(board, board.add(PLAYER)["id"])
    assert shown["state"] == "done", shown
    asked = len(translator.requests)
    assert asked

    media = wait_for(board, board.add({**PLAYER, "output": "mp4"})["id"])
    srt = wait_for(board, board.add({**PLAYER, "output": "subtitles"})["id"])

    for job in (media, srt):
        assert job["state"] == "done", job
        assert job["message"] == "used the translation made earlier"
    assert len(translator.requests) == asked
    tracks = subtitle_tracks(Path(media["path"]))
    assert [(track.extended_language, track.flags & 1) for track in tracks] == [
        ("en", 0),
        ("tr", 1),
    ]
    assert "WE'RE NO STRANGERS TO LOVE" in Path(srt["path"]).read_text(encoding="utf-8")
    # The language codes are compared as they are.
    other = wait_for(board, board.add({**PLAYER, "language": "tr-TR"})["id"])
    assert other["message"] == "showing on the video"
    assert len(translator.requests) > asked


def test_a_job_that_waits_behind_the_same_translation_uses_it(
    tmp_path: Path, boards: list[JobBoard]
) -> None:
    desk = WorkDesk()
    board = board_for(boards, Client(transport=FakeYouTube()), tmp_path, desk)
    first = board.add(PLAYER)
    wait_for(board, first["id"], "waiting_for_assistant")
    second = board.add({**PLAYER, "output": "subtitles"})
    wait_for(board, second["id"], "waiting_for_assistant")

    work = take(desk)
    desk.answer(work.work_id, upper(work))

    assert wait_for(board, first["id"])["message"] == "showing on the video"
    written = wait_for(board, second["id"])
    assert written["state"] == "done", written
    assert written["message"] == "used the translation made earlier"
    assert desk.take(0.05) is None


def test_the_subtitles_of_a_video_without_translations(
    tmp_path: Path, boards: list[JobBoard]
) -> None:
    youtube = FakeYouTube()
    board = board_for(boards, Client(transport=youtube), tmp_path, start=False)

    assert board.subtitles(VIDEO_ID) == NO_SUBTITLES
    assert board.subtitles(f"https://youtu.be/{VIDEO_ID}") == NO_SUBTITLES
    with pytest.raises(InvalidVideoId):
        board.subtitles("not a video")
    board.add({"video": VIDEO_ID, "output": "subtitles", "subtitles": "original"})
    assert board.subtitles(VIDEO_ID) == NO_SUBTITLES
    assert youtube.api.requests == []


def test_the_subtitles_of_a_finished_translation(tmp_path: Path, boards: list[JobBoard]) -> None:
    client = Client(transport=FakeYouTube())
    board = board_for(
        boards,
        client,
        tmp_path,
        server_translate=server_translate(client, FakeTranslator(name=MODEL)),
    )
    job = wait_for(board, board.add(PLAYER)["id"])

    answer = board.subtitles(VIDEO_ID)

    source = client.fetch(VIDEO_ID)
    assert answer == {
        "video_id": VIDEO_ID,
        "job_id": job["id"],
        "language": "tr",
        "complete": True,
        "pending": False,
        "cues": cues_of(source, {i: cue["text"].upper() for i, cue in enumerate(cues_of(source))}),
    }
    starts = [cue["start"] for cue in answer["cues"]]
    assert starts == sorted(starts)
    assert all(cue["start"] < cue["end"] for cue in answer["cues"])


def test_failed_and_cancelled_translations_have_no_subtitles(
    tmp_path: Path, boards: list[JobBoard]
) -> None:
    silent = board_for(boards, Client(transport=FakeYouTube(captions=False)), tmp_path)
    failed = wait_for(silent, silent.add(PLAYER)["id"])
    assert failed["state"] == "failed"
    assert silent.subtitles(VIDEO_ID) == NO_SUBTITLES

    idle = board_for(boards, Client(transport=FakeYouTube()), tmp_path, start=False)
    cancelled = idle.add(PLAYER)
    assert idle.subtitles(VIDEO_ID)["pending"] is True
    idle.cancel(cancelled["id"])
    assert idle.subtitles(VIDEO_ID) == NO_SUBTITLES


def test_the_subtitles_of_a_translation_that_is_half_done(
    tmp_path: Path, boards: list[JobBoard]
) -> None:
    desk = WorkDesk()
    client = Client(transport=LongCaptions(150))
    board = board_for(boards, client, tmp_path, desk)
    job = board.add(PLAYER)
    source = client.fetch(VIDEO_ID)

    first = take(desk)
    assert board.subtitles(VIDEO_ID) == {**NO_SUBTITLES, "pending": True}
    desk.answer(first.work_id, upper(first))
    wait_until(lambda: board.subtitles(VIDEO_ID)["cues"])

    half = board.subtitles(VIDEO_ID)
    lines = {item["id"]: item["text"].upper() for item in first.request["items"]}
    assert 0 < len(lines) < 150
    assert half == {
        "video_id": VIDEO_ID,
        "job_id": job["id"],
        "language": "tr",
        "complete": False,
        "pending": True,
        "cues": cues_of(source, lines),
    }

    second = take(desk)
    desk.answer(second.work_id, upper(second))
    assert wait_for(board, job["id"])["state"] == "done"
    whole = board.subtitles(VIDEO_ID)
    assert (whole["complete"], whole["pending"]) == (True, False)
    assert [cue["text"] for cue in whole["cues"]] == [f"LINE {i}" for i in range(150)]
    assert whole["cues"] == cues_of(source, {i: f"LINE {i}" for i in range(150)})


def test_the_half_done_lines_of_merged_sentences_have_the_times_of_the_whole_translation(
    tmp_path: Path, boards: list[JobBoard]
) -> None:
    desk = WorkDesk()
    client = Client(transport=GeneratedCaptions(150))
    board = board_for(boards, client, tmp_path, desk)
    job = board.add(PLAYER)
    source = client.fetch(VIDEO_ID)
    assert source.is_generated
    merged = source.merge_sentences()
    assert len(merged.segments) == 150 < len(source.segments)

    first = take(desk)
    desk.answer(first.work_id, upper(first))
    wait_until(lambda: board.subtitles(VIDEO_ID)["cues"])
    half = board.subtitles(VIDEO_ID)["cues"]

    second = take(desk)
    desk.answer(second.work_id, upper(second))
    assert wait_for(board, job["id"])["state"] == "done"
    whole = board.subtitles(VIDEO_ID)["cues"]
    assert whole == cues_of(merged, {i: f"SENTENCE {i} ENDS HERE." for i in range(150)})
    assert 0 < len(half) < len(whole)
    assert half == whole[: len(half)]


def test_the_newest_translation_with_lines_is_answered(
    tmp_path: Path, boards: list[JobBoard]
) -> None:
    desk = WorkDesk()
    board = board_for(boards, Client(transport=FakeYouTube()), tmp_path, desk)
    turkish = board.add(PLAYER)
    work = take(desk)
    desk.answer(work.work_id, upper(work))
    wait_for(board, turkish["id"])

    french = board.add({**PLAYER, "language": "fr"})
    wait_for(board, french["id"], "waiting_for_assistant")
    older = board.subtitles(VIDEO_ID)
    assert (older["job_id"], older["language"]) == (turkish["id"], "tr")
    assert (older["complete"], older["pending"]) == (True, True)

    work = take(desk)
    desk.answer(work.work_id, [{**item, "text": "fr " + item["text"]} for item in upper(work)])
    wait_for(board, french["id"])
    newer = board.subtitles(VIDEO_ID)
    assert (newer["job_id"], newer["language"]) == (french["id"], "fr")
    assert (newer["complete"], newer["pending"]) == (True, False)
    assert all(cue["text"].startswith("fr ") for cue in newer["cues"])


# Saved translations (spec section 5.9).

USED_SAVED = "used the saved translation"


def saved_files(directory: Path) -> list[str]:
    folder = directory / "translations"
    return sorted(path.name for path in folder.iterdir()) if folder.is_dir() else []


def refuse(source: Transcript, language: str) -> Transcript:
    raise AssertionError("the translator was asked")


def translated_first(
    boards: list[JobBoard], directory: Path, *languages: str, youtube: FakeYouTube | None = None
) -> list[dict[str, Any]]:
    """Translate the video into ``languages`` for the player on a board of its own, which
    saves the translations in ``directory``; the cues of the last one."""
    client = Client(transport=youtube or FakeYouTube())
    board = board_for(
        boards, client, directory, server_translate=server_translate(client, FakeTranslator())
    )
    for language in languages or ("tr",):
        job = wait_for(board, board.add({**PLAYER, "language": language})["id"])
        assert job["state"] == "done", job
    cues: list[dict[str, Any]] = board.subtitles(VIDEO_ID)["cues"]
    board.close()
    return cues


def test_a_translation_by_the_server_translator_is_saved(
    tmp_path: Path, boards: list[JobBoard]
) -> None:
    cues = translated_first(boards, tmp_path)

    assert saved_files(tmp_path) == [f"{NAME}.tr.srt"]
    text = (tmp_path / "translations" / f"{NAME}.tr.srt").read_text(encoding="utf-8")
    assert "WE'RE NO STRANGERS TO LOVE" in text
    assert cues


def test_a_translation_through_the_desk_is_saved(tmp_path: Path, boards: list[JobBoard]) -> None:
    desk = WorkDesk()
    board = board_for(boards, Client(transport=LongCaptions(150)), tmp_path, desk)
    job = board.add({**PLAYER, "output": "subtitles"})
    for _ in range(2):
        work = take(desk)
        desk.answer(work.work_id, upper(work))

    done = wait_for(board, job["id"])

    assert done["state"] == "done", done
    assert saved_files(tmp_path) == [f"{NAME}.tr.srt"]
    saved = (tmp_path / "translations" / f"{NAME}.tr.srt").read_text(encoding="utf-8")
    assert saved == Path(done["path"]).read_text(encoding="utf-8")
    assert "LINE 149" in saved


def test_tracks_from_youtube_are_not_saved(tmp_path: Path, boards: list[JobBoard]) -> None:
    desk = WorkDesk()
    board = board_for(boards, Client(transport=FakeYouTube()), tmp_path, desk)
    generated = board_for(boards, Client(transport=GeneratedCaptions(2)), tmp_path, desk)

    written = wait_for(board, board.add({**PLAYER, "language": "de"})["id"])
    own = wait_for(generated, generated.add({**PLAYER, "language": "en"})["id"])

    assert written["message"] == (
        "used the German subtitles written by people; nothing was translated"
    )
    assert own["message"] == ALREADY_IN_ENGLISH
    assert saved_files(tmp_path) == []
    assert desk.take(0.05) is None


def test_a_save_that_fails_does_not_fail_the_job(
    tmp_path: Path, boards: list[JobBoard], job_log: pytest.LogCaptureFixture
) -> None:
    (tmp_path / "translations").write_text("not a folder", encoding="utf-8")
    client = Client(transport=FakeYouTube())
    board = board_for(
        boards, client, tmp_path, server_translate=server_translate(client, FakeTranslator())
    )

    done = wait_for(board, board.add(PLAYER)["id"])

    assert done["state"] == "done", done
    assert done["message"] == "showing on the video"
    assert board.subtitles(VIDEO_ID)["complete"] is True
    warned = [record for record in job_log.records if record.name == "utmax.mcp.translations"]
    assert [record.levelno for record in warned] == [logging.WARNING]


def test_a_new_board_shows_the_saved_translation_without_asking_youtube(
    tmp_path: Path, boards: list[JobBoard]
) -> None:
    cues = translated_first(boards, tmp_path)
    youtube = FakeYouTube()
    board = board_for(boards, Client(transport=youtube), tmp_path, server_translate=refuse)

    done = wait_for(board, board.add(PLAYER)["id"])

    assert done["state"] == "done", done
    assert done["message"] == USED_SAVED
    assert (done["path"], done["files"], done["title"]) == (None, [], TITLE)
    assert youtube.api.requests == []
    answer = board.subtitles(VIDEO_ID)
    assert (answer["job_id"], answer["language"]) == (done["id"], "tr")
    assert (answer["complete"], answer["pending"]) == (True, False)
    assert answer["cues"] == cues


@pytest.mark.parametrize("output", ["subtitles", "mp3"])
def test_a_new_board_writes_the_saved_translation(
    tmp_path: Path, boards: list[JobBoard], output: str
) -> None:
    translated_first(boards, tmp_path)
    youtube = FakeYouTube()
    client = Client(transport=youtube)
    client._downloads = FakeFFmpegRuns().service(youtube)
    desk = WorkDesk()
    board = board_for(boards, client, tmp_path, desk, server_translate=refuse)

    done = wait_for(board, board.add({**PLAYER, "output": output})["id"])

    assert done["state"] == "done", done
    assert done["message"] == USED_SAVED
    srt = tmp_path / f"{NAME}.tr.srt"
    assert str(srt) in done["files"]
    assert srt.read_text(encoding="utf-8") == (
        tmp_path / "translations" / f"{NAME}.tr.srt"
    ).read_text(encoding="utf-8")
    assert done["title"] == TITLE
    assert desk.take(0.01) is None


def test_a_new_board_puts_the_saved_translation_next_to_the_original_track_in_an_mp4(
    tmp_path: Path, boards: list[JobBoard]
) -> None:
    cues = translated_first(boards, tmp_path, youtube=LongCaptions(3))
    board = board_for(boards, Client(transport=LongCaptions(3)), tmp_path, server_translate=refuse)

    done = wait_for(board, board.add({**PLAYER, "output": "mp4"})["id"])

    assert done["state"] == "done", done
    assert done["message"] == USED_SAVED
    assert done["title"] == TITLE
    path = Path(done["path"])
    english, turkish = subtitle_tracks(path)
    assert [(english.extended_language, english.flags & 1)] == [("en", 0)]
    assert [(turkish.extended_language, turkish.flags & 1)] == [("tr", 1)]
    assert [cue["text"] for cue in cues] == ["LINE 0", "LINE 1", "LINE 2"]
    assert texts(path, turkish) == ["LINE 0", "LINE 1", "LINE 2"]
    assert texts(path, english) == ["Line 0", "Line 1", "Line 2"]


def test_a_player_job_marks_its_saved_translation_as_used_last(
    tmp_path: Path, boards: list[JobBoard]
) -> None:
    translated_first(boards, tmp_path, "tr", "fr")
    folder = tmp_path / "translations"
    turkish, french = folder / f"{NAME}.tr.srt", folder / f"{NAME}.fr.srt"
    os.utime(turkish, (1_000_000, 1_000_000))
    os.utime(french, (2_000_000, 2_000_000))
    board = board_for(boards, Client(transport=FakeYouTube()), tmp_path, server_translate=refuse)
    assert [item["language"] for item in board.translations(VIDEO_ID)["translations"]] == [
        "fr",
        "tr",
    ]

    shown = wait_for(board, board.add(PLAYER)["id"])
    assert shown["message"] == USED_SAVED
    assert [item["language"] for item in board.translations(VIDEO_ID)["translations"]] == [
        "tr",
        "fr",
    ]

    # Also when the translation comes from the board.
    os.utime(turkish, (1_000_000, 1_000_000))
    again = wait_for(board, board.add(PLAYER)["id"])
    assert again["message"] == "used the translation made earlier"
    assert turkish.stat().st_mtime > 2_000_000
    # A job that writes a file leaves the order alone.
    os.utime(turkish, (1_000_000, 1_000_000))
    written = wait_for(board, board.add({**PLAYER, "output": "subtitles"})["id"])
    assert written["state"] == "done", written
    assert turkish.stat().st_mtime == 1_000_000


def test_the_subtitles_of_a_video_with_saved_translations(
    tmp_path: Path, boards: list[JobBoard]
) -> None:
    translated_first(boards, tmp_path, "fr")
    cues = translated_first(boards, tmp_path, "tr")
    folder = tmp_path / "translations"
    os.utime(folder / f"{NAME}.fr.srt", (1_000_000, 1_000_000))
    youtube = FakeYouTube()
    board = board_for(boards, Client(transport=youtube), tmp_path, start=False)

    assert board.subtitles(VIDEO_ID) == {
        **NO_SUBTITLES,
        "language": "tr",
        "complete": True,
        "cues": cues,
    }
    # A job without lines yet: the saved translation, and the job is pending.
    board.add({**PLAYER, "language": "it"})
    assert board.subtitles(VIDEO_ID) == {
        **NO_SUBTITLES,
        "language": "tr",
        "complete": True,
        "pending": True,
        "cues": cues,
    }
    assert youtube.api.requests == []
    # A job with lines comes first.
    board.start()
    german = wait_for(board, board.add({**PLAYER, "language": "de"})["id"])
    answer = board.subtitles(VIDEO_ID)
    assert (answer["job_id"], answer["language"]) == (german["id"], "de")
    # A file that has no cue counts as not saved.
    (folder / f"{NAME}.tr.srt").write_text("no cue\n", encoding="utf-8")
    other = board_for(boards, Client(transport=FakeYouTube()), tmp_path, start=False)
    assert other.subtitles(VIDEO_ID)["language"] == "fr"


def test_the_translations_of_a_video(tmp_path: Path, boards: list[JobBoard]) -> None:
    youtube = FakeYouTube()
    board = board_for(boards, Client(transport=youtube), tmp_path, start=False)
    none: dict[str, Any] = {"video_id": VIDEO_ID, "showing": None, "translations": []}
    assert board.translations(VIDEO_ID) == none
    with pytest.raises(InvalidVideoId):
        board.translations("not a video")

    translated_first(boards, tmp_path, "tr", "fr")
    folder = tmp_path / "translations"
    os.utime(folder / f"{NAME}.tr.srt", (1_000_000, 1_000_000))

    assert board.translations(f"https://youtu.be/{VIDEO_ID}") == {
        "video_id": VIDEO_ID,
        "showing": "fr",
        "translations": [
            {"language": "fr", "path": str(folder / f"{NAME}.fr.srt")},
            {"language": "tr", "path": str(folder / f"{NAME}.tr.srt")},
        ],
    }
    assert board.translations("aaaaaaaaaaa") == {**none, "video_id": "aaaaaaaaaaa"}
    assert youtube.api.requests == []
