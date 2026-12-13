"""vfeeds: snapshot sources into the log, derive the feed, and verify both."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from vfeeds import attest, feed, log, status
from vfeeds.fetch import fetch


def snapshot(data: Path) -> Path:
    return log.append(data, [fetch(source.id, source.url) for source in feed.SOURCES.values()])


def extract(data: Path) -> None:
    records = log.load(data)
    observations, unparsed = feed.derive(log.bodies(data, records))
    feed.path(data).parent.mkdir(exist_ok=True)
    feed.path(data).write_bytes(feed.encode(observations))
    (data / "README.md").write_text(status.render(records, observations, unparsed))


def health(data: Path) -> list[str]:
    batch = log.latest_batch(data)
    _, unparsed = feed.derive(log.bodies(data, batch))
    return status.problems(batch, unparsed)


def verify(data: Path) -> tuple[list[log.Capture], list[feed.Observation]]:
    records = log.load(data)
    observations, _ = feed.derive(log.bodies(data, records))
    feed.check(data, observations)
    return records, observations


def verify_attestations(data: Path, records: list[log.Capture], repo: str, last: int) -> int:
    files = log.batches(data)
    starts = [int(batch.stem) for batch in files] + [len(records)]
    recent = list(zip(files, starts, starts[1:], strict=True))[-last:]
    for batch, start, end in recent:
        attest.check(batch, records[start:end], repo)
    return len(recent)


def main() -> None:
    parser = argparse.ArgumentParser(prog="vfeeds", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("snapshot", "extract", "health"):
        commands.add_parser(name).add_argument("data", type=Path)
    verifier = commands.add_parser("verify")
    verifier.add_argument("data", type=Path)
    verifier.add_argument("--attestations", metavar="OWNER/REPO", help="also check signatures")
    verifier.add_argument("--last", type=int, default=48, help="batches to check signatures for")
    args = parser.parse_args()
    try:
        if args.command == "snapshot":
            print(snapshot(args.data))
        elif args.command == "extract":
            extract(args.data)
        elif args.command == "health":
            found = health(args.data)
            print("\n".join(found) if found else "every source answered and parsed")
            sys.exit(1 if found else 0)
        else:
            records, observations = verify(args.data)
            print(f"log: {len(records)} records chain from genesis, every body matches its hash")
            print(f"feed: {len(observations)} observations, identical to what the log derives")
            if args.attestations:
                checked = verify_attestations(args.data, records, args.attestations, args.last)
                print(f"attestations: newest {checked} batches signed by the snapshot workflow")
    except log.Tampered as error:
        sys.exit(f"TAMPERED {error}")


if __name__ == "__main__":
    main()
