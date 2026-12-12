"""The file helpers the download tool and the extension's jobs share."""

from __future__ import annotations

from pathlib import Path

import pytest

from utmax.mcp.files import (
    FOLDER_SUGGESTION,
    Counter,
    existing_download,
    progress_message,
    write_subtitles,
)
from utmax.models import Progress, ProgressPhase, Transcript, VideoInfo

VIDEO = "dQw4w9WgXcQ"
TITLE = "Never Gonna Give You Up"
SRT = "1\n00:00:00,000 --> 00:00:01,500\nHello\n\n2\n00:00:01,500 --> 00:00:03,000\nWorld\n"


def transcript(title: str = TITLE) -> Transcript:
    return Transcript.from_srt(SRT, "en", video=VideoInfo(VIDEO, title, "Rick", "UC1", 3.0, False))


def test_the_folder_suggestion_names_the_setting() -> None:
    assert FOLDER_SUGGESTION == (
        "check that UTMAX_DOWNLOAD_DIR names a folder the MCP server can create and write to."
    )


def test_an_existing_download_is_found_by_its_title_and_id(tmp_path: Path) -> None:
    named = tmp_path / f"{TITLE} [{VIDEO}].mp4"
    named.write_bytes(b"video")

    assert existing_download(tmp_path, VIDEO, "mp4") == named
    assert existing_download(tmp_path, VIDEO, "mp3") is None
    assert existing_download(tmp_path, "aaaaaaaaaaa", "mp4") is None


def test_an_existing_download_named_after_its_id_is_found(tmp_path: Path) -> None:
    plain = tmp_path / f"{VIDEO}.mp4"
    plain.write_bytes(b"video")

    assert existing_download(tmp_path, VIDEO, "mp4") == plain


def test_a_missing_folder_has_no_downloads(tmp_path: Path) -> None:
    assert existing_download(tmp_path / "missing", VIDEO, "mp4") is None


def test_subtitles_are_written_into_a_new_folder(tmp_path: Path) -> None:
    folder = tmp_path / "new" / "folder"

    path = write_subtitles(folder, transcript())

    assert path == folder / f"{TITLE} [{VIDEO}].en.srt"
    text = path.read_text(encoding="utf-8")
    assert "00:00:00,000 --> 00:00:01,500\nHello" in text
    assert "\r" not in path.read_bytes().decode("utf-8")


def test_subtitles_can_be_written_as_webvtt(tmp_path: Path) -> None:
    path = write_subtitles(tmp_path, transcript(), "vtt")

    assert path == tmp_path / f"{TITLE} [{VIDEO}].en.vtt"
    assert path.read_text(encoding="utf-8").startswith("WEBVTT")


def test_subtitles_of_a_video_without_a_usable_title_are_named_after_its_id(
    tmp_path: Path,
) -> None:
    assert write_subtitles(tmp_path, transcript(title="")) == tmp_path / f"{VIDEO}.en.srt"


def test_progress_reads_well() -> None:
    assert progress_message(Progress(VIDEO, "downloading", 1_500_000, None)) == (
        "downloading: 1.5 MB"
    )
    assert progress_message(Progress(VIDEO, "downloading", 0, 2_000_000)) == (
        "downloading: 0.0 of 2.0 MB"
    )
    assert progress_message(Progress(VIDEO, "muxing", 9, 9)) == "muxing"


@pytest.mark.parametrize(
    ("given", "sent"),
    [
        pytest.param(
            [
                ("downloading", 0, 56005),
                ("downloading", 56005, 56005),
                ("muxing", 1318, 53602),
                ("finished", 53602, 53602),
            ],
            [
                (0, 112010, "downloading: 0.0 of 0.1 MB"),
                (56005, 112010, "downloading: 0.1 of 0.1 MB"),
                (57382, 112010, "muxing"),
                (112010, 112010, "finished"),
            ],
            id="the download fills the first half and muxing the second",
        ),
        pytest.param(
            [
                ("downloading", 0, 900),
                ("downloading", 900, 900),
                ("converting", 0, None),
                ("finished", 700, 700),
            ],
            [
                (0, 1800, "downloading: 0.0 of 0.0 MB"),
                (900, 1800, "downloading: 0.0 of 0.0 MB"),
                (901, 1800, "converting"),
                (1800, 1800, "finished"),
            ],
            id="a conversion that cannot count waits at half",
        ),
        pytest.param(
            [
                ("downloading", 100, 100),
                ("muxing", 0, 90),
                ("muxing", 0, 90),
                ("muxing", 90, 90),
                ("finished", 90, 90),
            ],
            [
                (100, 200, "downloading: 0.0 of 0.0 MB"),
                (101, 200, "muxing"),
                (200, 200, "muxing"),
                (201, 201, "finished"),
            ],
            id="every phase is announced even when it adds nothing",
        ),
        pytest.param(
            [
                ("downloading", 10, 100),
                ("downloading", 10, 100),
                ("downloading", 5, 100),
                ("downloading", 20, 100),
            ],
            [
                (10, 200, "downloading: 0.0 of 0.0 MB"),
                (20, 200, "downloading: 0.0 of 0.0 MB"),
            ],
            id="a repeat or a step back is left out",
        ),
        pytest.param(
            [("downloading", 5, None), ("downloading", 50, 100), ("finished", 90, 90)],
            [
                (5, None, "downloading: 0.0 MB"),
                (50, 200, "downloading: 0.0 of 0.0 MB"),
                (200, 200, "finished"),
            ],
            id="the total is sent once the size is known",
        ),
    ],
)
def test_one_bar_fills_through_the_phases_of_a_download(
    given: list[tuple[ProgressPhase, int, int | None]], sent: list[tuple[int, int | None, str]]
) -> None:
    counter = Counter()
    seen: list[tuple[int, int | None, str]] = []

    for phase, done, total in given:
        update = Progress(VIDEO, phase, done, total)
        counted = counter.count(update)
        if counted is not None:
            seen.append((*counted, progress_message(update)))

    assert seen == sent
