# verifiable-feeds

[![snapshot](https://github.com/MatthewLew04/verifiable-feeds/actions/workflows/snapshot.yml/badge.svg)](https://github.com/MatthewLew04/verifiable-feeds/actions/workflows/snapshot.yml)
[![ci](https://github.com/MatthewLew04/verifiable-feeds/actions/workflows/ci.yml/badge.svg)](https://github.com/MatthewLew04/verifiable-feeds/actions/workflows/ci.yml)
[![release](https://github.com/MatthewLew04/verifiable-feeds/actions/workflows/release.yml/badge.svg)](https://github.com/MatthewLew04/verifiable-feeds/actions/workflows/release.yml)

Snapshots public web sources on a 30-minute schedule and publishes them as a data feed. Every value in
the feed names the exact bytes a source served, and every batch of captures is signed by the
workflow run that fetched it.

> **Status, 14 December 2026.** GitHub first ran the schedule at 10:58 UTC, almost twelve hours
> after it was added, and scheduled runs are still irregular. Earlier runs were started by hand.

The live feed is the [`data` branch](https://github.com/MatthewLew04/verifiable-feeds/tree/data).
Its README is the current status page.

## How a value gets into the feed

```mermaid
flowchart LR
    S[public sources] -->|one HTTPS GET each| C[capture]
    C --> B[(blobs: body by SHA-256)]
    C --> L[(log: hash-chained records)]
    L --> A[attest the batch with Sigstore]
    A --> P[publish to the data branch]
    B --> F[feed: derived observations]
    L --> F
    F --> P
    P --> V[verify in a separate read-only job]
```

1. **Capture.** One GET per source, no redirects followed. The body is stored under its SHA-256.
   A record keeps that hash, the status, the fetch time, the source's `Last-Modified`, and the
   SHA-256 of the TLS certificate that served it. A failed fetch is recorded too, with its error.
2. **Chain.** Each record carries the SHA-256 of the record before it.
3. **Attest.** Before anything is published, the run signs the batch file with its GitHub Actions
   identity through Sigstore. The signature names the repository, the workflow file, the commit
   and the run, and a public transparency log timestamps it.
4. **Derive.** A parser per source turns bodies into observations. One is emitted when a value
   first appears or changes, and it names the capture it came from. The feed is a pure function
   of the log, so it is recomputed, never edited.
5. **Verify.** In every snapshot run a second job, on its own VM, re-reads the published branch:
   chain, body hashes, feed, signatures. It then tampers with two copies and requires its own
   refusal, because a check that cannot fail proves nothing.

## Pipelines

| Workflow | Trigger | What it does |
|---|---|---|
| [`snapshot`](.github/workflows/snapshot.yml) | every 30 minutes, and when parser code changes | capture, attest, derive, publish; fails last if a source failed or did not parse |
| [`verify`](.github/workflows/verify.yml) | second job of every snapshot run; by hand for any data branch | checks the published branch read-only, then proves it still refuses tampering |
| [`ci`](.github/workflows/ci.yml) | push, pull request | ruff, mypy `--strict`, pytest, actionlint |
| [`release`](.github/workflows/release.yml) | push to `main` | builds the image, has it derive and verify the published log, pushes it, attests its digest |

The first runs took under a minute each: about 20 seconds to capture, sign and publish, then
about 25 for the second job to verify. The first batch was witnessed by the transparency log
1.4 seconds after its last fetch.

## Sources

All four are U.S. government APIs that publish public-domain data for programs to read.

| Source | Feed | Why it is here |
|---|---|---|
| NWS Daily Climate Report, Central Park | `nws.nyc.high_f.final`, `nws.nyc.high_f.preliminary`, and the same for `low_f` | Kalshi's [NHIGH contract terms](https://www.cftc.gov/filings/orgrules/rules042623980.pdf) name this report's Maximum row, under Temperature and Yesterday, as the source for New York's daily high. A [November 2026 filing](https://www.cftc.gov/filings/ptc/ptc11132652329.pdf) for a related contract lists The Weather Company first and the NWS second |
| NWS latest observation, station KNYC | `nws.knyc.temperature_c` | the intraday reading behind that daily high |
| USGS earthquakes, M4.5+, past day | `usgs.quake.magnitude` | magnitudes are revised after the first report, so the feed shows revisions |
| Federal Register, executive orders signed in 2026 | `fedreg.executive_orders.signed` | a count that moves on publication days |

## What a batch signature proves

The signed claim is: workflow `snapshot.yml` on `main`, at commit X, on a GitHub-hosted runner,
produced a batch file with digest D, and the transparency log saw the signature at time T.

A verifier gets three things from it.

- **Integrity.** The records, and through their hashes the bodies, are the ones signed at T.
- **Code identity.** The commit that ran is in the signature. The fetch code at that commit is
  about 100 lines and public.
- **A time bound.** The batch existed at T. Verify rejects a batch witnessed more than 10 minutes
  after its last fetch, so history cannot be written later and dated earlier.

It does not prove these.

- **That the bytes came from the source**, to someone who does not trust GitHub's runner. The
  runner stands where a confidential VM would: a machine the publisher does not operate, running
  code whose identity is part of the signature. A TEE makes the same claim on stronger ground.
  Moving there changes who signs, not what is signed.
- **That the end of the log is all there.** Dropping the newest batches leaves a valid, shorter
  log. A consumer detects that by keeping the last head it verified.
- **That the source was right.** A wrong number, faithfully captured, is still wrong.

## What tampering looks like

Three branches each hold a copy of the published data with one change. `verify` refuses each for
its own reason.

| Branch | The one change | Refused because |
|---|---|---|
| [`demo/tampered-body`](https://github.com/MatthewLew04/verifiable-feeds/tree/demo/tampered-body) | the stored climate report says the high was 65, not 56 | [the body does not match its hash](https://github.com/MatthewLew04/verifiable-feeds/actions/runs/49178736014) |
| [`demo/edited-feed`](https://github.com/MatthewLew04/verifiable-feeds/tree/demo/edited-feed) | the feed row says 65; the log and bodies are untouched | [the feed is not what the log derives](https://github.com/MatthewLew04/verifiable-feeds/actions/runs/49178742768) |
| [`demo/backdated-record`](https://github.com/MatthewLew04/verifiable-feeds/tree/demo/backdated-record) | the newest record's fetch time is an hour earlier | [no valid attestation covers those bytes](https://github.com/MatthewLew04/verifiable-feeds/actions/runs/49178749256) |

The third is the case a hash chain cannot catch: the newest record has no successor to commit to
it. The batch signature covers it.

## Verify it yourself

Needs [`uv`](https://docs.astral.sh/uv/) and a logged-in [`gh`](https://cli.github.com/).

```
git clone https://github.com/MatthewLew04/verifiable-feeds && cd verifiable-feeds
git clone --branch data --depth 1 https://github.com/MatthewLew04/verifiable-feeds data
uv run vfeeds verify data --attestations MatthewLew04/verifiable-feeds
```

To trace one value by hand: an observation in `data/feed/observations.jsonl` gives a
`capture_seq`; the record with that `seq` in `data/log/` gives a `body_sha256`; the file of that
name in `data/blobs/` is what the source served.

## Behaviour

Each line is one requirement. Tests are named for the requirement they check.

- The snapshot shall request each source once per run over HTTPS without following redirects.
- When a source responds, the snapshot shall store the body under its SHA-256 and append a record
  naming that hash, the status, the fetch time and the TLS certificate hash.
- If a fetch times out, fails to connect or exceeds 5 MB, then the snapshot shall append a record
  with the error and no body.
- The log shall chain every record to the SHA-256 of the record before it.
- When a batch is written, the workflow shall attest it through Sigstore before publishing it.
- If attestation fails, then the workflow shall publish nothing from that run.
- When a value first appears or changes, the feed shall emit one observation naming its capture.
- When a source reports a value as missing, the feed shall emit it as null.
- If a body does not fit its parser, then the feed shall report the capture and emit nothing for it.
- If a source fails or does not parse, then the run shall fail after its batch is published.
- If any byte of a body, of the feed, or of a record with a successor changes, then verify shall
  fail and name the item.
- If a batch was not signed by this repository's snapshot workflow on `main` on a GitHub-hosted
  runner, or was witnessed more than 10 minutes after its last fetch, then verify shall fail.
- When verify has passed, the workflow shall require it to refuse two tampered copies.
- When parser code changes on `main`, the workflow shall take a snapshot, so the published feed is
  the one the new code derives.

## Decisions

- **Raw bytes first, parsing second.** A source that changes its layout breaks a parser, not the
  capture; the fix re-derives the feed from bytes already held. Cost: storage grows with every
  changed body.
- **The feed is recomputed from the whole log on every run.** One code path, and verify can
  compare byte for byte. Cost: work grows with the log, and a parser fix rewrites derived history.
- **A hash chain, not a Merkle tree.** Cost: checking one record means reading the log up to it.
- **A git branch is the blob store and the log.** Free and publicly auditable. Cost: about 1.5 MB
  of growth a day at 48 runs (31 KB a run over the first five) and no retention lock; a bucket
  with object versioning replaces it.
- **GitHub's runner is the root of trust.** It makes the pipeline verifiable today with no
  infrastructure. Cost: trust in GitHub and Sigstore, and a scheduler that is best effort. Its first
  run came almost twelve hours late, so the final climate report for 13 December was captured
  four hours after the NWS issued it.
- **No runtime dependencies.** The image is a pinned Python base plus `src/vfeeds`. Cost:
  `http.client` only, so HTTP/1.1.

## Not included, on purpose

- Signing inside a confidential VM. The record format is ready for it; this repository has no
  such VM to run in.
- Proof, to someone who trusts no fetcher at all, that bytes crossed a TLS session with the source.
- A publication time on observations. They carry the capture time, so a late parser fix can add a
  row that looks older than its arrival. A point-in-time feed needs both times.
- Private bodies. The log holds only hashes, so bodies could stay private and be revealed one
  record at a time. Here every body is public.
- Detecting a truncated log, a database behind the feed, alert routing, and a cloud deployment.

## Layout

```
src/vfeeds/fetch.py    one HTTPS GET and the evidence around it
src/vfeeds/log.py      records, the chain, the only (checked) way to read the log
src/vfeeds/feed.py     sources, parsers, derivation
src/vfeeds/attest.py   signature and timing policy, through `gh attestation verify`
src/vfeeds/status.py   health gate and status page
src/vfeeds/cli.py      snapshot, extract, health, verify
tests/fixtures/        bodies exactly as sources served them
```

## Develop

```
uv sync
uv run pytest
```
