"""File helpers that the MCP tools and the extension's jobs share: where a download already is,
how subtitle files are named, and how download progress reads."""

from __future__ import annotations

import glob
from pathlib import Path
from typing import Literal

from utmax.core.filenames import default_filename, safe_name
from utmax.models import Container, Progress, ProgressPhase, Transcript

__all__ = [
    "FOLDER_SUGGESTION",
    "Counter",
    "existing_download",
    "progress_message",
    "write_subtitles",
]

# What to do about a file system error in the download folder.
FOLDER_SUGGESTION = (
    "check that UTMAX_DOWNLOAD_DIR names a folder the MCP server can create and write to."
)


def existing_download(directory: Path, video_id: str, container: Container) -> Path | None:
    """A finished download of ``video_id`` as ``container`` in ``directory``: utmax names it
    ``"{title} [{video_id}].{ext}"``, or ``"{video_id}.{ext}"`` when nothing of the title is left
    for a file name."""
    if not directory.is_dir():
        return None
    named = directory.glob("* " + glob.escape(f"[{video_id}].{container}"))
    plain = directory / f"{video_id}.{container}"
    return min([*named, *([plain] if plain.is_file() else [])], default=None)


def write_subtitles(
    directory: Path, transcript: Transcript, format: Literal["srt", "vtt"] = "srt"
) -> Path:
    """Write ``transcript`` to ``directory``, which is created when missing, as
    ``"{title} [{video_id}].{language}.{format}"``; the path of the file."""
    directory.mkdir(parents=True, exist_ok=True)
    language = safe_name(transcript.language_code) or "subtitles"
    name = default_filename(transcript.video, f"{language}.{format}")
    return transcript.save(directory / name, format=format)


def progress_message(update: Progress) -> str:
    """The phase of ``update`` in words, such as ``"downloading: 12.3 of 80.1 MB"``."""
    if update.phase != "downloading":
        return update.phase
    done = f"{update.bytes_done / 1_000_000:.1f}"
    if update.bytes_total is None:
        return f"downloading: {done} MB"
    return f"downloading: {done} of {update.bytes_total / 1_000_000:.1f} MB"


class Counter:
    """Turns the progress of one download into one bar that only fills.

    utmax counts every phase of a download from zero, but a client draws one bar for the call.
    The download fills the first half of it and muxing, which writes about as many bytes again,
    the second, so the total is twice the download's size from the first update that knows it;
    converting to MP3 reports no amounts and keeps the bar at half until the file is finished.
    MCP progress must grow with every notification: an update that would not move the bar on is
    left out, except the first one of a phase, which is sent one byte further so the client
    still learns of the phase.
    """

    def __init__(self) -> None:
        self._size: int | None = None
        self._sent: int | None = None
        self._phase: ProgressPhase | None = None

    def count(self, update: Progress) -> tuple[int, int | None] | None:
        """``(progress, total)`` for ``update``, or ``None`` when it would not move the bar."""
        if update.phase == "downloading" and update.bytes_total:
            self._size = update.bytes_total
        size = self._size
        total = None if size is None else 2 * size
        if update.phase == "downloading" or size is None:
            done = update.bytes_done
        elif update.phase == "finished":
            done = 2 * size
        elif update.phase == "muxing" and update.bytes_total:
            done = size + update.bytes_done * size // update.bytes_total
        else:
            done = size
        if total is not None:
            done = min(done, total)
        if self._sent is not None and done <= self._sent:
            if update.phase == self._phase:
                return None
            done = self._sent + 1
            total = None if total is None else max(total, done)
        self._sent, self._phase = done, update.phase
        return done, total
