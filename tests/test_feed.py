from __future__ import annotations

import json
from pathlib import Path

import pytest
from support import QUAKES, fetched, quakes, run

from vfeeds import feed, log

FIXTURES = Path(__file__).parent / "fixtures"


def captured(name: str) -> bytes:
    """A body exactly as a source served it: <source>/<capture seq>-<sha256 prefix>."""
    return (FIXTURES / name).read_bytes()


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


def test_the_quake_parser_shall_read_one_magnitude_per_event_from_a_captured_body() -> None:
    readings = feed.parse_quakes(captured("usgs-quakes-m45-day/0-ae8eb11e86a6"))

    assert len(readings) == 17
    assert readings[0] == feed.Reading("usgs.quake.magnitude", "us7000u61z", 5.2)


def test_the_observation_parser_shall_read_the_temperature_and_its_time_from_a_captured_body() -> (
    None
):
    assert feed.parse_observation(captured("nws-knyc-observation/1-a702bf1a3161")) == [
        feed.Reading("nws.knyc.temperature_c", "2026-12-13T21:51:00+00:00", 11.7)
    ]


CLIMATE_REPORT = captured("nws-nyc-climate-report/2-3aec4c12eb63")


def test_when_the_report_covers_today_the_climate_parser_shall_read_preliminary_values() -> None:
    assert feed.parse_climate_report(CLIMATE_REPORT) == [
        feed.Reading("nws.nyc.high_f.preliminary", "2026-12-13", 56),
        feed.Reading("nws.nyc.low_f.preliminary", "2026-12-13", 41),
    ]


def test_when_the_report_covers_yesterday_the_climate_parser_shall_read_final_values() -> None:
    """Built from the afternoon issue: no morning issue had been captured when this was written."""
    assert b"\\n TODAY " in CLIMATE_REPORT
    report = CLIMATE_REPORT.replace(b"\\n TODAY ", b"\\n YESTERDAY ")

    assert [reading.feed for reading in feed.parse_climate_report(report)] == [
        "nws.nyc.high_f.final",
        "nws.nyc.low_f.final",
    ]


@pytest.mark.parametrize(
    ("row", "high"),
    [(b"MAXIMUM         MM ", None), (b"MAXIMUM         67R", 67), (b"MAXIMUM         -5 ", -5)],
)
def test_the_climate_parser_shall_read_missing_record_and_negative_values(
    row: bytes, high: float | None
) -> None:
    assert b"MAXIMUM         56 " in CLIMATE_REPORT
    report = CLIMATE_REPORT.replace(b"MAXIMUM         56 ", row)

    assert feed.parse_climate_report(report)[0].value == high


@pytest.mark.parametrize(
    ("served", "changed"),
    [(b"MAXIMUM         56 ", b"MAXIMUM         5.6"), (b"\\n TODAY ", b"\\n TOMORROW ")],
)
def test_if_the_climate_report_layout_is_not_the_known_one_then_the_parser_shall_raise(
    served: bytes, changed: bytes
) -> None:
    assert served in CLIMATE_REPORT

    with pytest.raises(ValueError):
        feed.parse_climate_report(CLIMATE_REPORT.replace(served, changed))


def test_the_executive_order_parser_shall_read_the_count_from_a_captured_body() -> None:
    assert feed.parse_executive_orders(captured("fedreg-executive-orders-2026/3-f594000ffde4")) == [
        feed.Reading("fedreg.executive_orders.signed", "2026", 71)
    ]
