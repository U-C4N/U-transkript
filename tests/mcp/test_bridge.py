"""The bridge: a loopback HTTP server that only the utmax browser extension may use."""

from __future__ import annotations

import http.client
import json
import logging
import socket
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from typing import Any

import pytest

from utmax.errors import InvalidOption, InvalidVideoId, VideoUnavailable
from utmax.mcp.bridge import HEADER, MAX_BODY, Board, Bridge, _local_host

EXTENSION_ORIGIN = "chrome-extension://abcdefghijklmnop"


class StubBoard:
    """Answers like a job board and records every call."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, Any]] = []
        self.title = "A title"
        self.raises: dict[str, BaseException] = {}

    def _call(self, name: str, argument: Any) -> None:
        self.calls.append((name, argument))
        if name in self.raises:
            raise self.raises[name]

    def status(self) -> dict[str, Any]:
        self._call("status", None)
        return {"name": "utmax", "protocol": 1, "jobs": [{"id": "j1", "title": self.title}]}

    def video(self, video: str) -> dict[str, Any]:
        self._call("video", video)
        return {"video": {"video_id": video, "title": self.title}, "tracks": []}

    def add(self, request: Mapping[str, Any]) -> dict[str, Any]:
        self._call("add", dict(request))
        return {"id": "j2", "state": "queued", "title": self.title}

    def cancel(self, job_id: str) -> dict[str, Any]:
        self._call("cancel", job_id)
        return {"id": job_id, "state": "cancelled"}

    def subtitles(self, video: str) -> dict[str, Any]:
        self._call("subtitles", video)
        return {
            "video_id": video,
            "job_id": "j1",
            "language": "tr",
            "complete": False,
            "pending": True,
            "cues": [{"start": 0.079, "end": 2.559, "text": self.title}],
        }

    def translations(self, video: str) -> dict[str, Any]:
        self._call("translations", video)
        return {
            "video_id": video,
            "showing": "tr",
            "translations": [
                {
                    "language": "tr",
                    "path": f"C:\\utmax\\translations\\{self.title} [{video}].tr.srt",
                }
            ],
        }


class Answer:
    def __init__(self, response: http.client.HTTPResponse) -> None:
        self.status = response.status
        self.headers = response.headers
        self.raw = response.read()

    def json(self) -> Any:
        return json.loads(self.raw.decode("utf-8"))


@pytest.fixture
def board() -> StubBoard:
    return StubBoard()


@pytest.fixture
def bridge(board: StubBoard) -> Iterator[Bridge]:
    served = Bridge(board, 0)
    served.start()
    assert served.serving
    try:
        yield served
    finally:
        served.close()


def call(
    bridge: Bridge,
    method: str,
    path: str,
    *,
    body: bytes | None = None,
    headers: Mapping[str, str] | None = None,
    extension: bool = True,
    host: str | None = None,
    length: bool = True,
) -> Answer:
    """Send one request with full control over its headers."""
    connection = http.client.HTTPConnection("127.0.0.1", bridge.port, timeout=5)
    try:
        connection.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
        connection.putheader("Host", host if host is not None else f"127.0.0.1:{bridge.port}")
        if extension:
            connection.putheader(HEADER, "1")
        for key, value in (headers or {}).items():
            connection.putheader(key, value)
        if body is not None and length:
            connection.putheader("Content-Type", "application/json")
            connection.putheader("Content-Length", str(len(body)))
        connection.endheaders(body if length else None)
        return Answer(connection.getresponse())
    finally:
        connection.close()


def post_json(bridge: Bridge, path: str, payload: Any, **options: Any) -> Answer:
    return call(bridge, "POST", path, body=json.dumps(payload).encode(), **options)


def wait_until(condition: Callable[[], bool], seconds: float = 2.0) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.01)
    return condition()


def bind_error(port: int) -> OSError | None:
    """The error of binding a plain socket to the port, or None when it binds."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        try:
            probe.bind(("127.0.0.1", port))
        except OSError as error:
            return error
    return None


def test_the_stub_is_a_board(board: StubBoard) -> None:
    accepted: Board = board
    assert accepted is board


def test_status_over_http(bridge: Bridge, board: StubBoard) -> None:
    answer = call(bridge, "GET", "/v1/status")
    assert answer.status == 200
    assert answer.json() == board.status()
    assert answer.headers["Content-Type"] == "application/json; charset=utf-8"


@pytest.mark.parametrize("case", ["no header", "web origin", "foreign host", "wrong port"])
def test_requests_that_are_not_the_extensions_are_refused(
    bridge: Bridge, board: StubBoard, case: str
) -> None:
    extension = case != "no header"
    headers = {"Origin": "https://evil.example"} if case == "web origin" else {}
    host = {
        "foreign host": f"evil.example:{bridge.port}",
        "wrong port": "127.0.0.1:1",
    }.get(case)
    for method, path in (("GET", "/v1/status"), ("POST", "/v1/jobs")):
        body = json.dumps({"video": "dQw4w9WgXcQ"}).encode() if method == "POST" else None
        answer = call(
            bridge, method, path, body=body, headers=headers, extension=extension, host=host
        )
        assert answer.status == 403
        assert set(answer.json()["error"]) == {"message", "suggestion"}
        assert "Access-Control-Allow-Origin" not in answer.headers
    assert board.calls == []


def test_localhost_and_an_extension_origin_are_served(bridge: Bridge) -> None:
    answer = call(
        bridge,
        "GET",
        "/v1/status",
        host=f"localhost:{bridge.port}",
        headers={"Origin": EXTENSION_ORIGIN},
    )
    assert answer.status == 200
    assert answer.headers["Access-Control-Allow-Origin"] == EXTENSION_ORIGIN


def test_a_request_without_an_origin_gets_no_cors_header(bridge: Bridge) -> None:
    answer = call(bridge, "GET", "/v1/status")
    assert answer.status == 200
    assert "Access-Control-Allow-Origin" not in answer.headers


def test_preflight(bridge: Bridge, board: StubBoard) -> None:
    preflight = {
        "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "content-type, x-utmax-extension",
    }
    answer = call(
        bridge,
        "OPTIONS",
        "/v1/jobs",
        extension=False,
        headers={"Origin": EXTENSION_ORIGIN, **preflight},
    )
    assert answer.status == 204
    assert answer.headers["Access-Control-Allow-Origin"] == EXTENSION_ORIGIN
    assert answer.headers["Access-Control-Allow-Methods"] == "GET, POST"
    assert answer.headers["Access-Control-Allow-Headers"] == "content-type, x-utmax-extension"

    refused = call(
        bridge,
        "OPTIONS",
        "/v1/jobs",
        extension=False,
        headers={"Origin": "https://evil.example", **preflight},
    )
    assert refused.status == 403
    assert "Access-Control-Allow-Origin" not in refused.headers
    assert "Access-Control-Allow-Methods" not in refused.headers
    assert board.calls == []


def test_posting_a_job(bridge: Bridge, board: StubBoard) -> None:
    request = {"video": "dQw4w9WgXcQ", "output": "mp4", "subtitles": "none"}
    answer = post_json(bridge, "/v1/jobs", request)
    assert answer.status == 201
    assert answer.json() == {"id": "j2", "state": "queued", "title": "A title"}
    assert board.calls == [("add", request)]

    too_big = call(bridge, "POST", "/v1/jobs", body=b" " * (MAX_BODY + 1))
    assert too_big.status == 413
    assert set(too_big.json()["error"]) == {"message", "suggestion"}

    assert call(bridge, "POST", "/v1/jobs", body=b"{not json").status == 400
    assert call(bridge, "POST", "/v1/jobs", body="\xff".encode("latin-1")).status == 400
    assert post_json(bridge, "/v1/jobs", [request]).status == 400
    assert call(bridge, "POST", "/v1/jobs", body=b"{}", length=False).status == 411
    assert len(board.calls) == 1

    board.raises["add"] = InvalidOption("language is required", suggestion="Pick a language.")
    refused = post_json(bridge, "/v1/jobs", request)
    assert refused.status == 400
    assert refused.json() == {
        "error": {"message": "language is required", "suggestion": "Pick a language."}
    }


def test_a_body_of_exactly_the_limit_is_read(bridge: Bridge, board: StubBoard) -> None:
    payload = b'{"video": "dQw4w9WgXcQ"}'
    body = payload + b" " * (MAX_BODY - len(payload))
    assert call(bridge, "POST", "/v1/jobs", body=body).status == 201
    assert board.calls == [("add", {"video": "dQw4w9WgXcQ"})]


def raw_exchange(bridge: Bridge, head: str, body: bytes = b"") -> bytes:
    """Send a hand-written request, stop sending, and read the whole answer."""
    with socket.create_connection(("127.0.0.1", bridge.port), timeout=5) as connection:
        connection.sendall(head.encode() + b"\r\n\r\n" + body)
        connection.shutdown(socket.SHUT_WR)
        answer = b""
        while chunk := connection.recv(65536):
            answer += chunk
    return answer


def test_bodies_whose_length_is_wrong_are_refused(bridge: Bridge, board: StubBoard) -> None:
    head = f"POST /v1/jobs HTTP/1.1\r\nHost: 127.0.0.1:{bridge.port}\r\n{HEADER}: 1"
    assert raw_exchange(bridge, f"{head}\r\nContent-Length: abc").startswith(b"HTTP/1.0 400")
    # A body far above the limit is not read at all.
    assert raw_exchange(bridge, f"{head}\r\nContent-Length: 2000000").startswith(b"HTTP/1.0 413")
    # A body that ends before its length is dropped as far as it came.
    lost = f"POST /v1/nothing HTTP/1.1\r\nHost: 127.0.0.1:{bridge.port}\r\n{HEADER}: 1"
    answer = raw_exchange(bridge, f"{lost}\r\nContent-Length: 10", b"abc")
    assert answer.startswith(b"HTTP/1.0 404")
    assert board.calls == []


def test_a_preflight_for_the_private_network_is_allowed(bridge: Bridge) -> None:
    answer = call(
        bridge,
        "OPTIONS",
        "/v1/status",
        extension=False,
        headers={"Origin": EXTENSION_ORIGIN, "Access-Control-Request-Private-Network": "true"},
    )
    assert answer.status == 204
    assert answer.headers["Access-Control-Allow-Private-Network"] == "true"


def test_cancelling(bridge: Bridge, board: StubBoard) -> None:
    answer = call(bridge, "POST", "/v1/jobs/j7/cancel", body=b"")
    assert answer.status == 200
    assert answer.json() == {"id": "j7", "state": "cancelled"}
    assert board.calls == [("cancel", "j7")]

    board.raises["cancel"] = KeyError("j8")
    missing = call(bridge, "POST", "/v1/jobs/j8/cancel", body=b"")
    assert missing.status == 404
    assert "j8" in missing.json()["error"]["message"]


def test_a_video(bridge: Bridge, board: StubBoard) -> None:
    answer = call(bridge, "GET", "/v1/videos/dQw4w9WgXcQ")
    assert answer.status == 200
    assert answer.json()["video"]["video_id"] == "dQw4w9WgXcQ"
    assert board.calls == [("video", "dQw4w9WgXcQ")]

    board.raises["video"] = VideoUnavailable("The video is gone.", video_id="dQw4w9WgXcQ")
    gone = call(bridge, "GET", "/v1/videos/dQw4w9WgXcQ")
    assert gone.status == 502
    assert gone.json() == {
        "error": {"message": "The video is gone.", "suggestion": VideoUnavailable.suggestion}
    }


def test_the_subtitles_of_a_video(bridge: Bridge, board: StubBoard) -> None:
    board.title = "Şarkı ♪"
    answer = call(bridge, "GET", "/v1/videos/dQw4w9WgXcQ/subtitles")
    assert answer.status == 200
    assert answer.json() == board.subtitles("dQw4w9WgXcQ")
    assert answer.headers["Content-Type"] == "application/json; charset=utf-8"
    assert board.calls[0] == ("subtitles", "dQw4w9WgXcQ")
    board.calls.clear()

    assert call(bridge, "GET", "/v1/videos/dQw4w9WgXcQ/subtitles?t=1").status == 200
    assert call(bridge, "GET", "/v1/videos/dQw4w9WgXcQ?t=1").status == 200
    assert board.calls == [("subtitles", "dQw4w9WgXcQ"), ("video", "dQw4w9WgXcQ")]
    board.calls.clear()

    assert call(bridge, "POST", "/v1/videos/dQw4w9WgXcQ/subtitles", body=b"{}").status == 405
    assert call(bridge, "GET", "/v1/videos/dQw4w9WgXcQ/tracks").status == 404
    assert call(bridge, "GET", "/v1/videos//subtitles").status == 404
    for headers, extension in (({}, False), ({"Origin": "https://evil.example"}, True)):
        refused = call(
            bridge,
            "GET",
            "/v1/videos/dQw4w9WgXcQ/subtitles",
            headers=headers,
            extension=extension,
        )
        assert refused.status == 403
        assert "Access-Control-Allow-Origin" not in refused.headers
    assert board.calls == []

    board.raises["subtitles"] = InvalidVideoId("not a video is not a video ID.")
    bad = call(bridge, "GET", "/v1/videos/not%20a%20video/subtitles")
    assert bad.status == 400
    assert bad.json()["error"]["message"] == "not a video is not a video ID."
    assert board.calls == [("subtitles", "not a video")]


def test_the_saved_translations_of_a_video(bridge: Bridge, board: StubBoard) -> None:
    board.title = "Şarkı ♪"
    answer = call(bridge, "GET", "/v1/videos/dQw4w9WgXcQ/translations")
    assert answer.status == 200
    assert answer.json() == board.translations("dQw4w9WgXcQ")
    assert answer.headers["Content-Type"] == "application/json; charset=utf-8"
    assert board.calls[0] == ("translations", "dQw4w9WgXcQ")
    board.calls.clear()

    assert call(bridge, "GET", "/v1/videos/dQw4w9WgXcQ/translations?t=1").status == 200
    assert board.calls == [("translations", "dQw4w9WgXcQ")]
    board.calls.clear()

    assert call(bridge, "POST", "/v1/videos/dQw4w9WgXcQ/translations", body=b"{}").status == 405
    assert call(bridge, "GET", "/v1/videos//translations").status == 404
    assert call(bridge, "GET", "/v1/videos/dQw4w9WgXcQ/translations/tr").status == 404
    for headers, extension in (({}, False), ({"Origin": "https://evil.example"}, True)):
        refused = call(
            bridge,
            "GET",
            "/v1/videos/dQw4w9WgXcQ/translations",
            headers=headers,
            extension=extension,
        )
        assert refused.status == 403
        assert "Access-Control-Allow-Origin" not in refused.headers
    assert board.calls == []

    board.raises["translations"] = InvalidVideoId("not a video is not a video ID.")
    bad = call(bridge, "GET", "/v1/videos/not%20a%20video/translations")
    assert bad.status == 400
    assert bad.json()["error"]["message"] == "not a video is not a video ID."
    assert board.calls == [("translations", "not a video")]


def test_unknown_paths_and_methods(bridge: Bridge, board: StubBoard) -> None:
    assert call(bridge, "GET", "/v1/nothing").status == 404
    assert call(bridge, "GET", "/").status == 404
    assert call(bridge, "GET", "/v1/videos/").status == 404
    assert call(bridge, "POST", "/v1/status", body=b"{}").status == 405
    assert call(bridge, "GET", "/v1/jobs").status == 405
    assert call(bridge, "GET", "/v1/jobs/j1/cancel").status == 405
    assert call(bridge, "DELETE", "/v1/jobs").status == 405
    assert call(bridge, "PUT", "/v1/status", body=b"{}").status == 405
    # Methods without a handler of their own follow the same rules and the error contract.
    for method in ("PATCH", "HEAD", "BREW"):
        answer = call(bridge, method, "/v1/status")
        assert answer.status == 405
        assert answer.headers["Content-Type"] == "application/json; charset=utf-8"
        refused = call(bridge, method, "/v1/status", extension=False)
        assert refused.status == 403
        assert "Access-Control-Allow-Origin" not in refused.headers
    patched = call(bridge, "PATCH", "/v1/status")
    assert set(patched.json()["error"]) == {"message", "suggestion"}
    assert call(bridge, "PATCH", "/v1/nothing").status == 404
    assert board.calls == []


@pytest.mark.parametrize(
    ("host", "port", "local"),
    [
        ("127.0.0.1:47813", 47813, True),
        ("LOCALHOST:47813", 47813, True),
        ("127.0.0.1", 47813, False),
        ("127.0.0.1:80", 47813, False),
        # A browser leaves the default port out of Host.
        ("127.0.0.1", 80, True),
        ("localhost", 80, True),
        ("127.0.0.1:80", 80, True),
        ("evil.example", 80, False),
        ("", 80, False),
    ],
)
def test_the_host_names_the_bridge(host: str, port: int, local: bool) -> None:
    assert _local_host(host, port) is local


def test_a_query_string_is_ignored(bridge: Bridge) -> None:
    assert call(bridge, "GET", "/v1/status?t=1").status == 200


def test_non_ascii_titles_survive(bridge: Bridge, board: StubBoard) -> None:
    board.title = "Şarkı ♪ 日本語"
    answer = call(bridge, "GET", "/v1/status")
    assert answer.json()["jobs"][0]["title"] == "Şarkı ♪ 日本語"
    assert int(answer.headers["Content-Length"]) == len(answer.raw)
    assert "Şarkı ♪ 日本語".encode() in answer.raw

    posted = post_json(bridge, "/v1/jobs", {"video": "dQw4w9WgXcQ", "note": "Şarkı ♪"})
    assert posted.status == 201
    assert board.calls[-1] == ("add", {"video": "dQw4w9WgXcQ", "note": "Şarkı ♪"})


def test_a_taken_port_is_taken_over_when_it_is_free(board: StubBoard) -> None:
    first = Bridge(board, 0)
    first.start()
    second = Bridge(board, first.port, retry_seconds=0.05)
    try:
        second.start()
        time.sleep(0.2)
        assert not second.serving
        assert second.port == first.port
        first.close()
        assert wait_until(lambda: second.serving)
        assert call(second, "GET", "/v1/status").status == 200
    finally:
        first.close()
        second.close()


def test_the_port_is_bound_exclusively(bridge: Bridge) -> None:
    assert bind_error(bridge.port) is not None


def test_nothing_reaches_stdout_or_stderr(
    board: StubBoard, capfd: pytest.CaptureFixture[str]
) -> None:
    served = Bridge(board, 0)
    served.start()
    try:
        call(served, "GET", "/v1/status")
        call(served, "GET", "/v1/status", extension=False)
        call(served, "GET", "/v1/nothing")
        board.raises["status"] = RuntimeError("boom")
        call(served, "GET", "/v1/status")
        connection = socket.create_connection(("127.0.0.1", served.port), timeout=5)
        connection.sendall(b"NONSENSE\r\n\r\n")
        connection.recv(1024)
        connection.close()
    finally:
        served.close()
    out, err = capfd.readouterr()
    assert (out, err) == ("", "")


def test_an_unexpected_error_is_a_500_and_is_logged(
    bridge: Bridge, board: StubBoard, caplog: pytest.LogCaptureFixture
) -> None:
    board.raises["status"] = RuntimeError("the secret detail")
    with caplog.at_level(logging.DEBUG, logger="utmax.mcp.bridge"):
        answer = call(bridge, "GET", "/v1/status")
    assert answer.status == 500
    assert "the secret detail" not in answer.raw.decode()
    assert set(answer.json()["error"]) == {"message", "suggestion"}
    assert any(r.name == "utmax.mcp.bridge" and r.exc_info for r in caplog.records)
    assert "the secret detail" in caplog.text


def test_close_stops_serving_and_start_works_again(board: StubBoard) -> None:
    served = Bridge(board, 0)
    served.start()
    first = served.port
    assert call(served, "GET", "/v1/status").status == 200
    served.close()
    assert not served.serving
    # Nothing listens on the port any more. (A plain bind is no proof: on Linux and macOS the
    # closed connection's TIME_WAIT keeps such a bind out.)
    with pytest.raises(ConnectionRefusedError):
        socket.create_connection(("127.0.0.1", first), timeout=5).close()
    served.close()  # closing twice is harmless
    served.start()
    try:
        assert served.serving
        served.start()  # starting twice is harmless
        assert call(served, "GET", "/v1/status").status == 200
    finally:
        served.close()


def test_closing_stops_the_retries(board: StubBoard) -> None:
    first = Bridge(board, 0)
    first.start()
    second = Bridge(board, first.port, retry_seconds=0.05)
    try:
        second.start()
        second.close()
        first.close()
        time.sleep(0.2)
        assert not second.serving
        assert not [t for t in threading.enumerate() if t.name.startswith("utmax-bridge")]
    finally:
        first.close()
        second.close()
