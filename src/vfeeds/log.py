"""The capture log: an append-only hash chain of JSON records, one batch file per run.

A record is the evidence of one fetch. The body it names lives in blobs/ under its SHA-256.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from pathlib import Path

from vfeeds.fetch import Fetched

GENESIS = "0" * 64
_SHA256 = re.compile(r"[0-9a-f]{64}")


class Tampered(Exception):
    """The data directory does not match what the log commits to."""


@dataclass(frozen=True)
class Capture:
    seq: int
    prev: str  # SHA-256 of the previous record's line; GENESIS for the first record
    source: str
    url: str
    fetched_at: str
    elapsed_ms: int
    status: int | None
    error: str | None
    body_sha256: str | None
    body_bytes: int | None
    content_encoding: str | None
    last_modified: str | None
    server_date: str | None
    tls_cert_sha256: str | None


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def encode(record: Capture) -> bytes:
    return json.dumps(asdict(record), sort_keys=True, separators=(",", ":")).encode()


def decode(line: bytes) -> Capture:
    record = Capture(**json.loads(line))
    if encode(record) != line:
        raise ValueError("record is not in canonical form")
    return record


def batches(data: Path) -> list[Path]:
    return sorted((data / "log").glob("*.jsonl"))


def bundle_of(batch: Path) -> Path:
    return batch.with_suffix(".sigstore.json")


def _lines(batch: Path) -> list[bytes]:
    raw = batch.read_bytes()
    if not raw.endswith(b"\n"):
        raise ValueError("batch does not end with a newline")
    return raw[:-1].split(b"\n")


def latest_batch(data: Path) -> list[Capture]:
    return [decode(line) for line in _lines(batches(data)[-1])]


def append(data: Path, fetched: list[Fetched]) -> Path:
    """Write one batch that chains onto the current head, and return its path."""
    files = batches(data)
    if files:
        head = _lines(files[-1])[-1]
        seq, prev = decode(head).seq + 1, sha256(head)
    else:
        seq, prev = 0, GENESIS
    batch = data / "log" / f"{seq:08d}.jsonl"
    (data / "blobs").mkdir(parents=True, exist_ok=True)
    batch.parent.mkdir(exist_ok=True)
    lines = []
    for item in fetched:
        if item.body is not None:
            (data / "blobs" / sha256(item.body)).write_bytes(item.body)
        line = encode(
            Capture(
                seq=seq,
                prev=prev,
                source=item.source,
                url=item.url,
                fetched_at=item.fetched_at,
                elapsed_ms=item.elapsed_ms,
                status=item.status,
                error=item.error,
                body_sha256=None if item.body is None else sha256(item.body),
                body_bytes=None if item.body is None else len(item.body),
                content_encoding=item.content_encoding,
                last_modified=item.last_modified,
                server_date=item.server_date,
                tls_cert_sha256=item.tls_cert_sha256,
            )
        )
        lines.append(line + b"\n")
        seq, prev = seq + 1, sha256(line)
    batch.write_bytes(b"".join(lines))
    return batch


def load(data: Path) -> list[Capture]:
    """Read the whole log. There is no unchecked read: a log that fails any check is not returned.

    The last record has no successor to commit to it; its batch attestation covers it.
    """
    records: list[Capture] = []
    prev = GENESIS
    for batch in batches(data):
        if batch.stem != f"{len(records):08d}":
            raise Tampered(f"{batch.name}: expected batch {len(records):08d}.jsonl here")
        if not bundle_of(batch).exists():
            raise Tampered(f"{batch.name}: no attestation bundle")
        try:
            lines = _lines(batch)
        except ValueError as error:
            raise Tampered(f"{batch.name}: {error}") from error
        for line in lines:
            where = f"{batch.name} record {len(records)}"
            try:
                record = decode(line)
            except (TypeError, ValueError) as error:
                raise Tampered(f"{where}: unreadable ({error})") from error
            if record.seq != len(records) or record.prev != prev:
                raise Tampered(f"{where}: does not chain to the record before it")
            if record.body_sha256 is not None:
                _check_body(data, record, where)
            records.append(record)
            prev = sha256(line)
    referenced = {record.body_sha256 for record in records}
    for blob in sorted((data / "blobs").glob("*")):
        if blob.name not in referenced:
            raise Tampered(f"blobs/{blob.name}: not named by any record")
    return records


def _check_body(data: Path, record: Capture, where: str) -> None:
    digest = record.body_sha256
    if not isinstance(digest, str) or not _SHA256.fullmatch(digest):
        raise Tampered(f"{where}: body hash is not a SHA-256")
    blob = data / "blobs" / digest
    if not blob.exists():
        raise Tampered(f"{where}: body {digest} is missing")
    body = blob.read_bytes()
    if sha256(body) != digest or len(body) != record.body_bytes:
        raise Tampered(f"{where}: body {digest} does not match its hash")


def by_batch(data: Path, records: list[Capture]) -> list[tuple[Path, list[Capture]]]:
    """Pair each batch file with the records it holds. `records` is what load() returned."""
    files = batches(data)
    ends = [int(batch.stem) for batch in files[1:]] + [len(records)]
    return [(batch, records[int(batch.stem) : end]) for batch, end in zip(files, ends, strict=True)]


def bodies(data: Path, records: list[Capture]) -> Iterator[tuple[Capture, bytes | None]]:
    for record in records:
        if record.body_sha256 is None:
            yield record, None
        else:
            yield record, (data / "blobs" / record.body_sha256).read_bytes()
