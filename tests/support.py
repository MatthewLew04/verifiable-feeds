"""Build data directories the way the pipeline does, without the network."""

from __future__ import annotations

import json
from pathlib import Path

from vfeeds import cli, log
from vfeeds.fetch import Fetched

QUAKES = "usgs-quakes-m45-day"


def quakes(**magnitudes: object) -> bytes:
    """A USGS-shaped body with one quake per keyword: id=magnitude."""
    features = [{"id": name, "properties": {"mag": mag}} for name, mag in magnitudes.items()]
    return json.dumps({"features": features}).encode()


def fetched(
    body: bytes | None = b'{"features":[]}',
    *,
    source: str = QUAKES,
    status: int | None = 200,
    error: str | None = None,
    at: str = "2026-12-13T23:07:00.000Z",
) -> Fetched:
    return Fetched(
        source=source,
        url=f"https://example.test/{source}",
        fetched_at=at,
        elapsed_ms=120,
        status=status,
        error=error,
        body=body,
        content_encoding=None,
        last_modified=None,
        server_date=None,
        tls_cert_sha256="ab" * 32,
    )


def run(data: Path, *items: Fetched) -> Path:
    """One snapshot run: append a batch, stand in for its attestation, extract."""
    batch = log.append(data, list(items))
    log.bundle_of(batch).write_text("{}")
    cli.extract(data)
    return batch
