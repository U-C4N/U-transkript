"""The extension's two tools, extension_next and extension_deliver, and the bridge's life inside
the MCP server: a real loopback bridge on a free port, an in-memory MCP client, a faked
YouTube."""

from __future__ import annotations

import http.client
import itertools
import json
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import anyio
import anyio.to_thread
import pytest
from mcp import Client as MCPClient
from mcp.types import CallToolResult

from tests.helpers.downloads import FakeYouTube, read_movie
from tests.helpers.fake_translator import FakeTranslator
from tests.helpers.fake_transport import json_response
from tests.helpers.youtube import VIDEO_ID, json3_payload
from utmax import Client
from utmax.core.media.progressive import Track
from utmax.mcp import server as mcp_server
from utmax.mcp.bridge import Bridge
from utmax.mcp.config import Config
from utmax.mcp.server import Extension, build_extension, build_server
from utmax.transport import HttpRequest, HttpResponse

MODEL = "gemini=gemini-3.8-flash"
FINAL = ("done", "failed", "cancelled")


class LongCaptions(FakeYouTube):
    """A fake YouTube whose English track has ``cues`` cues, enough for two batches of the
    assistant; they all fall within the four seconds of the fake video."""

    def __init__(self, cues: int = 150) -> None:
        super().__init__()
        self.payload = json3_payload(*((i * 25, 20, f"Line {i}") for i in range(cues)))

    def send(self, request: HttpRequest) -> HttpResponse:
        if "lang=en&fmt=json3" in request.url:
            return json_response(self.payload)
        return super().send(request)


class Stub:
    """A job board that answers only the status, for a bridge that holds a port."""

    def status(self) -> dict[str, Any]:
        return {"name": "utmax"}

    def video(self, video: str) -> dict[str, Any]:
        raise AssertionError("not asked")

    def add(self, request: Any) -> dict[str, Any]:
        raise AssertionError("not asked")

    def cancel(self, job_id: str) -> dict[str, Any]:
        raise AssertionError("not asked")

    def subtitles(self, video: str) -> dict[str, Any]:
        raise AssertionError("not asked")

    def translations(self, video: str) -> dict[str, Any]:
        raise AssertionError("not asked")


@pytest.fixture
def extensions() -> Iterator[list[Extension]]:
    made: list[Extension] = []
    yield made
    for extension in made:  # a failed test still frees its port and threads
        extension.close()


def serve(
    extensions: list[Extension], client: Client, folder: Path, **settings: Any
) -> tuple[Any, Extension]:
    """A server with a bridge on a free port, and its extension."""
    config = Config(download_dir=folder, extension_port=0, **settings)
    extension = build_extension(client, config)
    extensions.append(extension)
    return build_server(client, config, extension), extension


def request(port: int, method: str, path: str, body: Any = None) -> tuple[int, Any]:
    """A request to the bridge as the extension makes it; the status and the parsed body."""
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    headers = {"X-Utmax-Extension": "1"}
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    try:
        connection.request(method, path, body=data, headers=headers)
        response = connection.getresponse()
        return response.status, json.loads(response.read().decode("utf-8"))
    finally:
        connection.close()


async def bridge(extension: Extension, method: str, path: str, body: Any = None) -> Any:
    """The answer of the server's bridge, asked on a worker thread."""
    assert extension.bridge is not None
    port = extension.bridge.port
    status, answer = await anyio.to_thread.run_sync(lambda: request(port, method, path, body))
    assert status in (200, 201), answer
    return answer


async def wait_for_job(extension: Extension, job_id: str) -> dict[str, Any]:
    """The job once it is finished, read through the bridge."""
    with anyio.fail_after(20):
        while True:
            status = await bridge(extension, "GET", "/v1/status")
            (job,) = [job for job in status["jobs"] if job["id"] == job_id]
            if job["state"] in FINAL:
                return job
            await anyio.sleep(0.01)


def output(result: CallToolResult) -> dict[str, Any]:
    assert result.is_error is False, result.content
    assert result.structured_content is not None
    return result.structured_content


def error_text(result: CallToolResult) -> str:
    assert result.is_error is True, result.structured_content
    return " ".join(block.text for block in result.content if block.type == "text")


def upper(work: dict[str, Any]) -> list[dict[str, Any]]:
    return [{"id": item["id"], "text": item["text"].upper()} for item in work["request"]["items"]]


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


TRANSLATED = {"video": VIDEO_ID, "output": "mp4", "subtitles": "translated", "language": "tr"}


def test_the_tools_are_listed(extensions: list[Extension], tmp_path: Path) -> None:
    server, _ = serve(extensions, Client(transport=FakeYouTube()), tmp_path)

    async def main() -> dict[str, Any]:
        async with MCPClient(server, raise_exceptions=True) as client:
            return {tool.name: tool for tool in (await client.list_tools()).tools}

    offered = anyio.run(main)

    assert list(offered) == [
        "list_tracks",
        "get_transcript",
        "list_formats",
        "list_videos",
        "download",
        "save_subtitles",
        "extension_next",
        "extension_deliver",
    ]
    wait = offered["extension_next"].input_schema["properties"]["wait_seconds"]
    assert (wait["minimum"], wait["maximum"], wait["default"]) == (1, 3600, 1500)
    deliver = offered["extension_deliver"].input_schema
    assert deliver["required"] == ["work_id"]
    assert list(deliver["properties"]) == ["work_id", "items", "error"]
    assert all(offered[name].output_schema for name in ("extension_next", "extension_deliver"))
    assert all(offered[name].description for name in ("extension_next", "extension_deliver"))


def test_without_the_bridge_the_tools_say_so(tmp_path: Path) -> None:
    server = build_server(Client(transport=FakeYouTube()), Config(download_dir=tmp_path))

    async def main() -> list[CallToolResult]:
        async with MCPClient(server, raise_exceptions=True) as client:
            return [
                await client.call_tool("extension_next", {"wait_seconds": 1}),
                await client.call_tool(
                    "extension_deliver", {"work_id": "w", "items": [{"id": 0, "text": "x"}]}
                ),
            ]

    for result in anyio.run(main):
        text = error_text(result)
        assert "UTMAX_EXTENSION" in text
        assert "UTMAX_EXTENSION_PORT" not in text


def test_a_port_held_by_another_bridge_is_reported(
    extensions: list[Extension], tmp_path: Path
) -> None:
    holder = Bridge(Stub(), 0)
    holder.start()
    try:
        port = holder.port
        config = Config(download_dir=tmp_path, extension_port=port)
        extension = build_extension(Client(transport=FakeYouTube()), config)
        extensions.append(extension)
        server = build_server(Client(transport=FakeYouTube()), config, extension)

        async def main() -> list[CallToolResult]:
            async with MCPClient(server, raise_exceptions=True) as client:
                return [
                    await client.call_tool("extension_next", {"wait_seconds": 1}),
                    await client.call_tool("extension_deliver", {"work_id": "w", "error": "no"}),
                ]

        results = anyio.run(main)
    finally:
        holder.close()

    for result in results:
        text = error_text(result)
        assert str(port) in text
        assert "UTMAX_EXTENSION_PORT" in text


def test_with_a_server_translator_extension_next_returns_at_once(
    extensions: list[Extension], tmp_path: Path
) -> None:
    server, _ = serve(extensions, Client(transport=FakeYouTube()), tmp_path, translator=MODEL)

    async def main() -> dict[str, Any]:
        async with MCPClient(server, raise_exceptions=True) as client:
            with anyio.fail_after(5):
                return output(await client.call_tool("extension_next", {}))

    started = time.monotonic()
    result = anyio.run(main)

    assert time.monotonic() - started < 5
    assert result["work"] is None
    assert result["pending"] == 0
    assert "UTMAX_TRANSLATOR" in result["note"]


def test_extension_next_returns_none_after_the_wait_and_reports_progress(
    extensions: list[Extension], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(mcp_server, "HEARTBEAT", 0.05)
    server, _ = serve(extensions, Client(transport=FakeYouTube()), tmp_path)
    reported: list[tuple[float, float | None, str | None]] = []

    async def on_progress(progress: float, total: float | None, message: str | None) -> None:
        reported.append((progress, total, message))

    async def main() -> dict[str, Any]:
        async with MCPClient(server, raise_exceptions=True) as client:
            result = await client.call_tool(
                "extension_next", {"wait_seconds": 1}, progress_callback=on_progress
            )
            return output(result)

    started = time.monotonic()
    result = anyio.run(main)

    assert time.monotonic() - started >= 1
    assert result["work"] is None
    assert result["pending"] == 0
    assert "extension_next" in result["note"]
    assert reported
    progress = [value for value, _, _ in reported]
    assert all(later > earlier for earlier, later in itertools.pairwise(progress))
    assert all(total == 1 for _, total, _ in reported)
    assert all(message for _, _, message in reported)


def test_a_click_in_the_extension_ends_as_a_file_with_both_tracks(
    extensions: list[Extension], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(mcp_server, "NEXT_WAIT", 1.0)
    server, extension = serve(extensions, Client(transport=LongCaptions(150)), tmp_path)

    async def main() -> tuple[
        list[dict[str, Any]], dict[str, Any], dict[str, Any], list[dict[str, Any]]
    ]:
        async with MCPClient(server, raise_exceptions=True) as client:
            job = await bridge(extension, "POST", "/v1/jobs", TRANSLATED)
            work = output(await client.call_tool("extension_next", {"wait_seconds": 10}))["work"]
            handed = []
            shown = []
            while work is not None:
                handed.append(work)
                answer = {"work_id": work["work_id"], "items": upper(work)}
                work = output(await client.call_tool("extension_deliver", answer))["work"]
                shown.append(await bridge(extension, "GET", f"/v1/videos/{VIDEO_ID}/subtitles"))
            done = await wait_for_job(extension, job["id"])
            status = await bridge(extension, "GET", "/v1/status")
            shown.append(await bridge(extension, "GET", f"/v1/videos/{VIDEO_ID}/subtitles"))
            return handed, done, status, shown

    handed, done, status, shown = anyio.run(main)

    # The player had the first batch's lines while the second was out, then all of them.
    half, whole = shown[0], shown[-1]
    assert (half["job_id"], half["language"]) == (done["id"], "tr")
    assert (half["complete"], half["pending"]) == (False, True)
    assert [cue["text"] for cue in half["cues"]] == [
        item["text"].upper() for item in handed[0]["request"]["items"]
    ]
    assert (whole["complete"], whole["pending"]) == (True, False)
    assert [cue["text"] for cue in whole["cues"]] == [f"LINE {i}" for i in range(150)]
    assert len(handed) == 2  # the second batch came back from extension_deliver
    first = handed[0]
    assert first["request"]["target_language"] == {"code": "tr", "name": "Turkish"}
    assert (first["video_id"], first["cues_done"], first["cues_total"]) == (VIDEO_ID, 0, 150)
    assert first["rules"]
    assert handed[1]["cues_done"] == len(first["request"]["items"])
    assert done["state"] == "done", done
    assert status["translation"]["assistant_listening"] is True
    path = Path(done["path"])
    english, turkish = subtitle_tracks(path)
    assert [english.extended_language, turkish.extended_language] == ["en", "tr"]
    assert turkish.flags & 1
    assert not english.flags & 1
    assert texts(path, turkish) == [f"LINE {i}" for i in range(150)]


def test_pending_counts_the_jobs_that_wait_for_the_assistant(
    extensions: list[Extension], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(mcp_server, "NEXT_WAIT", 5.0)
    server, extension = serve(extensions, Client(transport=FakeYouTube()), tmp_path)

    async def main() -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
        async with MCPClient(server, raise_exceptions=True) as client:
            jobs = [
                await bridge(extension, "POST", "/v1/jobs", {**TRANSLATED, "language": code})
                for code in ("tr", "fr", "it")
            ]
            with anyio.fail_after(10):
                while extension.board.assistant_jobs() < 3:
                    await anyio.sleep(0.01)
            first = output(await client.call_tool("extension_next", {"wait_seconds": 10}))
            work = first["work"]
            second = output(
                await client.call_tool(
                    "extension_deliver", {"work_id": work["work_id"], "items": upper(work)}
                )
            )
            for job in jobs:
                await bridge(extension, "POST", f"/v1/jobs/{job['id']}/cancel", {})
            empty = output(await client.call_tool("extension_next", {"wait_seconds": 1}))
            return first, second, empty

    first, second, empty = anyio.run(main)

    assert first["work"]["request"]["target_language"]["code"] == "tr"
    assert first["pending"] == 2
    assert second["work"]["request"]["target_language"]["code"] == "fr"
    assert second["pending"] == 1
    assert (empty["work"], empty["pending"]) == (None, 0)


def test_a_job_from_the_bridge_is_translated_by_utmax_translator(
    extensions: list[Extension], tmp_path: Path
) -> None:
    client = Client(transport=FakeYouTube())
    made: list[FakeTranslator] = []

    def shouting(request: dict[str, Any]) -> str:
        items = [{"id": item["id"], "text": item["text"].upper()} for item in request["items"]]
        return json.dumps({"items": items})

    def translator() -> FakeTranslator:
        made.append(FakeTranslator(shouting, name=MODEL))
        return made[-1]

    config = Config(download_dir=tmp_path, extension_port=0, translator=MODEL)
    extension = build_extension(client, config, translator)
    extensions.append(extension)
    server = build_server(client, config, extension)
    subtitles = {**TRANSLATED, "output": "subtitles"}

    async def main() -> tuple[dict[str, Any], dict[str, Any]]:
        async with MCPClient(server, raise_exceptions=True):
            job = await bridge(extension, "POST", "/v1/jobs", subtitles)
            return await wait_for_job(extension, job["id"]), await bridge(
                extension, "GET", "/v1/status"
            )

    done, status = anyio.run(main)

    assert done["state"] == "done", done
    assert made
    assert made[0].requests
    text = Path(done["path"]).read_text(encoding="utf-8")
    assert "WE'RE NO STRANGERS TO LOVE" in text
    assert status["translation"]["mode"] == "server"
    assert status["translation"]["model"] == MODEL
    assert extension.desk.take(0.05) is None


def test_a_wrong_answer_is_a_tool_error_and_can_be_corrected(
    extensions: list[Extension], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(mcp_server, "NEXT_WAIT", 0.05)
    server, extension = serve(extensions, Client(transport=FakeYouTube()), tmp_path)

    async def main() -> tuple[str, dict[str, Any], dict[str, Any], dict[str, Any]]:
        async with MCPClient(server, raise_exceptions=True) as client:
            job = await bridge(extension, "POST", "/v1/jobs", TRANSLATED)
            work = output(await client.call_tool("extension_next", {"wait_seconds": 10}))["work"]
            wrong = upper(work)[1:] or [{"id": 999, "text": "X"}]
            refused = await client.call_tool(
                "extension_deliver", {"work_id": work["work_id"], "items": wrong}
            )
            again = output(await client.call_tool("extension_next", {"wait_seconds": 10}))
            accepted = output(
                await client.call_tool(
                    "extension_deliver", {"work_id": work["work_id"], "items": upper(work)}
                )
            )
            return error_text(refused), again, accepted, await wait_for_job(extension, job["id"])

    refused, again, accepted, done = anyio.run(main)

    assert "wrong ids" in refused
    assert "send one {id, text} per item, with the same ids in the same order" in refused
    assert again["work"] is not None
    assert accepted["work"] is None
    assert done["state"] == "done", done


def test_deliver_needs_items_or_error(extensions: list[Extension], tmp_path: Path) -> None:
    server, _ = serve(extensions, Client(transport=FakeYouTube()), tmp_path)

    async def main() -> list[CallToolResult]:
        async with MCPClient(server, raise_exceptions=True) as client:
            return [
                await client.call_tool("extension_deliver", {"work_id": "w"}),
                await client.call_tool(
                    "extension_deliver",
                    {"work_id": "w", "items": [{"id": 0, "text": "x"}], "error": "no"},
                ),
                await client.call_tool("extension_deliver", {"work_id": "w", "error": "  "}),
            ]

    for result in anyio.run(main):
        text = error_text(result)
        assert "items" in text
        assert "error" in text


def test_a_cancelled_wait_loses_no_work(extensions: list[Extension], tmp_path: Path) -> None:
    server, extension = serve(extensions, Client(transport=FakeYouTube()), tmp_path)

    async def main() -> tuple[dict[str, Any], dict[str, Any]]:
        async with MCPClient(server, raise_exceptions=True) as client:
            async with anyio.create_task_group() as group:
                group.start_soon(client.call_tool, "extension_next", {"wait_seconds": 30})
                with anyio.fail_after(5):
                    while not extension.desk.listening():
                        await anyio.sleep(0.01)
                group.cancel_scope.cancel()
            job = await bridge(extension, "POST", "/v1/jobs", TRANSLATED)
            result = output(await client.call_tool("extension_next", {"wait_seconds": 10}))
            await bridge(extension, "POST", f"/v1/jobs/{job['id']}/cancel", {})
            return job, result

    job, result = anyio.run(main)

    assert result["work"] is not None
    assert result["work"]["job_id"] == job["id"]


def test_deliver_error_fails_the_job_with_the_text(
    extensions: list[Extension], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(mcp_server, "NEXT_WAIT", 0.05)
    server, extension = serve(extensions, Client(transport=FakeYouTube()), tmp_path)
    reason = "These lines are in a language I cannot read."

    async def main() -> tuple[dict[str, Any], dict[str, Any]]:
        async with MCPClient(server, raise_exceptions=True) as client:
            job = await bridge(extension, "POST", "/v1/jobs", TRANSLATED)
            work = output(await client.call_tool("extension_next", {"wait_seconds": 10}))["work"]
            answer = output(
                await client.call_tool(
                    "extension_deliver", {"work_id": work["work_id"], "error": reason}
                )
            )
            return answer, await wait_for_job(extension, job["id"])

    answer, done = anyio.run(main)

    assert answer["work"] is None
    assert done["state"] == "failed", done
    assert reason in done["error"]["message"]


def test_a_refused_first_batch_fails_the_job_and_hands_out_none_of_its_later_batches(
    extensions: list[Extension], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(mcp_server, "NEXT_WAIT", 0.5)
    server, extension = serve(extensions, Client(transport=LongCaptions(250)), tmp_path)
    reason = "These lines are in a language I cannot read."

    async def main() -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
        async with MCPClient(server, raise_exceptions=True) as client:
            job = await bridge(extension, "POST", "/v1/jobs", TRANSLATED)
            work = output(await client.call_tool("extension_next", {"wait_seconds": 10}))["work"]
            answer = output(
                await client.call_tool(
                    "extension_deliver", {"work_id": work["work_id"], "error": reason}
                )
            )
            done = await wait_for_job(extension, job["id"])
            later = output(await client.call_tool("extension_next", {"wait_seconds": 1}))
            return work, answer, done, later

    work, answer, done, later = anyio.run(main)

    # 250 cues are three batches; the first one was refused.
    assert [item["id"] for item in work["request"]["items"]] == list(range(100))
    assert answer["work"] is None
    assert done["state"] == "failed", done
    assert reason in done["error"]["message"]
    assert later["work"] is None
    assert extension.desk.take(0.05) is None


def test_unknown_work_is_a_tool_error_that_says_to_call_extension_next(
    extensions: list[Extension], tmp_path: Path
) -> None:
    server, _ = serve(extensions, Client(transport=FakeYouTube()), tmp_path)

    async def main() -> list[CallToolResult]:
        async with MCPClient(server, raise_exceptions=True) as client:
            return [
                await client.call_tool(
                    "extension_deliver", {"work_id": "nope", "items": [{"id": 0, "text": "x"}]}
                ),
                await client.call_tool("extension_deliver", {"work_id": "nope", "error": "no"}),
            ]

    for result in anyio.run(main):
        text = error_text(result)
        assert "nope" in text
        assert "extension_next" in text


def test_the_instructions_describe_the_extension(tmp_path: Path) -> None:
    assert mcp_server.EXTENSION_INSTRUCTIONS == (
        "The utmax browser extension sends its translation work to you. When the user asks you "
        "to serve (or listen to) the utmax extension, call extension_next. When it returns work, "
        "translate the text of every item in work.request into its target_language as "
        "work.rules say, and answer with extension_deliver(work_id, items): one {id, text} per "
        "item, with the same ids in the same order. extension_deliver returns the next work; "
        "when it returns none, call extension_next again. When a call fails with a timeout, "
        "call it again with a smaller wait_seconds. Go on until the user tells you to stop, "
        "without reporting after every batch."
    )
    assert mcp_server.EXTENSION_SERVER_INSTRUCTIONS == (
        "This server also translates for the utmax browser extension by itself, so you do not "
        "need extension_next or extension_deliver."
    )
    plain = mcp_server.instructions(None)
    assert plain == f"{mcp_server.INSTRUCTIONS} {mcp_server.EXTENSION_INSTRUCTIONS}"
    told = mcp_server.instructions(MODEL)
    assert told.startswith(mcp_server.INSTRUCTIONS)
    assert f"translates subtitles itself with {MODEL}" in told
    assert told.endswith(f" {mcp_server.EXTENSION_SERVER_INSTRUCTIONS}")
    assert mcp_server.EXTENSION_INSTRUCTIONS not in told
    client = Client(transport=FakeYouTube())
    assert build_server(client, Config(download_dir=tmp_path)).instructions == plain
    with_model = Config(download_dir=tmp_path, translator=MODEL)
    assert build_server(client, with_model).instructions == told


def test_the_bridge_lives_as_long_as_the_session(
    extensions: list[Extension], tmp_path: Path
) -> None:
    server, extension = serve(extensions, Client(transport=FakeYouTube()), tmp_path)
    assert extension.bridge is not None
    assert not extension.bridge.serving

    async def main() -> tuple[int, dict[str, Any]]:
        async with MCPClient(server, raise_exceptions=True) as client:
            await client.list_tools()
            assert extension.bridge is not None
            return extension.bridge.port, await bridge(extension, "GET", "/v1/status")

    port, status = anyio.run(main)

    assert port != 0
    assert status["name"] == "utmax"
    assert status["protocol"] == 1
    assert status["download_dir"] == str(tmp_path)
    assert not extension.bridge.serving
    with pytest.raises(ConnectionRefusedError):
        request(port, "GET", "/v1/status")


def test_the_bridge_serves_until_the_last_session_ends(
    extensions: list[Extension], tmp_path: Path
) -> None:
    server, extension = serve(extensions, Client(transport=FakeYouTube()), tmp_path)
    assert extension.bridge is not None
    served = extension.bridge

    async def main() -> tuple[bool, bool, bool]:
        async with MCPClient(server, raise_exceptions=True) as first:
            await first.list_tools()
            async with MCPClient(server, raise_exceptions=True) as second:
                await second.list_tools()
                both = served.serving
            after_second = served.serving
            status = await bridge(extension, "GET", "/v1/status")
            assert status["name"] == "utmax"
        return both, after_second, served.serving

    both, after_second, after_first = anyio.run(main)

    assert (both, after_second, after_first) == (True, True, False)


def test_ending_the_session_ends_a_waiting_extension_next_at_once(
    extensions: list[Extension], tmp_path: Path
) -> None:
    server, extension = serve(extensions, Client(transport=FakeYouTube()), tmp_path)

    async def main() -> None:
        async with (
            MCPClient(server, raise_exceptions=True) as client,
            anyio.create_task_group() as group,
        ):
            group.start_soon(client.call_tool, "extension_next", {"wait_seconds": 30})
            with anyio.fail_after(5):
                while not extension.desk.listening():
                    await anyio.sleep(0.01)
            group.cancel_scope.cancel()

    anyio.run(main)

    # The abandoned take on its worker thread returned when the session closed the desk.
    deadline = time.monotonic() + 2
    while extension.desk._waiting and time.monotonic() < deadline:
        time.sleep(0.01)
    assert extension.desk._waiting == 0


def test_a_translation_is_there_for_the_next_server_on_the_same_folder(
    extensions: list[Extension], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(mcp_server, "NEXT_WAIT", 1.0)
    player = {**TRANSLATED, "output": "player"}
    server, extension = serve(extensions, Client(transport=LongCaptions(150)), tmp_path)

    async def translate() -> dict[str, Any]:
        async with MCPClient(server, raise_exceptions=True) as client:
            job = await bridge(extension, "POST", "/v1/jobs", player)
            work = output(await client.call_tool("extension_next", {"wait_seconds": 10}))["work"]
            while work is not None:
                answer = {"work_id": work["work_id"], "items": upper(work)}
                work = output(await client.call_tool("extension_deliver", answer))["work"]
            return await wait_for_job(extension, job["id"])

    translated = anyio.run(translate)
    assert translated["state"] == "done", translated

    youtube = LongCaptions(150)
    later, again = serve(extensions, Client(transport=youtube), tmp_path)

    async def reopen() -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
        async with MCPClient(later, raise_exceptions=True) as client:
            await client.list_tools()
            listed = await bridge(again, "GET", f"/v1/videos/{VIDEO_ID}/translations")
            shown = await bridge(again, "GET", f"/v1/videos/{VIDEO_ID}/subtitles")
            job = await bridge(again, "POST", "/v1/jobs", player)
            return listed, shown, await wait_for_job(again, job["id"])

    listed, shown, done = anyio.run(reopen)

    (saved,) = list((tmp_path / "translations").iterdir())
    assert listed == {
        "video_id": VIDEO_ID,
        "showing": "tr",
        "translations": [{"language": "tr", "path": str(saved)}],
    }
    assert (shown["job_id"], shown["language"]) == (None, "tr")
    assert (shown["complete"], shown["pending"]) == (True, False)
    assert [cue["text"] for cue in shown["cues"]] == [f"LINE {i}" for i in range(150)]
    assert done["state"] == "done", done
    assert done["message"] == "used the saved translation"
    assert youtube.api.requests == []
