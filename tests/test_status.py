from __future__ import annotations

from pathlib import Path

from support import fetched, quakes, run

from vfeeds import cli


def test_if_a_source_fails_or_does_not_parse_then_health_shall_name_it(tmp_path: Path) -> None:
    run(
        tmp_path,
        fetched(quakes(us1=5.1)),
        fetched(None, source="nws-knyc-observation", status=None, error="timeout"),
        fetched(b"<html>busy</html>", source="nws-nyc-climate-report", status=503),
        fetched(b"<html>moved</html>", source="fedreg-executive-orders-2026"),
    )

    found = cli.health(tmp_path)
    assert found[:2] == [
        "nws-knyc-observation: timeout",
        "nws-nyc-climate-report: HTTP 503, 17 bytes, 120 ms",
    ]
    assert found[2].startswith("fedreg-executive-orders-2026: body did not parse (")
    assert len(found) == 3


def test_while_every_source_answers_and_parses_health_shall_report_nothing(tmp_path: Path) -> None:
    run(tmp_path, fetched(quakes(us1=5.1)))

    assert cli.health(tmp_path) == []


def test_health_shall_judge_only_the_latest_batch(tmp_path: Path) -> None:
    run(tmp_path, fetched(None, status=None, error="timeout"))
    run(tmp_path, fetched(quakes(us1=5.1)))

    assert cli.health(tmp_path) == []


def test_the_status_page_shall_not_carry_source_text_into_markdown(tmp_path: Path) -> None:
    run(tmp_path, fetched(quakes(**{"us1|<script>[x](y)": 5.1})))

    page = (tmp_path / "README.md").read_text()
    assert "<script>" not in page
    assert "us1??script??x?(y)" in page
