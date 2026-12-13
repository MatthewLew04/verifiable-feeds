"""One HTTPS GET: the bytes as served, plus the evidence that arrived with them."""

from __future__ import annotations

import hashlib
import http.client
import ssl
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import urlsplit

USER_AGENT = "verifiable-feeds/0.1 (+https://github.com/MatthewLew04/verifiable-feeds)"
SOCKET_TIMEOUT_S = 20.0
DEADLINE_S = 60.0
MAX_BODY_BYTES = 5 * 1024 * 1024


class BodyTooLarge(Exception):
    pass


@dataclass(frozen=True)
class Fetched:
    source: str
    url: str
    fetched_at: str  # UTC, when the fetch ended
    elapsed_ms: int
    status: int | None  # None when no HTTP response arrived
    error: str | None  # timeout | connection | protocol | too_large; None when the body is whole
    body: bytes | None
    content_encoding: str | None
    last_modified: str | None
    server_date: str | None
    tls_cert_sha256: str | None


def fetch(source: str, url: str, context: ssl.SSLContext | None = None) -> Fetched:
    """Never raises for a network failure: a failed fetch is a result, and it is recorded."""
    target = urlsplit(url)
    started = time.monotonic()
    status: int | None = None
    error: str | None = None
    body: bytes | None = None
    certificate: str | None = None
    headers = http.client.HTTPMessage()
    # http.client does not follow redirects, so a 3xx is recorded as the answer it is.
    connection = http.client.HTTPSConnection(
        target.netloc, timeout=SOCKET_TIMEOUT_S, context=context or ssl.create_default_context()
    )
    try:
        connection.connect()
        certificate = _certificate_hash(connection)
        connection.request(
            "GET",
            (target.path or "/") + (f"?{target.query}" if target.query else ""),
            # identity: the stored bytes are the document, not a compressed transfer of it.
            headers={"User-Agent": USER_AGENT, "Accept-Encoding": "identity"},
        )
        response = connection.getresponse()
        status, headers = response.status, response.headers
        body = _read(response, deadline=started + DEADLINE_S)
    except BodyTooLarge:
        error = "too_large"
    except TimeoutError:
        error = "timeout"
    except OSError:
        error = "connection"
    except http.client.HTTPException:
        error = "protocol"
    finally:
        connection.close()
    return Fetched(
        source=source,
        url=url,
        fetched_at=datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        elapsed_ms=round((time.monotonic() - started) * 1000),
        status=status,
        error=error,
        body=body,
        content_encoding=headers.get("Content-Encoding"),
        last_modified=headers.get("Last-Modified"),
        server_date=headers.get("Date"),
        tls_cert_sha256=certificate,
    )


def _certificate_hash(connection: http.client.HTTPSConnection) -> str:
    sock = connection.sock
    assert isinstance(sock, ssl.SSLSocket)  # HTTPSConnection.connect() always wraps the socket
    der = sock.getpeercert(binary_form=True)
    assert der is not None  # both contexts in use require a verified peer certificate
    return hashlib.sha256(der).hexdigest()


def _read(response: http.client.HTTPResponse, deadline: float) -> bytes:
    chunks: list[bytes] = []
    size = 0
    # read1 returns after one socket read, so a slow drip cannot hide from the deadline.
    while chunk := response.read1(64 * 1024):
        size += len(chunk)
        if size > MAX_BODY_BYTES:
            raise BodyTooLarge
        if time.monotonic() > deadline:
            raise TimeoutError
        chunks.append(chunk)
    return b"".join(chunks)
