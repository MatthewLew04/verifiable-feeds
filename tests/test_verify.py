from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st
from support import fetched, quakes, run

from vfeeds import attest, cli, feed, log


@pytest.fixture(scope="module")
def published(tmp_path_factory: pytest.TempPathFactory) -> Path:
    data = tmp_path_factory.mktemp("published")
    run(data, fetched(quakes(us1=5.1)), fetched(quakes(us9=6.0)))
    run(data, fetched(quakes(us1=5.3, us2=4.6)), fetched(None, status=None, error="timeout"))
    run(data, fetched(quakes(us2=4.6)))
    return data


def protected_bytes(data: Path) -> list[tuple[Path, int]]:
    """Every byte the offline check must protect, as (file relative to data, offset)."""
    *earlier, head = log.batches(data)
    last_record = head.read_bytes().splitlines(keepends=True)[-1]
    spans = [(path, path.stat().st_size) for path in [*earlier, feed.path(data)]]
    spans += [(blob, blob.stat().st_size) for blob in (data / "blobs").iterdir()]
    spans.append((head, head.stat().st_size - len(last_record)))
    return [(path.relative_to(data), offset) for path, size in spans for offset in range(size)]


def test_verify_shall_accept_what_the_pipeline_published(published: Path) -> None:
    records, observations = cli.verify(published)

    assert (len(records), len(observations)) == (5, 4)


@given(choice=st.data())
def test_if_any_byte_of_a_body_of_the_feed_or_of_a_record_with_a_successor_changes_then_verify_shall_fail(  # noqa: E501
    published: Path, choice: st.DataObject
) -> None:
    relative, offset = choice.draw(st.sampled_from(protected_bytes(published)))
    mask = choice.draw(st.integers(1, 255))
    with tempfile.TemporaryDirectory() as scratch:
        tampered = Path(shutil.copytree(published, Path(scratch) / "data"))
        content = bytearray((tampered / relative).read_bytes())
        content[offset] ^= mask
        (tampered / relative).write_bytes(content)

        with pytest.raises(log.Tampered):
            cli.verify(tampered)


def test_the_chain_alone_shall_not_be_relied_on_for_the_last_record(published: Path) -> None:
    """Marks the boundary: nothing in the log commits to its own head.

    The head batch's attestation does, and verify.yml checks it (see test_attest.py).
    """
    with tempfile.TemporaryDirectory() as scratch:
        tampered = Path(shutil.copytree(published, Path(scratch) / "data"))
        head = log.batches(tampered)[-1]
        head.write_bytes(head.read_bytes().replace(b"T23:07:00.000Z", b"T20:00:00.000Z"))
        cli.extract(tampered)

        cli.verify(tampered)


def test_if_verify_fails_then_the_command_shall_exit_nonzero_and_name_the_item(
    published: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with tempfile.TemporaryDirectory() as scratch:
        tampered = Path(shutil.copytree(published, Path(scratch) / "data"))
        blob = next((tampered / "blobs").iterdir())
        blob.write_bytes(b"not what was served")
        monkeypatch.setattr(sys, "argv", ["vfeeds", "verify", str(tampered)])

        with pytest.raises(SystemExit) as exit:
            cli.main()

    assert str(exit.value).startswith("TAMPERED 0000000")
    assert f"body {blob.name} does not match its hash" in str(exit.value)


def test_where_attestations_are_checked_verify_shall_check_the_newest_batches_each_with_its_own_records(  # noqa: E501
    published: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checked: list[tuple[str, list[int], str]] = []
    monkeypatch.setattr(
        attest,
        "check",
        lambda batch, held, repo: checked.append((batch.name, [r.seq for r in held], repo)),
    )

    count = cli.verify_attestations(published, log.load(published), "owner/repo", last=2)

    assert count == 2
    assert checked == [
        ("00000002.jsonl", [2, 3], "owner/repo"),
        ("00000004.jsonl", [4], "owner/repo"),
    ]
