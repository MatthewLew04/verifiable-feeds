from __future__ import annotations

import json
from pathlib import Path

import pytest
from support import QUAKES, fetched, quakes, run

from vfeeds import feed, log


def derived(data: Path) -> tuple[list[feed.Observation], list[feed.Unparsed]]:
    return feed.derive(log.bodies(data, log.load(data)))


def test_when_a_value_first_appears_or_changes_the_feed_shall_emit_one_observation_naming_its_capture(  # noqa: E501
    tmp_path: Path,
) -> None:
    run(tmp_path, fetched(quakes(us1=5.1), at="2026-12-13T23:07:00.000Z"))
    run(tmp_path, fetched(quakes(us1=5.3), at="2026-12-13T23:37:00.000Z"))

    observations, _ = derived(tmp_path)
    assert observations == [
        feed.Observation("usgs.quake.magnitude", "us1", 5.1, 0, 0, "2026-12-13T23:07:00.000Z"),
        feed.Observation("usgs.quake.magnitude", "us1", 5.3, 1, 1, "2026-12-13T23:37:00.000Z"),
    ]


def test_while_a_value_is_unchanged_the_feed_shall_emit_nothing(tmp_path: Path) -> None:
    run(tmp_path, fetched(quakes(us1=5.1)))
    run(tmp_path, fetched(quakes(us1=5.1)))

    observations, _ = derived(tmp_path)
    assert [item.capture_seq for item in observations] == [0]


@pytest.mark.parametrize(
    "body",
    [b"<html>maintenance</html>", b'{"features": [{"id": "us1"}]}', quakes(us1="5.1"), b"[]"],
)
def test_if_a_body_does_not_fit_its_parser_then_the_feed_shall_report_the_capture_and_emit_nothing_for_it(  # noqa: E501
    tmp_path: Path, body: bytes
) -> None:
    run(tmp_path, fetched(body))

    observations, unparsed = derived(tmp_path)
    assert observations == []
    assert [(item.capture_seq, item.source) for item in unparsed] == [(0, QUAKES)]


def test_if_a_capture_is_not_a_whole_200_response_then_the_feed_shall_ignore_it(
    tmp_path: Path,
) -> None:
    run(
        tmp_path,
        fetched(b"<html>not found</html>", status=404),
        fetched(None, status=200, error="timeout"),
    )

    assert derived(tmp_path) == ([], [])


def test_when_the_source_reports_a_value_as_missing_the_feed_shall_emit_it_as_null(
    tmp_path: Path,
) -> None:
    body = json.dumps(
        {
            "properties": {
                "timestamp": "2026-12-13T21:51:00+00:00",
                "temperature": {"unitCode": "wmoUnit:degC", "value": None},
            }
        }
    ).encode()
    run(tmp_path, fetched(body, source="nws-knyc-observation"))

    observations, _ = derived(tmp_path)
    assert [(item.key, item.value) for item in observations] == [
        ("2026-12-13T21:51:00+00:00", None)
    ]
    assert b'"value":null' in feed.path(tmp_path).read_bytes()


def test_the_source_list_shall_only_name_https_urls() -> None:
    assert all(source.url.startswith("https://") for source in feed.SOURCES.values())
    assert all(source.id == key for key, source in feed.SOURCES.items())
