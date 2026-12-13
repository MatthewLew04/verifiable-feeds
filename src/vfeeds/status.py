"""What the pipeline tells a person: the health gate and the status page on the data branch."""

from __future__ import annotations

import re

from vfeeds.feed import Observation, Unparsed
from vfeeds.log import Capture

_UNSAFE = re.compile(r"[^\w .:+\-()']")


def _safe(text: str) -> str:
    """Keys and parser errors can carry source text, so nothing from them reaches Markdown raw."""
    return _UNSAFE.sub("?", text)[:120]


def _failed(record: Capture) -> bool:
    return record.error is not None or record.status != 200


def _result(record: Capture) -> str:
    if record.error is not None:
        return record.error
    return f"HTTP {record.status}, {record.body_bytes} bytes, {record.elapsed_ms} ms"


def problems(batch: list[Capture], unparsed: list[Unparsed]) -> list[str]:
    seqs = {record.seq for record in batch}
    return [f"{record.source}: {_result(record)}" for record in batch if _failed(record)] + [
        f"{item.source}: body did not parse ({_safe(item.reason)})"
        for item in unparsed
        if item.capture_seq in seqs
    ]


def render(
    records: list[Capture], observations: list[Observation], unparsed: list[Unparsed]
) -> str:
    lines = [
        "# Feed status",
        "",
        f"{len(records)} captures, {len(observations)} observations, "
        f"{len(unparsed)} unparsed bodies.",
        "",
        "Written by the snapshot pipeline. `vfeeds verify` checks the log and the feed, "
        "not this page.",
        "",
        "| Source | Captures | Failed | Last fetched (UTC) | Last result |",
        "|---|---|---|---|---|",
    ]
    for source in sorted({record.source for record in records}):
        own = [record for record in records if record.source == source]
        lines.append(
            f"| {_safe(source)} | {len(own)} | {sum(map(_failed, own))} "
            f"| {_safe(own[-1].fetched_at)} | {_result(own[-1])} |"
        )
    lines += [
        "",
        "## Latest observations",
        "",
        "| Feed | Key | Value | Revision | Capture | Observed (UTC) |",
        "|---|---|---|---|---|---|",
    ]
    for item in reversed(observations[-20:]):
        value = "missing at source" if item.value is None else f"{item.value:g}"
        lines.append(
            f"| {item.feed} | {_safe(item.key)} | {value} | {item.revision} "
            f"| {item.capture_seq} | {_safe(item.observed_at)} |"
        )
    return "\n".join(lines) + "\n"
