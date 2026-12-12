"""The utmax MCP server: YouTube transcripts, playlists, formats, downloads and subtitle files
as tools.

Every tool returns structured output. A utmax error becomes a tool error that reads
``"<message> Suggestion: <what to do>"``, so the model can explain it or try again. By default
the server calls no AI provider: the assistant that uses it translates transcripts itself.
With ``UTMAX_TRANSLATOR`` set (see :mod:`utmax.mcp.config`), ``download`` and
``save_subtitles`` also translate on the server through :func:`utmax.translate`, which is
faster for long videos.

The server also serves the utmax browser extension: while a session runs, the bridge
(:mod:`utmax.mcp.bridge`) listens on ``127.0.0.1`` and the job board (:mod:`utmax.mcp.jobs`)
runs the extension's downloads. The assistant translates for those jobs through two more
tools, ``extension_next`` and ``extension_deliver``, batch by batch
(:mod:`utmax.mcp.assistant`); with ``UTMAX_TRANSLATOR`` set the server translates instead.
"""

from __future__ import annotations

import inspect
import io
import logging
import queue
import sys
import threading
from collections import OrderedDict
from collections.abc import AsyncIterator, Callable, Coroutine, Hashable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Any, Generic, Literal, TypeVar

import anyio
import anyio.to_thread
from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

from utmax import Client, Translator, __version__
from utmax.core.ids import parse_video_id
from utmax.core.streams import file_types, pick_video
from utmax.errors import InvalidOption, ProviderAuthError, ProviderNotInstalled, UTMaxError
from utmax.mcp.assistant import Work, WorkDesk, WorkGone
from utmax.mcp.bridge import Bridge
from utmax.mcp.config import Config
from utmax.mcp.files import (
    FOLDER_SUGGESTION,
    Counter,
    existing_download,
    progress_message,
    write_subtitles,
)
from utmax.mcp.jobs import JobBoard, ServerTranslate
from utmax.models import (
    CollectionKind,
    Container,
    Format,
    FormatList,
    FormatName,
    Progress,
    Quality,
    SubtitleMode,
    Transcript,
    VideoInfo,
)
from utmax.providers import InvalidResponse

__all__ = [
    "DEFAULT_WAIT",
    "EXTENSION_INSTRUCTIONS",
    "EXTENSION_SERVER_INSTRUCTIONS",
    "HEARTBEAT",
    "NEXT_WAIT",
    "DownloadOut",
    "Extension",
    "FormatsOut",
    "ResolutionOut",
    "SavedOut",
    "TrackOut",
    "TracksOut",
    "TranscriptOut",
    "TranslatedSubtitle",
    "VideoEntryOut",
    "VideoOut",
    "VideosOut",
    "WorkItem",
    "WorkModel",
    "WorkOut",
    "build_extension",
    "build_server",
    "download_file",
    "formats_out",
    "run",
    "save_subtitle_file",
]

log = logging.getLogger("utmax.mcp")
_F = TypeVar("_F", bound=Callable[..., Any])

# Seconds between looks at the progress the download threads queued.
PROGRESS_POLL = 0.1
_VIDEO_FILE_TYPES: tuple[Container, ...] = ("mp4", "mov", "mkv", "webm")
# Languages translated at the same time; each also sends its batches in parallel.
_TRANSLATION_THREADS = 4

INSTRUCTIONS = (
    "Tools for YouTube videos, given as URLs or 11-character video IDs: list a video's subtitle "
    "tracks, get its transcript (plain text, SRT, WebVTT, JSON or timestamped lines), list the "
    "videos of a playlist or channel, list the formats a video can be downloaded in, download a "
    "video or its audio, and save subtitles as files in the server's download folder. Read long "
    "transcripts in parts with max_chars and next_offset. To translate a transcript, get it as "
    "srt or vtt and translate its text lines yourself, keeping the timing lines as they are. "
    "When the user asks to download a video, call download right away: it takes the highest "
    "quality by default, with subtitles in the spoken language. Do not ask about options the "
    "user did not mention; pass the ones they did: a file type (format), a quality level "
    '(quality="medium" for medium quality, at most 720p; quality="low" for low quality or a '
    "small file, at most 360p), a resolution such as 1080, or subtitles: other languages "
    "(list_tracks), a translation into a language they name (translate it yourself and pass "
    "it as translated_subtitles), or none (subtitles=[]). Call list_formats only when the user "
    "asks what a video can be downloaded as, or names a resolution you need to check. When "
    "the user only wants subtitles, call save_subtitles; to save a translation, pass your "
    "translated text as translated_srt. A download that finds its file already there returns "
    "skipped=true; call it again with overwrite=true when the user wants another quality, "
    "resolution or other subtitles."
)


EXTENSION_INSTRUCTIONS = (
    "The utmax browser extension sends its translation work to you. When the user asks you to "
    "serve (or listen to) the utmax extension, call extension_next. When it returns work, "
    "translate the text of every item in work.request into its target_language as work.rules "
    "say, and answer with extension_deliver(work_id, items): one {id, text} per item, with the "
    "same ids in the same order. extension_deliver returns the next work; when it returns none, "
    "call extension_next again. When a call fails with a timeout, call it again with a smaller "
    "wait_seconds. Go on until the user tells you to stop, without reporting after every batch."
)
EXTENSION_SERVER_INSTRUCTIONS = (
    "This server also translates for the utmax browser extension by itself, so you do not need "
    "extension_next or extension_deliver."
)

# Seconds between the progress notifications of a waiting extension_next.
HEARTBEAT = 15.0
# Seconds extension_deliver waits for the next batch after an answer.
NEXT_WAIT = 3.0
# Seconds extension_next waits for work by default, and at most.
DEFAULT_WAIT = 1500
_MAX_WAIT = 3600


def instructions(translator: str | None = None) -> str:
    """The server's instructions; with a ``translator``, they let the server translate, also
    for the browser extension."""
    if translator is None:
        return f"{INSTRUCTIONS} {EXTENSION_INSTRUCTIONS}"
    return (
        f"{INSTRUCTIONS} This server translates subtitles itself with {translator}, faster than "
        "you can: when the user wants subtitles in another language, pass translate_to "
        "(language codes for download, one code for save_subtitles) instead of translating "
        f"them yourself. {EXTENSION_SERVER_INSTRUCTIONS}"
    )


VideoArg = Annotated[str, Field(description="A YouTube video URL or 11-character video ID.")]
LanguagesArg = Annotated[
    list[str] | None,
    Field(
        description=(
            'Language codes in order of preference, such as ["de", "en"]; "de" also finds '
            '"de-DE". Default: the language spoken in the video.'
        )
    ),
]
FormatArg = Annotated[
    FormatName,
    Field(
        description=(
            "txt: plain text; srt or vtt: subtitles; json: segments with times; pretty: "
            "[MM:SS] lines."
        )
    ),
]
TrackSourceArg = Annotated[
    Literal["any", "manual", "generated"],
    Field(
        description=(
            "manual: only subtitles written by people; generated: only YouTube's automatic "
            "ones; any: manual first."
        )
    ),
]
OffsetArg = Annotated[
    int, Field(ge=0, description="Return the content from this character on (see next_offset).")
]
MaxCharsArg = Annotated[
    int | None,
    Field(
        ge=1,
        description=("Return at most this many characters (cut at a line or word end); null: all."),
    ),
]
CollectionArg = Annotated[
    str,
    Field(
        description=(
            "A playlist URL or ID, or a channel URL, @handle or channel ID; a channel link's tab "
            "(/videos, /shorts, /streams) picks the list."
        )
    ),
]
KindArg = Annotated[
    CollectionKind | None,
    Field(
        description=(
            "For channels: all uploads, videos (long-form), shorts or live (past streams). "
            "Default: the link's tab, else all."
        )
    ),
]
LimitArg = Annotated[int, Field(ge=1, le=5000, description="The most videos to list.")]
ContainerArg = Annotated[
    Container | None,
    Field(
        description=(
            "mp4, mkv, webm or mov: video with sound; m4a or mp3: audio only (mp3 needs "
            "ffmpeg). null, the default: mp4, or mkv when only mkv holds the largest picture "
            "(often VP9 in 4K). webm takes VP9 or AV1 with Opus, and subtitles only as files."
        )
    ),
]
QualityArg = Annotated[
    Quality,
    Field(
        description=(
            "best (the default): the largest picture the file type holds (mp4: AV1 or H.264, "
            "up to 8K); medium: the same up to 720p; low: up to 360p with the smallest audio, "
            "for small files; compat: H.264 up to 1080p, plays everywhere."
        )
    ),
]
SubtitlesArg = Annotated[
    list[str] | None,
    Field(
        description=(
            'Subtitle languages to add, such as ["en", "de"]. Default: the spoken '
            "language for videos, none for audio; [] adds none. Audio files (m4a, mp3) get "
            "them as .srt files next to them."
        )
    ),
]
SubtitleModeArg = Annotated[
    SubtitleMode,
    Field(description="embed: inside the video; sidecar: .srt files next to it; both: the two."),
]
ResolutionArg = Annotated[
    int | None,
    Field(
        ge=1,
        description=(
            "The largest picture to take, as lines of its short side (1080 means at most "
            "1080p); null: the largest. list_formats shows what the video has."
        ),
    ),
]


# A language code such as "tr", "pt-BR" or "zh-Hans": it ends up in file names.
LANGUAGE_CODE = r"^[A-Za-z]{2,3}(-[A-Za-z0-9]{1,8})*$"


class TranslatedSubtitle(BaseModel):
    language: str = Field(
        pattern=LANGUAGE_CODE, description='The language code of the translation, such as "tr".'
    )
    srt: str = Field(description="The translated subtitles as SRT (or WebVTT) text.")


TranslatedArg = Annotated[
    list[TranslatedSubtitle] | None,
    Field(
        description=(
            "Subtitles you translated, to add like subtitles; the first one is shown by default. "
            "Without subtitles, only these are added."
        )
    ),
]
TranslateToArg = Annotated[
    list[Annotated[str, Field(pattern=LANGUAGE_CODE)]] | None,
    Field(
        description=(
            'Languages the server translates the subtitles into, such as ["tr"], with the '
            "model of its UTMAX_TRANSLATOR setting; the first one is shown by default. It "
            "translates the first of subtitles, else the spoken language."
        )
    ),
]
TranslateOneArg = Annotated[
    str | None,
    Field(
        pattern=LANGUAGE_CODE,
        description=(
            "A language the server translates the subtitles into before saving them, such as "
            '"tr", with the model of its UTMAX_TRANSLATOR setting.'
        ),
    ),
]
OverwriteArg = Annotated[
    bool,
    Field(description="Download again a file that is already in the download folder."),
]
TranslatedSrtArg = Annotated[
    str | None,
    Field(description="Subtitles you translated, as SRT (or WebVTT) text, to save instead."),
]
TranslatedLanguageArg = Annotated[
    str | None,
    Field(pattern=LANGUAGE_CODE, description='The language code of translated_srt, such as "tr".'),
]
SubtitleFileArg = Annotated[
    Literal["srt", "vtt"],
    Field(description="srt: SubRip, for most players; vtt: WebVTT, for browsers."),
]


class VideoOut(BaseModel):
    video_id: str
    title: str
    channel: str
    channel_id: str
    duration_seconds: float
    url: str


class TrackOut(BaseModel):
    language_code: str
    language: str
    is_generated: bool = Field(description="True for YouTube's automatic speech recognition.")
    is_translatable: bool = Field(description="True when YouTube can translate the track.")


class TracksOut(BaseModel):
    video: VideoOut
    tracks: list[TrackOut]


class TranscriptOut(BaseModel):
    video_id: str
    title: str
    language_code: str
    language: str
    is_generated: bool
    format: FormatName
    content: str
    total_chars: int = Field(description="The length of the whole content.")
    offset: int
    next_offset: int | None = Field(description="Pass it as offset to read on; null at the end.")


class VideoEntryOut(BaseModel):
    video_id: str
    title: str
    duration_seconds: float | None
    channel: str
    channel_id: str
    index: int
    url: str


class VideosOut(BaseModel):
    title: str
    source_id: str = Field(description="The playlist that was listed.")
    kind: CollectionKind
    count: int | None = Field(
        description="How many videos YouTube counts in the list (private ones included)."
    )
    videos: list[VideoEntryOut]


class ResolutionOut(BaseModel):
    resolution: str = Field(description='As YouTube labels it, such as "2160p60 HDR" or "1080p".')
    height: int = Field(description="Lines of the short side; download takes it as resolution.")
    fps: int | None
    hdr: bool
    file_types: list[Container] = Field(description="The video file types with this picture.")


class FormatsOut(BaseModel):
    video: VideoOut
    file_types: list[Container] = Field(description="Every file type the video can become.")
    resolutions: list[ResolutionOut] = Field(description="Pictures of video files, largest first.")


class SavedOut(BaseModel):
    path: str
    video_id: str
    title: str
    language_code: str
    language: str
    format: Literal["srt", "vtt"]
    cues: int = Field(description="How many subtitle cues the file holds.")


class DownloadOut(BaseModel):
    path: str
    size_bytes: int
    video_id: str
    title: str
    container: Container
    embedded_subtitles: list[str]
    sidecars: list[str]
    skipped: bool = Field(description="True when the file was already in the download folder.")


WaitArg = Annotated[
    int,
    Field(
        ge=1,
        le=_MAX_WAIT,
        description=(
            "The most seconds to wait for work; after a timeout of your client, call again "
            "with less."
        ),
    ),
]
WorkIdArg = Annotated[str, Field(description="The work_id of the work you answer.")]


class WorkItem(BaseModel):
    id: int = Field(description="The id of the request item this text translates.")
    text: str = Field(description="The translated text of that item.")


ItemsArg = Annotated[
    list[WorkItem] | None,
    Field(
        description=(
            "The translation: one {id, text} per item of work.request.items, with the same ids "
            "in the same order."
        )
    ),
]
ErrorArg = Annotated[
    str | None,
    Field(description="Instead of items: why you cannot translate this work; it fails the job."),
]


class WorkModel(BaseModel):
    work_id: str
    job_id: str
    video_id: str
    title: str
    cues_done: int = Field(description="Cues of the job translated before this work.")
    cues_total: int = Field(description="Cues of the whole job.")
    rules: str = Field(description="How to translate: the rules every translator of utmax gets.")
    request: dict[str, Any] = Field(
        description=(
            "source_language, target_language, instructions, context_before and context_after "
            "(lines for context only), and items: the {id, text} to translate."
        )
    )


class WorkOut(BaseModel):
    work: WorkModel | None = Field(description="The work to translate, or null when none came.")
    pending: int = Field(description="How many jobs wait for you after this work.")
    note: str | None = None


@dataclass(eq=False)
class Extension:
    """What serves the browser extension: the desk of translation work, the job board and the
    bridge, which is ``None`` when the extension is turned off (``UTMAX_EXTENSION=0``).

    The server starts it when its first session begins and closes it when its last one ends.
    Without a bridge both do nothing, so the server behaves as before for users without the
    extension.
    """

    desk: WorkDesk
    board: JobBoard
    bridge: Bridge | None
    _sessions: int = field(default=0, init=False, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)

    def start(self) -> None:
        """Open the desk, start the job board's threads, then the bridge (a taken port is
        retried)."""
        if self.bridge is None:
            return
        self.desk.open()
        self.board.start()
        self.bridge.start()

    def close(self) -> None:
        """Stop the bridge, end the waiting ``extension_next`` calls, then cancel the jobs that
        are not finished and stop the threads; blocks for a moment. ``start`` works again
        afterwards."""
        if self.bridge is not None:
            self.bridge.close()
        self.desk.close()
        self.board.close()

    def _enter(self) -> None:
        """A session begins: the first one starts the extension."""
        with self._lock:
            self._sessions += 1
            if self._sessions == 1:
                self.start()

    def _leave(self) -> None:
        """A session ends: the last one closes the extension."""
        with self._lock:
            self._sessions -= 1
            if self._sessions == 0:
                self.close()


def build_extension(
    client: Client, config: Config, translator: Callable[[], Translator] | None = None
) -> Extension:
    """What serves the browser extension for ``config``: a bridge on
    ``config.extension_port`` unless it is ``None``, and, with ``config.translator`` set, jobs
    that the server translates with ``translator`` (by default made from ``config``)."""
    desk = WorkDesk()
    server_translate: ServerTranslate | None = None
    if config.translator is not None:
        model = translator or _ServerTranslator(client, config.translator, config.translator_effort)

        def server_translate(source: Transcript, language: str) -> Transcript:
            return translate_on_server(client, model, source, [language])[0]

    board = JobBoard(
        client,
        config.download_dir,
        desk,
        translator_name=config.translator,
        server_translate=server_translate,
    )
    bridge = None if config.extension_port is None else Bridge(board, config.extension_port)
    return Extension(desk, board, bridge)


def build_server(
    client: Client | None = None,
    config: Config | None = None,
    extension: Extension | None = None,
) -> MCPServer:
    """The MCP server with utmax's eight tools, using ``client`` (by default one built from
    ``config``), ``config`` (by default read from the environment) and ``extension`` (by
    default built from both), which starts and stops with each session."""
    settings = config if config is not None else Config.from_env()
    youtube = client if client is not None else Client(proxy=settings.proxy)
    reader = _Reader(youtube)
    translator = (
        None
        if settings.translator is None
        else _ServerTranslator(youtube, settings.translator, settings.translator_effort)
    )
    served = extension if extension is not None else build_extension(youtube, settings, translator)

    @asynccontextmanager
    async def lifespan(_: MCPServer[None]) -> AsyncIterator[None]:
        served._enter()
        try:
            yield
        finally:
            # Closing joins threads: off the event loop, and even when the session is cancelled.
            with anyio.CancelScope(shield=True):
                await anyio.to_thread.run_sync(served._leave)

    server = MCPServer(
        "utmax",
        title="u-transcript max",
        instructions=instructions(settings.translator),
        version=__version__,
        website_url="https://github.com/U-C4N/U-transkript",
        lifespan=lifespan,
    )
    reads = ToolAnnotations(read_only_hint=True, open_world_hint=True)
    writes = ToolAnnotations(
        read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=True
    )

    def tool(annotations: ToolAnnotations) -> Callable[[_F], _F]:
        """Register a tool described by its docstring without the indentation, which Python
        3.11 and 3.12 keep in ``__doc__`` (3.13 removes it)."""

        def register(function: _F) -> _F:
            description = inspect.cleandoc(function.__doc__ or "")
            server.add_tool(function, description=description, annotations=annotations)
            return function

        return register

    @tool(reads)
    def list_tracks(video: VideoArg) -> TracksOut:
        """List the subtitle tracks of a YouTube video: language, written by people or
        generated automatically, and whether YouTube can translate it."""
        with tool_errors():
            tracks = youtube.list_tracks(video)
        return TracksOut(
            video=_video(tracks.video),
            tracks=[
                TrackOut(
                    language_code=track.language_code,
                    language=track.language,
                    is_generated=track.is_generated,
                    is_translatable=track.is_translatable,
                )
                for track in tracks
            ],
        )

    @tool(reads)
    def get_transcript(
        video: VideoArg,
        *,
        languages: LanguagesArg = None,
        format: FormatArg = "txt",
        source: TrackSourceArg = "any",
        offset: OffsetArg = 0,
        max_chars: MaxCharsArg = None,
    ) -> TranscriptOut:
        """Get the transcript (subtitles) of a YouTube video, by default in the spoken language
        with subtitles written by people preferred over automatic ones."""
        with tool_errors():
            transcript = reader.transcript(
                video,
                languages,
                include_manual=source != "generated",
                include_generated=source != "manual",
            )
            return transcript_out(transcript, format, offset, max_chars)

    @tool(reads)
    def list_formats(video: VideoArg) -> FormatsOut:
        """List what a YouTube video can be downloaded as: the file types, and the resolutions
        each video file type offers, largest first."""
        with tool_errors():
            formats = youtube.list_formats(video)
        return formats_out(formats)

    @tool(reads)
    def list_videos(source: CollectionArg, kind: KindArg = None, limit: LimitArg = 50) -> VideosOut:
        """List the videos of a YouTube playlist or channel, in YouTube's order."""
        with tool_errors():
            videos = youtube.list_videos(source, kind=kind, limit=limit)
        return VideosOut(
            title=videos.title,
            source_id=videos.source_id,
            kind=videos.kind,
            count=videos.video_count,
            videos=[
                VideoEntryOut(
                    video_id=entry.video_id,
                    title=entry.title,
                    duration_seconds=entry.duration,
                    channel=entry.channel,
                    channel_id=entry.channel_id,
                    index=entry.index,
                    url=entry.url,
                )
                for entry in videos
            ],
        )

    @tool(writes)
    async def download(
        video: VideoArg,
        *,
        format: ContainerArg = None,
        quality: QualityArg = "best",
        resolution: ResolutionArg = None,
        subtitles: SubtitlesArg = None,
        translated_subtitles: TranslatedArg = None,
        translate_to: TranslateToArg = None,
        subtitle_mode: SubtitleModeArg = "embed",
        overwrite: OverwriteArg = False,
        ctx: Context[Any, Any],
    ) -> DownloadOut:
        """Download a YouTube video (mp4, mkv, webm, mov) or its audio (m4a, mp3) into the
        server's download folder, named after its title, with YouTube's subtitles and/or
        translated ones. A file that is already there is not downloaded again unless
        overwrite."""
        return await download_file(
            youtube,
            settings.download_dir,
            video,
            format=format,
            quality=quality,
            resolution=resolution,
            subtitles=subtitles,
            translated_subtitles=translated_subtitles,
            translate_to=translate_to,
            translator=translator,
            subtitle_mode=subtitle_mode,
            overwrite=overwrite,
            report=ctx.report_progress,
        )

    @tool(writes)
    def save_subtitles(
        video: VideoArg,
        *,
        languages: LanguagesArg = None,
        source: TrackSourceArg = "any",
        translated_srt: TranslatedSrtArg = None,
        translated_language: TranslatedLanguageArg = None,
        translate_to: TranslateOneArg = None,
        format: SubtitleFileArg = "srt",
    ) -> SavedOut:
        """Save a YouTube video's subtitles as a file in the server's download folder: one of
        its tracks, a translation you made (translated_srt and translated_language), or one
        the server makes (translate_to)."""
        with tool_errors():
            return save_subtitle_file(
                reader,
                youtube,
                settings.download_dir,
                video,
                languages=languages,
                source=source,
                translated_srt=translated_srt,
                translated_language=translated_language,
                translate_to=translate_to,
                translator=translator,
                format=format,
            )

    _add_extension_tools(tool, served, settings.translator)
    return server


def _add_extension_tools(
    tool: Callable[[ToolAnnotations], Callable[[Callable[..., Any]], Callable[..., Any]]],
    served: Extension,
    translator_name: str | None,
) -> None:
    """Register ``extension_next`` and ``extension_deliver`` with ``tool``: the assistant's
    side of the browser extension's translations."""
    serves = ToolAnnotations(
        read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=False
    )
    desk = served.desk

    def out(work: Work | None, note: str | None = None) -> WorkOut:
        """``work`` and how many more jobs wait for the assistant."""
        excluding = None if work is None else work.job_id
        pending = served.board.assistant_jobs(excluding=excluding)
        return WorkOut(work=None if work is None else _work(work), pending=pending, note=note)

    @tool(serves)
    async def extension_next(
        wait_seconds: WaitArg = DEFAULT_WAIT, *, ctx: Context[Any, Any]
    ) -> WorkOut:
        """Wait for the next translation work of the utmax browser extension: a batch of
        subtitle lines to translate. Answer it with extension_deliver; when work is null, call
        extension_next again. Call it when the user asks you to serve the utmax extension."""
        _extension_ready(served)
        if translator_name is not None:
            return WorkOut(
                work=None,
                pending=0,
                note=(
                    "This server translates for the extension by itself with "
                    f"{translator_name} (UTMAX_TRANSLATOR), so there is no work for you."
                ),
            )
        started = anyio.current_time()
        while True:
            remaining = wait_seconds - (anyio.current_time() - started)
            if remaining <= 0:
                return out(None, "No work came while this call waited; call extension_next again.")
            # A cancelled call leaves its thread waiting; work it takes is handed out again.
            work = await anyio.to_thread.run_sync(
                desk.take, min(HEARTBEAT, remaining), abandon_on_cancel=True
            )
            if work is not None:
                return out(work)
            waited = min(anyio.current_time() - started, float(wait_seconds))
            try:
                await ctx.report_progress(
                    waited, float(wait_seconds), "waiting for work from the utmax extension"
                )
            except Exception:  # progress is best effort; the wait goes on
                log.debug("could not report the wait for extension work", exc_info=True)

    @tool(serves)
    async def extension_deliver(
        work_id: WorkIdArg, items: ItemsArg = None, error: ErrorArg = None
    ) -> WorkOut:
        """Answer a work of extension_next with its translation (items), or with the reason
        you cannot translate it (error). Returns the next work when one is ready; when work is
        null, call extension_next again."""
        _extension_ready(served)
        if (items is None) == (error is None) or (error is not None and not error.strip()):
            raise ToolError(
                "extension_deliver needs either items (the translation) or error (why you "
                "cannot translate the work), not both and not neither. Suggestion: pass items "
                "with one {id, text} per item of work.request.items."
            )
        try:
            if items is not None:
                desk.answer(work_id, [item.model_dump() for item in items])
            else:
                desk.fail(work_id, (error or "").strip())
        except InvalidResponse as refused:
            raise ToolError(
                f"The answer to work {work_id} cannot be used: {refused.reason}. Suggestion: "
                "send one {id, text} per item, with the same ids in the same order, and no "
                "empty text."
            ) from refused
        except WorkGone as gone:
            raise ToolError(
                f"There is no unanswered work {work_id}: it was answered already, or its job "
                "was cancelled or has ended. Suggestion: call extension_next again for the "
                "next work."
            ) from gone
        work = await anyio.to_thread.run_sync(desk.take, NEXT_WAIT, abandon_on_cancel=True)
        if work is None:
            return out(None, "No more work is ready; call extension_next again.")
        return out(work)


def _extension_ready(extension: Extension) -> None:
    """Raise a tool error unless this process serves the browser extension."""
    bridge = extension.bridge
    if bridge is None:
        raise ToolError(
            "The utmax browser extension is turned off in this server (UTMAX_EXTENSION=0). "
            "Suggestion: remove UTMAX_EXTENSION from the MCP server's environment, or set it "
            "to 1, and restart the server."
        )
    if not bridge.serving:
        port = bridge.port
        raise ToolError(
            f"Another process holds port {port}, so the utmax browser extension talks to that "
            "process and not to this one. Suggestion: serve the extension from the session "
            "whose utmax-mcp started first, or close it (this server takes the port over within "
            "seconds), or give this server another port with UTMAX_EXTENSION_PORT and set the "
            "same port in the extension."
        )


def _work(work: Work) -> WorkModel:
    return WorkModel(
        work_id=work.work_id,
        job_id=work.job_id,
        video_id=work.video_id,
        title=work.title,
        cues_done=work.cues_done,
        cues_total=work.cues_total,
        rules=work.rules,
        request=work.request,
    )


async def download_file(
    client: Client,
    directory: Path,
    video: str,
    *,
    format: Container | None = None,
    quality: Quality = "best",
    resolution: int | None = None,
    subtitles: list[str] | None = None,
    translated_subtitles: list[TranslatedSubtitle] | None = None,
    translate_to: list[str] | None = None,
    translator: Callable[[], Translator] | None = None,
    subtitle_mode: SubtitleMode = "embed",
    overwrite: bool = False,
    report: Callable[[float, float | None, str | None], Coroutine[Any, Any, None]] | None = None,
) -> DownloadOut:
    """Download ``video`` into ``directory`` on a worker thread, unless it is already there
    (``overwrite`` downloads it again).

    Without a ``format`` the file is an mp4, or an mkv when only an mkv holds the largest
    picture (see :func:`best_file_type`); a finished mp4 or mkv of the video counts as there.

    ``translated_subtitles``, and the translations into ``translate_to`` that ``translator``
    makes on the worker, join ``subtitles`` (or replace the spoken-language default when
    ``subtitles`` is ``None``); the first translation is the track shown by default.

    The worker also looks for the file, so a folder that cannot be searched is a tool error
    like any other file system error. ``report`` receives ``(progress, total, message)`` on the
    event loop, like ``Context.report_progress``: one bar for the whole call that only fills
    (see :class:`utmax.mcp.files.Counter`). The download threads only queue their progress and never wait for the
    event loop; a task on the loop sends it in order, and all of it before the call returns.
    When the caller is cancelled, the download stops and keeps its partial files, so the next
    call resumes it.
    """
    with tool_errors():
        video_id = parse_video_id(video)
        translations = [
            Transcript.from_srt(
                item.srt, item.language, video=_bare_video(video_id), translator="assistant"
            )
            for item in translated_subtitles or ()
        ]
    cancel = threading.Event()
    relay = None if report is None else _ProgressRelay(report, cancel)

    def work() -> DownloadOut:
        candidates: tuple[Container, ...] = (format,) if format is not None else ("mp4", "mkv")
        for kind in () if overwrite else candidates:
            existing = existing_download(directory, video_id, kind)
            if existing is not None:
                return DownloadOut(
                    path=str(existing),
                    size_bytes=existing.stat().st_size,
                    video_id=video_id,
                    title=existing.name.removesuffix(f".{kind}").removesuffix(f" [{video_id}]"),
                    container=kind,
                    embedded_subtitles=[],
                    sidecars=[],
                    skipped=True,
                )
        kind = format or best_file_type(client.list_formats(video_id), quality, resolution)
        # The first translation is the track shown by default, where tracks are embedded at all.
        embeds = kind in ("mp4", "mov", "mkv") and subtitle_mode != "sidecar"
        made: list[Transcript] = []
        if translate_to:
            source = client.fetch(video_id, subtitles[:1] if subtitles else None)
            made = translate_on_server(client, translator, source, translate_to)
        every = [*translations, *made]
        chosen: list[str | Transcript] | None = None if subtitles is None else list(subtitles)
        if every:
            chosen = [*(chosen or ()), *every]
        shown = every[0].language_code if every and embeds else None
        directory.mkdir(parents=True, exist_ok=True)
        # The search above already kept a finished download unless overwrite was asked for.
        # What is left in the way is a subtitle file of an earlier download (or the file to
        # replace), which this download replaces.
        result = client.download(
            video_id,
            directory,
            format=kind,
            quality=quality,
            resolution=resolution,
            subtitles=chosen,
            subtitle_mode=subtitle_mode,
            default_subtitle=shown,
            overwrite=True,
            progress=_ignore if relay is None else relay.forward,
            cancel=cancel,
        )
        return DownloadOut(
            path=str(result.path),
            size_bytes=result.size_bytes,
            video_id=result.video.video_id,
            title=result.video.title,
            container=result.container,
            embedded_subtitles=list(result.embedded_subtitles),
            sidecars=[str(path) for path in result.sidecars],
            skipped=False,
        )

    outcome: list[DownloadOut | Exception] = []

    def attempt() -> None:
        try:
            outcome.append(work())
        except Exception as error:  # raised on the event loop once the progress is sent
            outcome.append(error)

    try:
        async with anyio.create_task_group() as group:
            if relay is not None:
                group.start_soon(relay.deliver)
            try:
                await anyio.to_thread.run_sync(attempt, abandon_on_cancel=True)
            finally:
                if relay is not None:
                    relay.finish()
    except anyio.get_cancelled_exc_class():
        cancel.set()
        raise
    result = outcome[0]
    if isinstance(result, Exception):
        with tool_errors():
            raise result
    return result


def translate_on_server(
    client: Client,
    translator: Callable[[], Translator] | None,
    source: Transcript,
    languages: Sequence[str],
) -> list[Transcript]:
    """``source`` translated into every one of ``languages`` at the same time, in order.

    Raises:
        InvalidOption: the server has no translator (``UTMAX_TRANSLATOR`` is not set).
    """
    if translator is None:
        raise InvalidOption(
            "This server has no translator, so it cannot translate subtitles itself.",
            suggestion=(
                "Translate the subtitles yourself and pass translated_subtitles or "
                "translated_srt, or set UTMAX_TRANSLATOR (such as gemini=gemini-3.8-flash) "
                "in the MCP server's environment."
            ),
        )
    model = translator()
    with ThreadPoolExecutor(max_workers=min(_TRANSLATION_THREADS, len(languages))) as pool:
        return list(pool.map(lambda code: client.translate(source, code, model=model), languages))


class _ServerTranslator:
    """The translator of ``UTMAX_TRANSLATOR``, created on first use and then kept."""

    def __init__(self, client: Client, model: str, effort: str | None) -> None:
        self._client = client
        self._model = model
        self._effort = effort
        self._translator: Translator | None = None
        self._lock = threading.Lock()

    def __call__(self) -> Translator:
        with self._lock:
            if self._translator is None:
                options = {} if self._effort is None else {"effort": self._effort}
                try:
                    self._translator = self._client.translator(self._model, **options)
                except ProviderNotInstalled as error:
                    error.suggestion = (
                        "Start the MCP server with that extra, such as: uvx --from "
                        f'"u-transcript-max[mcp,{error.extra}]@latest" utmax-mcp'
                    )
                    raise
                except ProviderAuthError as error:
                    error.suggestion += " For this server, set it in the MCP server's environment."
                    raise
            return self._translator


def _ignore(update: Progress) -> None:
    """The progress callback of a call nobody follows."""


class _ProgressRelay:
    """Carries download progress from the download threads to the event loop.

    The threads only count and queue it (:meth:`forward`) and never wait for the loop.
    :meth:`deliver`, a task on the loop, sends the queue in order until :meth:`finish` has been
    called and everything is sent.
    """

    def __init__(
        self,
        report: Callable[[float, float | None, str | None], Coroutine[Any, Any, None]],
        cancel: threading.Event,
    ) -> None:
        self._report = report
        self._cancel = cancel
        self._counter = Counter()
        self._pending: queue.SimpleQueue[tuple[float, float | None, str]] = queue.SimpleQueue()
        self._finished = anyio.Event()
        self._failed = False

    def forward(self, update: Progress) -> None:
        """Runs on a download thread: count ``update`` and queue it."""
        if self._cancel.is_set():  # nobody is listening any more
            return
        counted = self._counter.count(update)
        if counted is not None:
            self._pending.put((*counted, progress_message(update)))

    def finish(self) -> None:
        """The download has ended: :meth:`deliver` returns once the queue is empty."""
        self._finished.set()

    async def deliver(self) -> None:
        while not self._finished.is_set():
            await self._send_queued()
            with anyio.move_on_after(PROGRESS_POLL):
                await self._finished.wait()
        await self._send_queued()  # what the download queued before it ended

    async def _send_queued(self) -> None:
        while True:
            try:
                progress, total, message = self._pending.get_nowait()
            except queue.Empty:
                return
            try:
                await self._report(progress, total, message)
            except Exception:  # progress is best effort; it must never stop a download
                # The first failure of a download is a warning, so that progress which never
                # gets through shows in the log; the rest is debugging.
                level = logging.DEBUG if self._failed else logging.WARNING
                self._failed = True
                log.log(level, "could not report download progress", exc_info=True)


@contextmanager
def tool_errors() -> Iterator[None]:
    """Turn utmax errors (and file system errors) into tool errors the model can read."""
    try:
        yield
    except UTMaxError as error:
        raise ToolError(f"{error} Suggestion: {error.suggestion}") from error
    except OSError as error:
        raise ToolError(f"{error} Suggestion: {FOLDER_SUGGESTION}") from error


def transcript_out(
    transcript: Transcript, format: FormatName, offset: int, max_chars: int | None
) -> TranscriptOut:
    """The tool output for ``transcript``: its text in ``format``, from ``offset`` on and cut
    after ``max_chars`` characters at a line or word end."""
    text = transcript.to(format)
    content, next_offset = _page(text, offset, max_chars)
    return TranscriptOut(
        video_id=transcript.video.video_id,
        title=transcript.video.title,
        language_code=transcript.language_code,
        language=transcript.language,
        is_generated=transcript.is_generated,
        format=format,
        content=content,
        total_chars=len(text),
        offset=offset,
        next_offset=next_offset,
    )


def best_file_type(formats: FormatList, quality: Quality, resolution: int | None) -> Container:
    """``"mkv"`` when an mkv holds a larger picture (or a higher frame rate) than an mp4 under
    these limits, which happens when YouTube offers the video's largest size only as VP9;
    otherwise ``"mp4"``, which more players take."""
    in_mp4 = pick_video(formats, container="mp4", quality=quality, resolution=resolution)
    in_mkv = pick_video(formats, container="mkv", quality=quality, resolution=resolution)
    if in_mkv is None:
        return "mp4"
    if in_mp4 is None:
        return "mkv"
    larger = (_short_side(in_mkv), in_mkv.fps or 0) > (_short_side(in_mp4), in_mp4.fps or 0)
    return "mkv" if larger else "mp4"


def formats_out(formats: FormatList) -> FormatsOut:
    """The ``list_formats`` output: the file types ``formats`` allow and, for each height, the
    picture ``download(resolution=height)`` takes for each video file type.

    A video file type also needs audio it can hold (AAC for mp4 and mov, Opus or AAC for mkv,
    Opus for webm), so a video without it does not offer that type.
    """
    order: tuple[Container, ...] = ("mp4", "mov", "m4a", "mp3", "mkv", "webm")
    sound = {kind for fmt in formats if fmt.kind == "audio" for kind in file_types(fmt)}
    videos = [fmt for fmt in formats if fmt.kind == "video" and file_types(fmt)]
    heights = sorted({_short_side(fmt) for fmt in videos} - {0}, reverse=True)
    pictures: dict[tuple[int, int | None, bool], list[Container]] = {}
    for height in heights:
        for kind in _VIDEO_FILE_TYPES:
            if kind not in sound:
                continue
            picked = pick_video(videos, container=kind, resolution=height)
            if picked is not None and _short_side(picked) == height:
                pictures.setdefault((height, picked.fps, picked.hdr), []).append(kind)
    resolutions = [
        ResolutionOut(
            resolution=_resolution_label(side, fps, hdr),
            height=side,
            fps=fps,
            hdr=hdr,
            file_types=kinds,
        )
        for (side, fps, hdr), kinds in pictures.items()
    ]
    held = {kind for resolution in resolutions for kind in resolution.file_types}
    held |= sound & {"m4a", "mp3"}
    return FormatsOut(
        video=_video(formats.video),
        file_types=[kind for kind in order if kind in held],
        resolutions=resolutions,
    )


def save_subtitle_file(
    reader: _Reader,
    client: Client,
    directory: Path,
    video: str,
    *,
    languages: list[str] | None = None,
    source: Literal["any", "manual", "generated"] = "any",
    translated_srt: str | None = None,
    translated_language: str | None = None,
    translate_to: str | None = None,
    translator: Callable[[], Translator] | None = None,
    format: Literal["srt", "vtt"] = "srt",
) -> SavedOut:
    """Write a track of ``video``, ``translated_srt``, or the track translated into
    ``translate_to`` by ``translator``, to ``directory`` as
    ``"{title} [{video_id}].{language}.{format}"``."""
    if translated_srt is not None and translate_to is not None:
        raise InvalidOption(
            "translated_srt is a translation already; translate_to asks the server for one.",
            suggestion="Pass translated_srt or translate_to, not both.",
        )
    if translated_srt is not None:
        if not translated_language:
            raise InvalidOption(
                "A translation needs its language code.",
                suggestion='Pass translated_language, such as "tr", with translated_srt.',
            )
        transcript = Transcript.from_srt(
            translated_srt,
            translated_language,
            video=client.video_info(video),
            translator="assistant",
        )
    else:
        transcript = reader.transcript(
            video,
            languages,
            include_manual=source != "generated",
            include_generated=source != "manual",
        )
        if translate_to is not None:
            (transcript,) = translate_on_server(client, translator, transcript, [translate_to])
    path = write_subtitles(directory, transcript, format)
    return SavedOut(
        path=str(path),
        video_id=transcript.video.video_id,
        title=transcript.video.title,
        language_code=transcript.language_code,
        language=transcript.language,
        format=format,
        cues=len(transcript),
    )


def run() -> None:
    """Serve the tools over stdio (the ``utmax-mcp`` command); logs go to stderr."""
    if isinstance(sys.stderr, io.TextIOWrapper):
        sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
    logging.basicConfig(
        level=logging.INFO,
        stream=sys.stderr,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    try:
        config = Config.from_env()
        client = Client(proxy=config.proxy)
    except UTMaxError as error:
        raise SystemExit(f"utmax-mcp: {error} Suggestion: {error.suggestion}") from error
    build_server(client, config).run("stdio")


def _page(text: str, offset: int, max_chars: int | None) -> tuple[str, int | None]:
    if max_chars is None or offset + max_chars >= len(text):
        return text[offset:], None
    end = offset + max_chars
    cut = max(text.rfind("\n", offset, end), text.rfind(" ", offset, end))
    if cut > offset:
        end = cut + 1
    return text[offset:end], end


def _bare_video(video_id: str) -> VideoInfo:
    """A video known only by its ID: enough for subtitles the download attaches to it."""
    return VideoInfo(video_id, "", "", "", 0.0, False)


def _short_side(fmt: Format) -> int:
    return min((n for n in (fmt.width, fmt.height) if n), default=0)


def _resolution_label(side: int, fps: int | None, hdr: bool) -> str:
    """``"2160p60 HDR"``, ``"1080p"``: YouTube names the frame rate only above 30."""
    rate = f"{fps}" if fps and fps > 30 else ""
    return f"{side}p{rate}{' HDR' if hdr else ''}"


def _video(info: VideoInfo) -> VideoOut:
    return VideoOut(
        video_id=info.video_id,
        title=info.title,
        channel=info.channel,
        channel_id=info.channel_id,
        duration_seconds=info.duration,
        url=info.url,
    )


_MEMORY_SIZE = 8
_T = TypeVar("_T")


class _Memory(Generic[_T]):
    """The values used most recently, by key; safe to share between threads."""

    def __init__(self, size: int) -> None:
        self._size = size
        self._values: OrderedDict[Hashable, _T] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: Hashable) -> _T | None:
        """The value remembered for ``key``, which counts as used, or ``None``."""
        with self._lock:
            value = self._values.get(key)
            if value is not None:
                self._values.move_to_end(key)
            return value

    def put(self, key: Hashable, value: _T) -> None:
        """Remember ``value`` for ``key``; when full, forget the value used longest ago."""
        with self._lock:
            self._values[key] = value
            self._values.move_to_end(key)
            while len(self._values) > self._size:
                self._values.popitem(last=False)


class _Reader:
    """Fetches transcripts for the tools, remembering the latest ones.

    A tool call keeps no state, so a long transcript is read in parts, one call per part. The
    reader keeps the transcripts those calls share, so that a part costs no request.
    """

    def __init__(self, client: Client) -> None:
        self._client = client
        self._transcripts = _Memory[Transcript](_MEMORY_SIZE)

    def transcript(
        self,
        video: str,
        languages: list[str] | None,
        *,
        include_manual: bool = True,
        include_generated: bool = True,
    ) -> Transcript:
        """The transcript of ``video``, fetched unless it was fetched lately."""
        video_id = parse_video_id(video)
        wanted = None if languages is None else tuple(languages)
        key = (video_id, wanted, include_manual, include_generated)
        transcript = self._transcripts.get(key)
        if transcript is None:
            transcript = self._client.fetch(
                video_id,
                languages,
                include_manual=include_manual,
                include_generated=include_generated,
            )
            self._transcripts.put(key, transcript)
        return transcript
