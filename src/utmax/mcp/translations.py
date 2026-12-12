"""Saved translations: the translations made for the browser extension, kept as subtitle files.

Every translation a translator makes is saved in the folder ``translations`` inside the download
folder, named like the other subtitle files: ``{title} [{video_id}].{language}.srt``, or
``{video_id}.{language}.srt`` when nothing of the title is left for a file name. There is one
file for each video and language, and the file modified last is the translation used last.
Deleting a file forgets the translation once the server restarts (the job board keeps the
translations it made or used until then). The store reads file names to list the translations,
and reads a file again only when it changed. It logs to ``utmax.mcp.translations``.
"""

from __future__ import annotations

import logging
import os
import re
import threading
from dataclasses import dataclass
from pathlib import Path

from utmax.mcp.files import write_subtitles
from utmax.models import Transcript, VideoInfo

__all__ = ["FOLDER", "LANGUAGE_CODE", "Saved", "TranslationStore"]

log = logging.getLogger("utmax.mcp.translations")

FOLDER = "translations"
# A language code such as "tr", "pt-BR" or "zh-Hans", as the server's tools take it.
LANGUAGE_CODE = re.compile(r"[A-Za-z]{2,3}(-[A-Za-z0-9]{1,8})*")
# Who made a loaded translation: the file does not say.
_TRANSLATOR = "utmax"
# "{title} [{video_id}].{language}.srt" or "{video_id}.{language}.srt"; the bracket group is
# the last one, right before the language, so a title may end in brackets of its own.
_NAME = re.compile(
    r"(?:(?P<title>.*) \[(?P<named>[^\[\]]*)\]|(?P<plain>[^ \[\]]*))\.(?P<language>[^.]*)\.srt",
    re.DOTALL,
)
# How many files the store keeps as it read them.
_KEEP_READ = 8


@dataclass(frozen=True, slots=True)
class Saved:
    """A saved translation: its language, its file, and when it was used last (the file's
    modification time)."""

    language: str
    path: Path
    used_at: float


class TranslationStore:
    """The saved translations in ``directory / FOLDER``; ``directory`` is the download folder.

    Safe to use from several threads at once.
    """

    def __init__(self, directory: Path) -> None:
        self._folder = directory / FOLDER
        # Guards saving and touching, and the files as they were read.
        self._lock = threading.Lock()
        # By path: the modification time a file had when it was read, and what it held.
        self._read: dict[Path, tuple[float, Transcript | None]] = {}

    def save(self, translation: Transcript) -> Path | None:
        """Save ``translation`` and remove the other saved files of its video and language;
        the file, or ``None`` when the folder cannot be written (a warning is logged)."""
        video_id, language = translation.video.video_id, translation.language_code
        with self._lock:
            try:
                path = write_subtitles(self._folder, translation)
            except OSError as error:
                log.warning(
                    "could not save the %s translation of %s: %s", language, video_id, error
                )
                return None
            for saved in self.saved(video_id):
                if saved.language != language:
                    continue
                try:
                    # On a file system that ignores case, the old name may be the new file.
                    if not saved.path.samefile(path):
                        saved.path.unlink(missing_ok=True)
                except OSError as error:
                    log.warning("could not remove the old translation %s: %s", saved.path, error)
        log.debug("saved the %s translation of %s as %s", language, video_id, path)
        return path

    def saved(self, video_id: str) -> list[Saved]:
        """The saved translations of ``video_id``, used last first; none when the folder is
        missing. The video ID is compared exactly, also where file names ignore case."""
        found: list[Saved] = []
        try:
            with os.scandir(self._folder) as entries:
                for entry in entries:
                    named = _named(entry.name)
                    if named is None or named[0] != video_id:
                        continue
                    try:
                        if entry.is_file():
                            found.append(Saved(named[2], Path(entry.path), entry.stat().st_mtime))
                    except OSError:
                        # The file went away while the folder was read.
                        continue
        except OSError:
            # A missing folder.
            return []
        return sorted(found, key=lambda saved: (-saved.used_at, saved.language))

    def load(self, video_id: str, language: str) -> Transcript | None:
        """The saved translation of ``video_id`` in ``language``; ``None`` when it is not
        saved, has no cue or cannot be read. Its video holds the video ID and the title of the
        file name, and its translator is ``"utmax"``."""
        saved = next((saved for saved in self.saved(video_id) if saved.language == language), None)
        if saved is None:
            return None
        with self._lock:
            read = self._read.get(saved.path)
        if read is not None and read[0] == saved.used_at:
            return read[1]
        transcript = _read(saved.path, video_id, language)
        with self._lock:
            self._read.pop(saved.path, None)
            self._read[saved.path] = (saved.used_at, transcript)
            while len(self._read) > _KEEP_READ:
                del self._read[next(iter(self._read))]
        return transcript

    def touch(self, video_id: str, language: str) -> None:
        """Mark the saved translation of ``video_id`` in ``language`` as used last; nothing
        happens when it is not saved."""
        with self._lock:
            saved = next(
                (saved for saved in self.saved(video_id) if saved.language == language), None
            )
            if saved is None:
                return
            try:
                os.utime(saved.path)
                used_at = saved.path.stat().st_mtime
            except OSError as error:
                log.warning("could not mark %s as used last: %s", saved.path, error)
                return
            read = self._read.get(saved.path)
            if read is not None and read[0] == saved.used_at:
                self._read[saved.path] = (used_at, read[1])


def _named(name: str) -> tuple[str, str, str] | None:
    """The video ID, title and language of a saved translation named ``name``; ``None`` for
    a name that is not one."""
    match = _NAME.fullmatch(name)
    if match is None or not LANGUAGE_CODE.fullmatch(match["language"]):
        return None
    if match["named"] is None:
        return match["plain"], "", match["language"]
    return match["named"], match["title"], match["language"]


def _read(path: Path, video_id: str, language: str) -> Transcript | None:
    """The translation in the file ``path``; ``None`` when it has no cue or cannot be read."""
    _, title, _ = _named(path.name) or (video_id, "", language)
    info = VideoInfo(video_id, title, "", "", 0.0, False)
    try:
        text = path.read_text(encoding="utf-8")
        return Transcript.from_srt(text, language, video=info, translator=_TRANSLATOR)
    except (OSError, ValueError) as error:  # InvalidOption, for a file without a cue, too
        log.warning("could not read the saved translation %s: %s", path, error)
        return None
