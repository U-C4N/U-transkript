"""Saved translations: subtitle files in the folder translations inside the download folder."""

from __future__ import annotations

import logging
import os
from pathlib import Path

import pytest

from utmax.mcp.translations import FOLDER, Saved, TranslationStore
from utmax.models import Transcript, VideoInfo

VIDEO = "dQw4w9WgXcQ"
TITLE = "Never Gonna Give You Up"
SRT = (
    "1\n00:00:00,079 --> 00:00:02,559\nAşkın yabancısı değiliz\n\n"
    "2\n00:00:02,559 --> 00:00:05,001\nKuralları biliyorsun\nben de\n"
)


def translation(language: str = "tr", title: str = TITLE, video: str = VIDEO) -> Transcript:
    info = VideoInfo(video, title, "Rick", "UC1", 213.0, False)
    return Transcript.from_srt(SRT, language, video=info, translator="gemini=gemini-3.8-flash")


def used(path: Path, at: float) -> None:
    os.utime(path, (at, at))


def test_a_saved_translation_is_listed_and_loads_with_the_same_lines(tmp_path: Path) -> None:
    store = TranslationStore(tmp_path)

    path = store.save(translation())

    assert FOLDER == "translations"
    assert path == tmp_path / FOLDER / f"{TITLE} [{VIDEO}].tr.srt"
    assert store.saved(VIDEO) == [Saved("tr", path, path.stat().st_mtime)]
    loaded = store.load(VIDEO, "tr")
    assert loaded is not None
    assert [(round(cue.start, 3), round(cue.end, 3), cue.text) for cue in loaded] == [
        (0.079, 2.559, "Aşkın yabancısı değiliz"),
        (2.559, 5.001, "Kuralları biliyorsun\nben de"),
    ]
    assert (loaded.video.video_id, loaded.video.title) == (VIDEO, TITLE)
    assert (loaded.language_code, loaded.language, loaded.translator) == ("tr", "Turkish", "utmax")
    assert store.load(VIDEO, "fr") is None
    assert store.load("aaaaaaaaaaa", "tr") is None


@pytest.mark.parametrize("title", ["A new title", TITLE.lower(), ""])
def test_saving_again_under_another_title_leaves_one_file(tmp_path: Path, title: str) -> None:
    store = TranslationStore(tmp_path)
    store.save(translation())
    store.save(translation(language="fr"))

    path = store.save(translation(title=title))

    assert path is not None
    assert path.name == (f"{title} [{VIDEO}].tr.srt" if title else f"{VIDEO}.tr.srt")
    turkish = [saved for saved in store.saved(VIDEO) if saved.language == "tr"]
    assert [saved.path.name.lower() for saved in turkish] == [path.name.lower()]
    assert len(list((tmp_path / FOLDER).iterdir())) == 2
    loaded = store.load(VIDEO, "tr")
    assert loaded is not None
    assert loaded.video.title.lower() == title.lower()


def test_translations_are_listed_used_last_first_and_touch_moves_one_to_the_front(
    tmp_path: Path,
) -> None:
    store = TranslationStore(tmp_path)
    turkish = store.save(translation())
    french = store.save(translation(language="fr"))
    assert turkish is not None
    assert french is not None
    used(turkish, 1_000_000)
    used(french, 2_000_000)

    assert store.saved(VIDEO) == [Saved("fr", french, 2_000_000), Saved("tr", turkish, 1_000_000)]

    store.touch(VIDEO, "tr")
    assert [saved.language for saved in store.saved(VIDEO)] == ["tr", "fr"]
    assert store.saved(VIDEO)[0].used_at > 2_000_000
    store.touch(VIDEO, "de")  # not saved: nothing happens
    store.touch("aaaaaaaaaaa", "tr")
    assert [saved.language for saved in store.saved(VIDEO)] == ["tr", "fr"]


def test_a_file_without_a_cue_or_that_cannot_be_read_is_not_loaded(tmp_path: Path) -> None:
    folder = tmp_path / FOLDER
    folder.mkdir()
    (folder / f"Empty [{VIDEO}].tr.srt").write_text("no cue here\n", encoding="utf-8")
    (folder / f"Broken [{VIDEO}].fr.srt").write_bytes(b"\xff\xfe\x00 not UTF-8 \xc3")
    store = TranslationStore(tmp_path)

    assert {saved.language for saved in store.saved(VIDEO)} == {"tr", "fr"}
    assert store.load(VIDEO, "tr") is None
    assert store.load(VIDEO, "fr") is None


def test_a_missing_folder_has_no_translations(tmp_path: Path) -> None:
    store = TranslationStore(tmp_path / "missing")

    assert store.saved(VIDEO) == []
    assert store.load(VIDEO, "tr") is None
    store.touch(VIDEO, "tr")
    assert not (tmp_path / "missing").exists()


def test_only_the_names_of_the_video_and_a_language_code_are_listed(tmp_path: Path) -> None:
    folder = tmp_path / FOLDER
    folder.mkdir()
    for name in (
        f"Clip [{VIDEO.lower()}].tr.srt",  # the video ID differs only by case
        f"Clip [{VIDEO}x].tr.srt",
        f"Clip [{VIDEO}].english_.srt",  # not a language code
        f"Clip [{VIDEO}].tr.vtt",
        f"Clip [{VIDEO}].srt",
        f"Clip [{VIDEO}] .tr.srt",
        f"Clip[{VIDEO}].tr.srt",
        f"x{VIDEO}.tr.srt",
    ):
        (folder / name).write_text(SRT, encoding="utf-8")
    (folder / f"A folder [{VIDEO}].de.srt").mkdir()
    store = TranslationStore(tmp_path)

    assert store.saved(VIDEO) == []
    assert store.load(VIDEO, "tr") is None


def test_a_title_that_ends_in_brackets_and_a_name_of_the_id_alone(tmp_path: Path) -> None:
    other = "abcdefghijk"
    folder = tmp_path / FOLDER
    folder.mkdir()
    bracketed = folder / f"Clip [{other}] [{VIDEO}].pt-BR.srt"
    plain = folder / f"{VIDEO}.zh-Hans.srt"
    for path in (bracketed, plain):
        path.write_text(SRT, encoding="utf-8")
    used(bracketed, 2_000_000)
    used(plain, 1_000_000)
    store = TranslationStore(tmp_path)

    assert store.saved(VIDEO) == [
        Saved("pt-BR", bracketed, 2_000_000),
        Saved("zh-Hans", plain, 1_000_000),
    ]
    assert store.saved(other) == []
    brazilian = store.load(VIDEO, "pt-BR")
    chinese = store.load(VIDEO, "zh-Hans")
    assert brazilian is not None
    assert chinese is not None
    assert brazilian.video.title == f"Clip [{other}]"
    assert chinese.video.title == ""


def test_an_unchanged_file_is_read_once(tmp_path: Path) -> None:
    store = TranslationStore(tmp_path)
    path = store.save(translation())
    assert path is not None

    first = store.load(VIDEO, "tr")
    assert first is not None
    assert store.load(VIDEO, "tr") is first
    store.touch(VIDEO, "tr")
    assert store.load(VIDEO, "tr") is first

    path.write_text(SRT.replace("değiliz", "DEĞİLİZ"), encoding="utf-8")
    used(path, 3_000_000)
    changed = store.load(VIDEO, "tr")
    assert changed is not None
    assert changed is not first
    assert changed[0].text == "Aşkın yabancısı DEĞİLİZ"


def test_many_files_are_read_and_the_oldest_reads_are_forgotten(tmp_path: Path) -> None:
    store = TranslationStore(tmp_path)
    videos = [f"video{n:06d}" for n in range(20)]
    for video in videos:
        store.save(translation(video=video))

    first = [store.load(video, "tr") for video in videos]

    assert all(loaded is not None for loaded in first)
    assert store.load(videos[-1], "tr") is first[-1]


def test_a_folder_that_cannot_be_written_gives_none_and_a_warning(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    blocked = tmp_path / "file.txt"
    blocked.write_text("not a folder", encoding="utf-8")
    store = TranslationStore(blocked)

    with caplog.at_level(logging.WARNING, logger="utmax.mcp.translations"):
        assert store.save(translation()) is None

    (record,) = caplog.records
    assert record.name == "utmax.mcp.translations"
    assert record.levelno == logging.WARNING
    assert VIDEO in record.getMessage()
    assert store.saved(VIDEO) == []


def test_an_old_file_that_cannot_be_removed_is_logged(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = TranslationStore(tmp_path)
    old = store.save(translation(title="Old"))
    assert old is not None

    def refuse(self: Path, missing_ok: bool = False) -> None:
        raise PermissionError(f"in use: {self.name}")

    monkeypatch.setattr(Path, "unlink", refuse)
    with caplog.at_level(logging.WARNING, logger="utmax.mcp.translations"):
        new = store.save(translation(title="New"))

    assert new is not None
    assert old.is_file()
    assert new.is_file()
    (record,) = caplog.records
    assert "Old" in record.getMessage()


def test_a_translation_that_cannot_be_touched_is_logged(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = TranslationStore(tmp_path)
    path = store.save(translation())
    assert path is not None
    used(path, 1_000_000)

    def refuse(*args: object, **options: object) -> None:
        raise PermissionError("read-only")

    monkeypatch.setattr(os, "utime", refuse)
    with caplog.at_level(logging.WARNING, logger="utmax.mcp.translations"):
        store.touch(VIDEO, "tr")

    assert store.saved(VIDEO)[0].used_at == 1_000_000
    (record,) = caplog.records
    assert "read-only" in record.getMessage()


def test_a_file_that_goes_away_while_the_folder_is_read_leaves_the_others(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = TranslationStore(tmp_path)
    store.save(translation())
    gone = store.save(translation(language="fr"))
    assert gone is not None
    scandir = os.scandir

    class Gone:
        """A directory entry whose file was removed after the folder was listed (on POSIX,
        DirEntry.stat() asks the file system)."""

        def __init__(self, entry: os.DirEntry[str]) -> None:
            self.name, self.path = entry.name, entry.path

        def is_file(self) -> bool:
            return True

        def stat(self) -> os.stat_result:
            raise FileNotFoundError(self.path)

    class Entries:
        def __init__(self, path: Path) -> None:
            self._entries = scandir(path)

        def __enter__(self) -> list[object]:
            entries = list(self._entries.__enter__())
            return [Gone(entry) if entry.path == str(gone) else entry for entry in entries]

        def __exit__(self, *details: object) -> None:
            self._entries.__exit__(*details)

    monkeypatch.setattr("utmax.mcp.translations.os.scandir", Entries)

    assert [saved.language for saved in store.saved(VIDEO)] == ["tr"]
    assert store.load(VIDEO, "tr") is not None
