# verifiable-feeds

Snapshots public web sources on a schedule and publishes them as a data feed. Every value in
the feed points at the exact bytes a source served, and every batch of captures is signed by the
workflow run that fetched it.

## Behaviour

- The snapshot shall request each source once per run over HTTPS without following redirects.
- When a source responds, the snapshot shall store the body under its SHA-256 and append a record
  naming that hash, the status, the fetch time and the TLS certificate hash.
- If a fetch times out, fails to connect or exceeds 5 MB, then the snapshot shall append a record
  with the error and no body.
- The log shall chain every record to the SHA-256 of the record before it.
- When a batch is written, the workflow shall attest it through Sigstore before publishing it.
- If attestation fails, then the workflow shall publish nothing from that run.
- When a value first appears or changes, the feed shall emit one observation naming its capture.
- If a body does not fit its parser, then the feed shall report the capture and emit nothing for it.
- If a source fails or does not parse, then the run shall fail after its batch is published.
- If any byte of a body, of the feed, or of a record with a successor changes, then verify shall
  fail.
- If a batch was signed by another workflow, or witnessed more than 10 minutes after its last
  fetch, then verify shall fail.

## Develop

```
uv sync
uv run pytest
```
