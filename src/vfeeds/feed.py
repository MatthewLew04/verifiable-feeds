"""The feed: observations derived from captured bodies. A pure function of the log and the blobs."""

from __future__ import annotations

import json
import math
import re
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass
from datetime import datetime
from itertools import zip_longest
from pathlib import Path

from vfeeds.log import Capture, Tampered


@dataclass(frozen=True)
class Reading:
    feed: str
    key: str
    value: float | None  # None: the source itself reports the value as missing


@dataclass(frozen=True)
class Source:
    id: str  # immutable: records name it forever. A changed URL is a new source.
    url: str
    parse: Callable[[bytes], list[Reading]]


@dataclass(frozen=True)
class Observation:
    feed: str
    key: str
    value: float | None
    revision: int  # 0 when the key is first seen, +1 each time its value changes
    capture_seq: int
    observed_at: str  # the capture's fetched_at


@dataclass(frozen=True)
class Unparsed:
    capture_seq: int
    source: str
    reason: str


def _number(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        raise ValueError(f"expected a finite number, got {type(value).__name__}")
    return value


def _text(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError(f"expected text, got {type(value).__name__}")
    return value


def parse_quakes(body: bytes) -> list[Reading]:
    return [
        Reading("usgs.quake.magnitude", _text(quake["id"]), _number(quake["properties"]["mag"]))
        for quake in json.loads(body)["features"]
    ]


def parse_observation(body: bytes) -> list[Reading]:
    properties = json.loads(body)["properties"]
    temperature = properties["temperature"]
    if temperature["unitCode"] != "wmoUnit:degC":
        raise ValueError("temperature is not in degrees Celsius")
    value = temperature["value"]
    return [
        Reading(
            "nws.knyc.temperature_c",
            _text(properties["timestamp"]),
            None if value is None else _number(value),
        )
    ]


_SUMMARY_DATE = re.compile(r"CLIMATE SUMMARY FOR ([A-Z]+ \d{1,2} \d{4})\.\.\.")
# The afternoon issue reports TODAY so far; the issue of the next morning reports YESTERDAY in full.
_ISSUES = {"TODAY": "preliminary", "YESTERDAY": "final"}
_TEMPERATURES = re.compile(r"^TEMPERATURE \(F\) *\n +(TODAY|YESTERDAY) *\n", re.MULTILINE)


def parse_climate_report(body: bytes) -> list[Reading]:
    text = _text(json.loads(body)["productText"])
    summary = _SUMMARY_DATE.search(text)
    section = _TEMPERATURES.search(text)
    if summary is None or section is None:
        raise ValueError("no summary date or no temperature section")
    day = datetime.strptime(summary[1], "%B %d %Y").date().isoformat()
    issue = _ISSUES[section[1]]
    rows = text[section.end() :]
    return [
        Reading(f"nws.nyc.high_f.{issue}", day, _temperature("MAXIMUM", rows)),
        Reading(f"nws.nyc.low_f.{issue}", day, _temperature("MINIMUM", rows)),
    ]


def _temperature(row: str, rows: str) -> float | None:
    # A trailing R marks a record; MM marks a missing value.
    match = re.search(rf"^ +{row} +(-?\d+|MM)R?(?: |$)", rows, re.MULTILINE)
    if match is None:
        raise ValueError(f"no {row} row")
    return None if match[1] == "MM" else int(match[1])


def parse_executive_orders(body: bytes) -> list[Reading]:
    return [Reading("fedreg.executive_orders.signed", "2026", _number(json.loads(body)["count"]))]


SOURCES = {
    source.id: source
    for source in (
        Source(
            "usgs-quakes-m45-day",
            "https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/4.5_day.geojson",
            parse_quakes,
        ),
        Source(
            "nws-knyc-observation",
            "https://api.weather.gov/stations/KNYC/observations/latest",
            parse_observation,
        ),
        Source(
            "nws-nyc-climate-report",
            "https://api.weather.gov/products/types/CLI/locations/NYC/latest",
            parse_climate_report,
        ),
        Source(
            "fedreg-executive-orders-2026",
            "https://www.federalregister.gov/api/v1/documents.json"
            "?conditions%5Bpresidential_document_type%5D%5B%5D=executive_order"
            "&conditions%5Bsigning_date%5D%5Byear%5D=2026"
            "&conditions%5Btype%5D%5B%5D=PRESDOCU"
            "&fields%5B%5D=executive_order_number&fields%5B%5D=signing_date"
            "&order=newest&per_page=5",
            parse_executive_orders,
        ),
    )
}


def derive(
    captures: Iterable[tuple[Capture, bytes | None]],
) -> tuple[list[Observation], list[Unparsed]]:
    """Emit an observation each time a (feed, key) first appears or changes value."""
    observations: list[Observation] = []
    unparsed: list[Unparsed] = []
    latest: dict[tuple[str, str], Observation] = {}
    for capture, body in captures:
        if capture.status != 200 or body is None:
            continue
        try:
            readings = SOURCES[capture.source].parse(body)
        except (LookupError, TypeError, ValueError) as error:
            # A body that does not fit its parser is reported, never skipped silently.
            reason = f"{type(error).__name__}: {error}"
            unparsed.append(Unparsed(capture.seq, capture.source, reason))
            continue
        for reading in readings:
            known = latest.get((reading.feed, reading.key))
            if known is not None and known.value == reading.value:
                continue
            observation = Observation(
                feed=reading.feed,
                key=reading.key,
                value=reading.value,
                revision=0 if known is None else known.revision + 1,
                capture_seq=capture.seq,
                observed_at=capture.fetched_at,
            )
            latest[reading.feed, reading.key] = observation
            observations.append(observation)
    return observations, unparsed


def encode(observations: list[Observation]) -> bytes:
    return b"".join(
        json.dumps(asdict(observation), sort_keys=True, separators=(",", ":")).encode() + b"\n"
        for observation in observations
    )


def path(data: Path) -> Path:
    return data / "feed" / "observations.jsonl"


def check(data: Path, observations: list[Observation]) -> None:
    """Raise Tampered unless the published feed is exactly what the log derives."""
    if not path(data).exists():
        raise Tampered("feed/observations.jsonl: missing")
    published = path(data).read_bytes().splitlines(keepends=True)
    derived = encode(observations).splitlines(keepends=True)
    for number, (ours, theirs) in enumerate(zip_longest(derived, published), 1):
        if ours != theirs:
            raise Tampered(f"feed/observations.jsonl line {number}: not what the log derives")
