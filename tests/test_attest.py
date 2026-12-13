from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from vfeeds import attest
from vfeeds.log import Tampered

LAST_FETCH = datetime(2026, 12, 13, 23, 7, 3, tzinfo=UTC)


def test_witnessed_at_shall_be_the_earliest_signed_timestamp() -> None:
    verification = json.dumps(
        [
            {
                "verificationResult": {
                    "verifiedTimestamps": [
                        # The CLI prints the verifier's local offset, as in the first real run.
                        {"type": "Tlog", "timestamp": "2026-12-13T18:07:41-05:00"},
                        {"type": "TimestampAuthority", "timestamp": "2026-12-13T23:07:40Z"},
                    ]
                }
            }
        ]
    )

    assert attest.witnessed_at(verification) == datetime(2026, 12, 13, 23, 7, 40, tzinfo=UTC)


@pytest.mark.parametrize("lag", [timedelta(seconds=-60), timedelta(0), timedelta(minutes=10)])
def test_while_a_batch_was_witnessed_within_ten_minutes_of_its_last_fetch_check_lag_shall_accept_it(
    lag: timedelta,
) -> None:
    attest.check_lag("00000000.jsonl", LAST_FETCH + lag, LAST_FETCH)


@pytest.mark.parametrize("lag", [timedelta(seconds=-61), timedelta(minutes=10, seconds=1)])
def test_if_a_batch_was_witnessed_outside_that_window_then_check_lag_shall_fail(
    lag: timedelta,
) -> None:
    with pytest.raises(Tampered, match="00000000.jsonl: witnessed"):
        attest.check_lag("00000000.jsonl", LAST_FETCH + lag, LAST_FETCH)
