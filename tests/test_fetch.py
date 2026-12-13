from __future__ import annotations

import hashlib
import http.server
import socket
import ssl
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass, field

import pytest
import trustme

from vfeeds import fetch as fetching
from vfeeds.fetch import fetch

BODY = b'{"as":"served"}'


@dataclass
class Site:
    url: str
    trust: ssl.SSLContext
    certificate_sha256: str
    requests: list[str] = field(default_factory=list)


class Handler(http.server.BaseHTTPRequestHandler):
    site: Site

    def do_GET(self) -> None:
        self.site.requests.append(self.path)
        if self.path == "/moved":
            self.send_response(302)
            self.send_header("Location", "/ok")
            self.end_headers()
            return
        if self.path == "/stall":
            time.sleep(1)
        self.send_response(200)
        self.send_header("Content-Length", str(len(BODY)))
        self.send_header("Last-Modified", "Sun, 13 Dec 2026 21:51:00 GMT")
        self.end_headers()
        for byte in BODY:
            self.wfile.write(bytes([byte]))
            self.wfile.flush()
            if self.path == "/drip":
                time.sleep(0.05)

    def log_message(self, format: str, *args: object) -> None:
        pass


@pytest.fixture(scope="module")
def site() -> Iterator[Site]:
    authority = trustme.CA()
    certificate = authority.issue_cert("localhost")
    serving = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    certificate.configure_cert(serving)
    trust = ssl.create_default_context()
    authority.configure_trust(trust)
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.socket = serving.wrap_socket(server.socket, server_side=True)
    der = ssl.PEM_cert_to_DER_cert(certificate.cert_chain_pems[0].bytes().decode())
    Handler.site = Site(
        f"https://localhost:{server.server_port}", trust, hashlib.sha256(der).hexdigest()
    )
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield Handler.site
    server.shutdown()


def test_when_a_source_responds_fetch_shall_return_the_body_as_served_and_the_tls_certificate_hash(
    site: Site,
) -> None:
    got = fetch("a-source", f"{site.url}/ok?page=1", site.trust)

    assert (got.status, got.error, got.body) == (200, None, BODY)
    assert got.tls_cert_sha256 == site.certificate_sha256
    assert got.last_modified == "Sun, 13 Dec 2026 21:51:00 GMT"
    assert site.requests[-1] == "/ok?page=1"


def test_fetch_shall_not_follow_redirects(site: Site) -> None:
    site.requests.clear()

    got = fetch("a-source", f"{site.url}/moved", site.trust)

    assert (got.status, got.error) == (302, None)
    assert site.requests == ["/moved"]


def test_if_the_certificate_does_not_verify_then_fetch_shall_report_connection_and_keep_nothing(
    site: Site,
) -> None:
    got = fetch("a-source", f"{site.url}/ok")

    assert (got.status, got.error, got.body, got.tls_cert_sha256) == (
        None,
        "connection",
        None,
        None,
    )


def test_if_nothing_listens_then_fetch_shall_report_connection() -> None:
    with socket.socket() as placeholder:
        placeholder.bind(("127.0.0.1", 0))
        free_port = placeholder.getsockname()[1]

    got = fetch("a-source", f"https://localhost:{free_port}/")

    assert (got.status, got.error, got.body) == (None, "connection", None)


def test_if_the_server_stalls_past_the_socket_timeout_then_fetch_shall_report_timeout(
    site: Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(fetching, "SOCKET_TIMEOUT_S", 0.2)

    got = fetch("a-source", f"{site.url}/stall", site.trust)

    assert (got.status, got.error, got.body) == (None, "timeout", None)


def test_if_the_body_is_not_whole_by_the_deadline_then_fetch_shall_report_timeout(
    site: Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(fetching, "DEADLINE_S", 0.2)

    got = fetch("a-source", f"{site.url}/drip", site.trust)

    assert (got.status, got.error, got.body) == (200, "timeout", None)
    assert got.elapsed_ms < 600  # the whole body takes 750 ms to arrive


def test_if_the_body_exceeds_the_size_limit_then_fetch_shall_report_too_large(
    site: Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(fetching, "MAX_BODY_BYTES", len(BODY) - 1)

    got = fetch("a-source", f"{site.url}/ok", site.trust)

    assert (got.status, got.error, got.body) == (200, "too_large", None)
