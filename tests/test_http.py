import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from labcat.checks.base import Status
from labcat.checks.http import HttpCheck
from labcat.config import HttpConfig


@pytest.fixture(scope="module")
def site() -> Iterator[str]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path == "/slow":
                time.sleep(0.3)
            code = 503 if self.path == "/down" else 200
            body = b"Healthy" if self.path == "/health" else b"nope"
            self.send_response(code)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


async def probe(**kwargs: object) -> tuple[Status, str]:
    [result] = await HttpCheck(HttpConfig.model_validate({"name": "app", **kwargs})).run()
    return result.status, result.message


async def test_ok_with_keyword(site: str) -> None:
    status, msg = await probe(url=f"{site}/health", keyword="Healthy")
    assert status is Status.OK
    assert msg.startswith("http app 200 in ")


async def test_wrong_status(site: str) -> None:
    assert await probe(url=f"{site}/down") == (Status.CRIT, "http app returned 503 (expected 200)")


async def test_missing_keyword(site: str) -> None:
    result = await probe(url=f"{site}/other", keyword="Healthy")
    assert result == (Status.CRIT, "http app response is missing 'Healthy'")


async def test_slow_warns(site: str) -> None:
    status, msg = await probe(url=f"{site}/slow", warn_ms=100)
    assert status is Status.WARN
    assert msg.startswith("http app slow: ")


async def test_timeout(site: str) -> None:
    assert await probe(url=f"{site}/slow", timeout=0.05) == (
        Status.CRIT,
        "http app timed out after 0.05s",
    )


async def test_connection_refused() -> None:
    status, msg = await probe(url="http://127.0.0.1:9/")
    assert status is Status.CRIT
    assert msg.startswith("http app unreachable: ConnectError")
