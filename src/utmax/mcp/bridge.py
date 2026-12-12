"""The bridge: a small HTTP server on 127.0.0.1 that the utmax browser extension talks to.

It runs inside the ``utmax-mcp`` process, on its own threads, and answers the extension's
requests from the job board (protocol 1):

- ``GET /v1/status``: the board's status, with the newest jobs.
- ``GET /v1/videos/{video_id}``: a video's title and subtitle tracks.
- ``GET /v1/videos/{video_id}/subtitles``: the translated lines to show on YouTube's player.
- ``GET /v1/videos/{video_id}/translations``: a video's saved translations.
- ``POST /v1/jobs``: a new job, from a JSON object; answers 201.
- ``POST /v1/jobs/{id}/cancel``: cancels a job.

Only the extension may use it. A request is served when its ``Host`` is ``127.0.0.1:<port>`` or
``localhost:<port>``, it carries ``X-Utmax-Extension: 1`` (a web page cannot send that header
without a preflight, and preflights of web origins are refused), and its ``Origin``, when there
is one, is a ``chrome-extension://`` origin. Anything else gets 403 without CORS headers.

The socket is bound exclusively, so two processes never share the port. When the port is
taken, usually by the ``utmax-mcp`` of another session, the bridge tries again every few
seconds and takes the port over once it is free. Nothing is written to stdout or stderr; the
bridge logs to ``utmax.mcp.bridge``.
"""

from __future__ import annotations

import json
import logging
import socket
import socketserver
import sys
import threading
from collections.abc import Callable, Mapping
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Protocol
from urllib.parse import unquote, urlsplit

from utmax.errors import InvalidOption, InvalidVideoId, UTMaxError

__all__ = ["HEADER", "MAX_BODY", "Board", "Bridge"]

HEADER = "X-Utmax-Extension"
MAX_BODY = 65536

log = logging.getLogger("utmax.mcp.bridge")

_HOST = "127.0.0.1"
_EXTENSION_ORIGIN = "chrome-extension://"
# A refused body up to this size is read and dropped, so the client gets the answer instead of
# a reset connection.
_DRAIN_LIMIT = 1 << 20
# Seconds a connection may stay silent before its thread gives up on it.
_CONNECTION_TIMEOUT = 30.0
# Seconds between looks at the shutdown flag of the serving thread.
_POLL_INTERVAL = 0.1

_ALLOW_METHODS = "GET, POST"
_ALLOW_HEADERS = "content-type, x-utmax-extension"
_FOREIGN = (
    "Only the utmax browser extension may use this bridge.",
    "Use the utmax extension's panel; web pages and other programs cannot reach utmax-mcp.",
)
_UNEXPECTED = (
    "utmax-mcp failed to answer this request.",
    "Try again; if it keeps failing, restart your AI assistant and report the problem.",
)

Route = Callable[[], tuple[int, Any]]


class Board(Protocol):
    """What the bridge needs from the job board."""

    def status(self) -> dict[str, Any]: ...

    def video(self, video: str) -> dict[str, Any]: ...

    def add(self, request: Mapping[str, Any]) -> dict[str, Any]: ...

    def cancel(self, job_id: str) -> dict[str, Any]: ...

    def subtitles(self, video: str) -> dict[str, Any]: ...

    def translations(self, video: str) -> dict[str, Any]: ...


class _Refusal(Exception):
    """A request the bridge answers with an error of its own."""

    def __init__(self, status: int, message: str, suggestion: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message
        self.suggestion = suggestion


def _error(message: str, suggestion: str) -> dict[str, Any]:
    return {"error": {"message": message, "suggestion": suggestion}}


def _local_host(host: str, port: int) -> bool:
    """Whether the ``Host`` header ``host`` names the bridge on ``port``; a browser leaves the
    default port 80 out of it."""
    names = {f"127.0.0.1:{port}", f"localhost:{port}"}
    if port == 80:
        names |= {"127.0.0.1", "localhost"}
    return host.strip().lower() in names


class _Server(ThreadingHTTPServer):
    """A threading HTTP server on 127.0.0.1 whose socket no other process can share."""

    daemon_threads = True
    # On Windows address reuse lets a second process bind the same port; elsewhere it only
    # allows a restart while old connections linger, and never a second listener.
    allow_reuse_address = sys.platform != "win32"
    allow_reuse_port = False

    def __init__(self, port: int, board: Board) -> None:
        self.board = board
        super().__init__((_HOST, port), _Handler)

    def server_bind(self) -> None:
        """Bind exclusively, without the name lookup of ``HTTPServer.server_bind``."""
        if sys.platform == "win32":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        socketserver.TCPServer.server_bind(self)
        self.server_name = _HOST
        self.server_port = int(self.server_address[1])

    def handle_error(self, request: Any, client_address: Any) -> None:
        """A connection that broke off is logged, not printed."""
        log.debug("a connection from %s failed", client_address, exc_info=True)


class _Handler(BaseHTTPRequestHandler):
    server: _Server
    timeout = _CONNECTION_TIMEOUT
    server_version = "utmax-bridge"
    _body_read = False

    def log_message(self, format: str, *args: Any) -> None:
        """Requests are logged at debug level, never to stderr."""
        log.debug("%s %s", self.address_string(), format % args)

    def do_GET(self) -> None:
        self._serve()

    def do_POST(self) -> None:
        self._serve()

    def do_PUT(self) -> None:
        self._serve()

    def do_DELETE(self) -> None:
        self._serve()

    def send_error(self, code: int, message: str | None = None, explain: str | None = None) -> None:
        """A method without a handler goes through the refusal rules and gets a JSON 405 (or
        403, 404); other errors of the request line are answered as by ``http.server``."""
        if code == HTTPStatus.NOT_IMPLEMENTED:
            self._serve()
            return
        super().send_error(code, message, explain)

    def do_OPTIONS(self) -> None:
        """A CORS preflight: allowed for extension origins only."""
        origin = self.headers.get("Origin")
        if not self._local_host() or origin is None or not origin.startswith(_EXTENSION_ORIGIN):
            self._send(403, _error(*_FOREIGN))
            return
        headers = {
            "Access-Control-Allow-Methods": _ALLOW_METHODS,
            "Access-Control-Allow-Headers": _ALLOW_HEADERS,
            "Access-Control-Max-Age": "600",
        }
        if self.headers.get("Access-Control-Request-Private-Network", "").lower() == "true":
            headers["Access-Control-Allow-Private-Network"] = "true"
        self._send(204, None, origin=origin, headers=headers)

    def _local_host(self) -> bool:
        return _local_host(self.headers.get("Host", ""), self.server.server_port)

    def _trusted(self) -> bool:
        origin = self.headers.get("Origin")
        return (
            self._local_host()
            and self.headers.get(HEADER, "").strip() == "1"
            and (origin is None or origin.startswith(_EXTENSION_ORIGIN))
        )

    def _serve(self) -> None:
        if not self._trusted():
            self._send(403, _error(*_FOREIGN))
            return
        origin = self.headers.get("Origin")
        try:
            status, body = self._answer()
        except _Refusal as refusal:
            status, body = refusal.status, _error(refusal.message, refusal.suggestion)
        except (InvalidOption, InvalidVideoId) as error:
            status, body = 400, _error(error.message, error.suggestion)
        except UTMaxError as error:
            status, body = 502, _error(error.message, error.suggestion)
        except Exception:
            log.exception("the bridge failed to answer %s %s", self.command, self.path)
            status, body = 500, _error(*_UNEXPECTED)
        self._send(status, body, origin=origin)

    def _answer(self) -> tuple[int, Any]:
        path = urlsplit(self.path).path
        found = self._route(path)
        if found is None:
            raise _Refusal(
                404,
                f"There is nothing at {path}.",
                "Update the extension or utmax-mcp so that both speak the same protocol.",
            )
        method, route = found
        if self.command != method:
            raise _Refusal(
                405,
                f"{path} does not take {self.command} requests.",
                f"Send a {method} request.",
            )
        status, payload = route()
        # Encoded here, so that an answer that is not JSON is a 500 like any other failure.
        return status, json.dumps(payload, ensure_ascii=False)

    def _route(self, path: str) -> tuple[str, Route] | None:
        board = self.server.board
        if path == "/v1/status":
            return "GET", lambda: (200, board.status())
        if path == "/v1/jobs":
            return "POST", lambda: (201, board.add(self._read_object()))
        parts = path.split("/")
        if len(parts) == 4 and parts[:3] == ["", "v1", "videos"] and parts[3]:
            video = unquote(parts[3])
            return "GET", lambda: (200, board.video(video))
        if (
            len(parts) == 5
            and parts[:3] == ["", "v1", "videos"]
            and parts[3]
            and parts[4] == "subtitles"
        ):
            video = unquote(parts[3])
            return "GET", lambda: (200, board.subtitles(video))
        if (
            len(parts) == 5
            and parts[:3] == ["", "v1", "videos"]
            and parts[3]
            and parts[4] == "translations"
        ):
            video = unquote(parts[3])
            return "GET", lambda: (200, board.translations(video))
        if (
            len(parts) == 5
            and parts[:3] == ["", "v1", "jobs"]
            and parts[3]
            and parts[4] == "cancel"
        ):
            job_id = unquote(parts[3])
            return "POST", lambda: (200, self._cancel(job_id))
        return None

    def _cancel(self, job_id: str) -> dict[str, Any]:
        try:
            return self.server.board.cancel(job_id)
        except KeyError:
            raise _Refusal(
                404,
                f"There is no job {job_id}.",
                "Jobs live only as long as utmax-mcp runs; the status lists the ones there are.",
            ) from None

    def _read_object(self) -> Mapping[str, Any]:
        length = self._length()
        if length is None:
            raise _Refusal(
                411, "The request has no Content-Length.", "Send the body with its length."
            )
        if length > MAX_BODY:
            raise _Refusal(
                413,
                f"The body is larger than {MAX_BODY} bytes.",
                "Send a smaller JSON object.",
            )
        raw = self.rfile.read(length)
        self._body_read = True
        try:
            data = json.loads(raw.decode("utf-8"))
        except ValueError:  # also UnicodeDecodeError
            raise _Refusal(400, "The body is not UTF-8 JSON.", "Send a JSON object.") from None
        if not isinstance(data, dict):
            raise _Refusal(400, "The body is not a JSON object.", "Send a JSON object.")
        return data

    def _length(self) -> int | None:
        text = self.headers.get("Content-Length")
        if text is None:
            return None
        try:
            length = int(text)
        except ValueError:
            length = -1
        if length < 0:
            raise _Refusal(400, "The Content-Length is not a number.", "Send a valid request.")
        return length

    def _drain(self) -> None:
        """Read a body nobody used, so that closing the connection does not reset it."""
        if self._body_read:
            return
        self._body_read = True
        try:
            length = self._length() or 0
        except _Refusal:
            return
        if length > _DRAIN_LIMIT:
            return
        try:
            while length > 0:
                chunk = self.rfile.read(min(length, 16384))
                if not chunk:
                    return
                length -= len(chunk)
        except OSError:
            log.debug("the body of %s %s did not arrive", self.command, self.path)

    def _send(
        self,
        status: int,
        body: dict[str, Any] | str | None,
        *,
        origin: str | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> None:
        self._drain()
        if isinstance(body, dict):
            body = json.dumps(body, ensure_ascii=False)
        data = b"" if body is None else body.encode("utf-8")
        self.send_response(status)
        if body is not None:
            self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        if origin is not None:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)


class Bridge:
    """The bridge's server: started and closed with the MCP server, on threads of its own."""

    def __init__(self, board: Board, port: int, *, retry_seconds: float = 3.0) -> None:
        self._board = board
        self._requested = port
        self._retry_seconds = retry_seconds
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._server: _Server | None = None
        self._serving_thread: threading.Thread | None = None
        self._retry_thread: threading.Thread | None = None

    @property
    def serving(self) -> bool:
        """True while this process holds the port and answers on it."""
        with self._lock:
            return self._server is not None

    @property
    def port(self) -> int:
        """The bound port once serving (port 0 picks a free one), else the port asked for."""
        with self._lock:
            return self._requested if self._server is None else self._server.server_port

    def start(self) -> None:
        """Bind and serve; when the port is taken, keep trying in the background."""
        with self._lock:
            if self._server is not None or self._retry_thread is not None:
                return
            self._stop.clear()
            if self._bind():
                return
            log.info(
                "port %d is taken; trying again every %g seconds",
                self._requested,
                self._retry_seconds,
            )
            self._retry_thread = threading.Thread(
                target=self._retry, name="utmax-bridge-retry", daemon=True
            )
            self._retry_thread.start()

    def close(self) -> None:
        """Stop serving and stop trying; ``start`` works again afterwards."""
        with self._lock:
            self._stop.set()
            retry, self._retry_thread = self._retry_thread, None
            server, self._server = self._server, None
            serving, self._serving_thread = self._serving_thread, None
        if retry is not None:
            retry.join()
        if server is not None:
            server.shutdown()
            server.server_close()
            log.info("stopped serving the browser extension")
        if serving is not None:
            serving.join()

    def _bind(self) -> bool:
        """Try the port once; the lock is held."""
        try:
            server = _Server(self._requested, self._board)
        except OSError as error:
            log.debug("could not bind %s:%d: %s", _HOST, self._requested, error)
            return False
        self._server = server
        self._serving_thread = threading.Thread(
            target=server.serve_forever,
            kwargs={"poll_interval": _POLL_INTERVAL},
            name="utmax-bridge",
            daemon=True,
        )
        self._serving_thread.start()
        log.info("serving the browser extension on %s:%d", _HOST, server.server_port)
        return True

    def _retry(self) -> None:
        while not self._stop.wait(self._retry_seconds):
            with self._lock:
                if self._stop.is_set() or self._bind():
                    return
