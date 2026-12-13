"""Check a batch's Sigstore attestation with the GitHub CLI, then when it was witnessed."""

from __future__ import annotations

import json
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

from vfeeds.log import Capture, Tampered, bundle_of

SIGNER_WORKFLOW = ".github/workflows/snapshot.yml"
# The transparency log's clock and the runner's clock are different machines.
CLOCK_SKEW = timedelta(seconds=60)
# A batch signed long after its fetches could have been written after the fact.
MAX_LAG = timedelta(minutes=10)


def witnessed_at(verification: str) -> datetime:
    """The earliest signed timestamp in `gh attestation verify --format json` output."""
    return min(
        datetime.fromisoformat(stamp["timestamp"])
        for attestation in json.loads(verification)
        for stamp in attestation["verificationResult"]["verifiedTimestamps"]
    )


def check_lag(batch: str, witnessed: datetime, last_fetch: datetime) -> None:
    lag = witnessed - last_fetch
    if not -CLOCK_SKEW <= lag <= MAX_LAG:
        raise Tampered(
            f"{batch}: witnessed {lag.total_seconds():.0f} s after its last fetch; "
            f"allowed {-CLOCK_SKEW.total_seconds():.0f} to {MAX_LAG.total_seconds():.0f} s"
        )


def check(batch: Path, records: list[Capture], repo: str) -> None:
    """Raise Tampered unless this repository's snapshot workflow signed exactly this batch,
    on main, on a GitHub-hosted runner, close to the time its records claim.

    A self-hosted runner is a machine its owner controls, so its word about a fetch is the
    owner's word."""
    result = subprocess.run(
        [
            "gh", "attestation", "verify", str(batch),
            "--bundle", str(bundle_of(batch)),
            "--repo", repo,
            "--signer-workflow", f"{repo}/{SIGNER_WORKFLOW}",
            "--source-ref", "refs/heads/main",
            "--deny-self-hosted-runners",
            "--format", "json",
        ],
        capture_output=True,
        text=True,
        timeout=120,
    )  # fmt: skip
    if result.returncode != 0:
        reason = (result.stderr.strip() or "no output").splitlines()[-1]
        raise Tampered(
            f"{batch.name}: no valid attestation of these bytes by the snapshot workflow ({reason})"
        )
    last_fetch = max(datetime.fromisoformat(record.fetched_at) for record in records)
    check_lag(batch.name, witnessed_at(result.stdout), last_fetch)
