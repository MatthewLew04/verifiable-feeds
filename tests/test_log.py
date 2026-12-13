from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from support import fetched, run

from vfeeds import log


def test_the_log_shall_chain_every_record_to_the_sha256_of_the_record_before_it(
    tmp_path: Path,
) -> None:
    first = run(tmp_path, fetched(), fetched())
    second = run(tmp_path, fetched())

    lines = first.read_bytes().splitlines() + second.read_bytes().splitlines()
    records = [log.decode(line) for line in lines]
    assert [record.seq for record in records] == [0, 1, 2]
    assert [record.prev for record in records] == [
        log.GENESIS,
        hashlib.sha256(lines[0]).hexdigest(),
        hashlib.sha256(lines[1]).hexdigest(),
    ]
    assert (first.name, second.name) == ("00000000.jsonl", "00000002.jsonl")


def test_when_a_source_responds_the_log_shall_store_the_body_under_its_sha256(
    tmp_path: Path,
) -> None:
    run(tmp_path, fetched(b"as served"))

    digest = hashlib.sha256(b"as served").hexdigest()
    assert log.load(tmp_path)[0].body_sha256 == digest
    assert (tmp_path / "blobs" / digest).read_bytes() == b"as served"


def test_if_a_fetch_fails_then_the_log_shall_record_the_error_and_no_body(tmp_path: Path) -> None:
    run(tmp_path, fetched(None, status=None, error="timeout"))

    record = log.load(tmp_path)[0]
    assert (record.error, record.status, record.body_sha256) == ("timeout", None, None)
    assert list((tmp_path / "blobs").iterdir()) == []


def test_if_a_batch_has_no_attestation_bundle_then_load_shall_fail(tmp_path: Path) -> None:
    log.bundle_of(run(tmp_path, fetched())).unlink()

    with pytest.raises(log.Tampered, match="00000000.jsonl: no attestation bundle"):
        log.load(tmp_path)


def test_if_a_batch_is_removed_before_the_head_then_load_shall_fail(tmp_path: Path) -> None:
    run(tmp_path, fetched())
    run(tmp_path, fetched()).unlink()
    run_after_gap = tmp_path / "log" / "00000002.jsonl"
    run_after_gap.write_bytes(b"{}\n")

    with pytest.raises(log.Tampered, match="expected batch 00000001.jsonl"):
        log.load(tmp_path)


def test_if_a_body_is_not_named_by_any_record_then_load_shall_fail(tmp_path: Path) -> None:
    run(tmp_path, fetched())
    (tmp_path / "blobs" / ("0" * 64)).write_bytes(b"planted")

    with pytest.raises(log.Tampered, match="not named by any record"):
        log.load(tmp_path)


def test_if_a_body_is_missing_then_load_shall_fail(tmp_path: Path) -> None:
    run(tmp_path, fetched(b"as served"))
    (tmp_path / "blobs" / hashlib.sha256(b"as served").hexdigest()).unlink()

    with pytest.raises(log.Tampered, match="record 0: body .* is missing"):
        log.load(tmp_path)


def test_if_a_record_is_not_in_canonical_form_then_load_shall_fail(tmp_path: Path) -> None:
    """A duplicate key reads differently in different JSON parsers; one reading only."""
    batch = run(tmp_path, fetched())
    batch.write_bytes(batch.read_bytes().replace(b'{"body_bytes"', b'{"seq":7,"body_bytes"'))

    with pytest.raises(log.Tampered, match="record 0: unreadable .*not in canonical form"):
        log.load(tmp_path)
