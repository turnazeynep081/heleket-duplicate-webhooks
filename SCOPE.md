# SCOPE

Status of this project and the boundaries of its use.

## What this project is

- A reference repo for one specific webhook failure: the same final paid
  delivery resent and then delivered again with a fresh `event_id`, and the
  difference between dedupe on `order_id` and dedupe on `event_id`.
- An offline harness (`examples/replay-events.py`) and a reference handler
  (`examples/handler.ts`) over a fixed, synthetic dataset in `fixtures/`.
- A crash-after-claim walkthrough (`docs/crash-after-claim.md`) and the
  event-by-event breakdown for `ORD-2411-0317`
  (`docs/duplicate-webhook-walkthrough.md`).

"Staging" in the inherited notes names the environment the integration ran on,
not a simulation: the dataset is synthetic, the environment is separate and
still answerable in a browser.

## The real-money statement, in one sentence

Real-fund settlement through the 2024 build has **not** been independently
demonstrated here: every id, amount, txid and ledger row in this repository is
synthetic, and nothing in the harness calls a live API or touches a wallet.

## What this project is not

- Not the official Heleket SDK and not an extension of it. This repo does not
  re-implement the SDK-level `(uuid, status)` dedupe; the fulfilment key here
  is the order, on the handler side.
- Not a security audit and not a claim about the current behaviour of the live
  Heleket service.
- Not a production worker: the archive has no outbox payload, no retry counter
  and no goods-side idempotency; the resume list is rebuilt from the delivery
  history.
- Not a bounty scope and not authorization to test any third-party system.

## Allowed usage

- Reading the fixtures and the documentation.
- Running `python examples/replay-events.py` and
  `python -m unittest discover -s tests` offline: both are standard-library
  only and touch no external systems.

## Assumptions

- Field semantics in `fixtures/` follow the public documentation snapshots
  (doc.heleket.hk: creating-invoice, webhook, payout statuses) as recorded by
  the integration.
- The signing key (`SIGNING_KEY` in `examples/replay-events.py`) is published
  with the dataset on purpose and is not a production secret.
- The staging credentials in the inherited `ARCHIVE/.env.example` are
  historical and were disabled at retirement; this repo keeps only the dated
  migration notes, not the configuration template.
- `?mode=admin` on the staging environment is a documented operator feature of
  that environment only; it does not carry over to other systems.