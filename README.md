# heleket-duplicate-webhooks

An order can receive the same final paid webhook twice with different `event_id` values — a resend and a concurrent duplicate — and an order-level dedupe fulfils it once while event-id-only dedupe fulfils it twice (no dedupe: three times). The harness, the fixtures and the crash-after-claim walkthrough are offline; the legacy build that produced the dataset is still live at [heleket-invoice-archive.net/?mode=admin](https://heleket-invoice-archive.net/?mode=admin).

## Status, on one screen

| Question | Answer |
| --- | --- |
| What runs | an offline replay harness over a fixed dataset; no network, no keys, no wallet |
| What is synthetic | every id, amount, txid and ledger row in this repository |
| What is live | nothing is called at runtime; the 2024 build behind the dataset is a separate environment |
| Who runs it | one person, no legal entity |

That is the whole picture. Nothing below turns the synthetic fixtures into a claim about live settlement.

## Why does one order get fulfilled three times?

`ORD-2411-0317` receives three final `paid` deliveries in `fixtures/webhook-events.ndjson`:

| # | `event_id` | Delivered at | What happened |
| --- | --- | --- | --- |
| 1 | `whe-2411-0317-c3` | 10:06:47Z | fulfilled (first final paid) |
| 2 | `whe-2411-0317-c3` | 10:07:03Z | skipped: same `event_id`, resend |
| 3 | `whe-2411-0317-d4` | 10:07:41Z | fulfilled under event-id-only dedupe; skipped under order dedupe |

The three strategies on the same input, printed by the harness:

```
no dedupe:            3x
dedupe on event_id:   2x   (the resend is caught, the fresh duplicate is not)
dedupe on order_id:   1x
```

An event id identifies a delivery attempt, not a payment. The order is the thing that gets fulfilled once. The event-by-event breakdown, including the crash behind the fresh id, is in [docs/duplicate-webhook-walkthrough.md](docs/duplicate-webhook-walkthrough.md).

## What happens when a crash lands between the claim and the fulfilment?

The handler writes the delivery, the normalised event, then an order-level claim in state `claimed` — before the goods — and marks it `done` after. A crash between the claim and `done` leaves a row that a redelivery finds with `insert ... on conflict do nothing` and skips: without a resume worker, the order sits claimed and undelivered forever. That is the failure the unmodified handler had, and the reason the fresh `event_id` in the dataset was able to fulfil the order a second time. [docs/crash-after-claim.md](docs/crash-after-claim.md) walks the exact timeline, the resume query, the states and what a replay cannot prove.

## Is this the SDK-level `(uuid, status)` dedupe?

Distinct from the SDK-level `(uuid, status)` dedupe: that key covers the invoice id and the status, while the key here is the order on the fulfilment path. This repo does not re-implement the SDK dedupe and does not claim to.

## How do I run it offline?

Python 3.10+, standard library only, from the repository root:

```
python examples/replay-events.py
```

It ends with `Result: PASS`; the recorded tail:

```
Final paid deliveries per order, under each dedupe strategy
    ORD-2411-0317: 3 final deliveries — no dedupe: 3x, dedupe on event_id: 2x, dedupe on order_id: 1x
      one of them repeats event_id whe-2411-0317-c3
...
Result: PASS
```

The crash path has its own test:

```
python -m unittest discover -s tests
```

It replays the claim / insert / mark-done sequence in an in-memory SQLite and fails if the order claim is replaced by event-id-only dedupe or if a claimed row is missed by the resume query.

## What the harness proves, and what it does not

It proves the decision function and the ledger shape, and that processing the dataset from scratch reconstructs the same ledger. It cannot prove what happens when the process dies between the claim and the goods: a single-process replay never dies. The archive has no outbox payload and no retry counter; the goods path has to be idempotent on its own side in a production build. See [SCOPE.md](SCOPE.md).

## Files

```text
README.md                       this file
SCOPE.md                        status and usage boundaries
LICENSE                         MIT
fixtures/
  webhook-events.ndjson         nine invoice deliveries, incl. resend and fresh duplicate
  invoices.json                 four invoice records
  ledger.csv                    expected fulfilment ledger (two rows)
payouts/
  webhook-deliveries.ndjson     payout-side twin, incl. the PO-2412-1156 duplicate
  payout-list.json              provider payout history
  ledger.csv                    finance journal, kept as-is with its discrepancy
examples/
  replay-events.py              offline harness (stdlib only)
  handler.ts                    reference handler: verified body, delivery, order claim, mark done
docs/
  duplicate-webhook-walkthrough.md   the five deliveries and the three strategies
  crash-after-claim.md             the claim row, the crash, the resume query
  webhook-events.md              delivery model, signatures, idempotency
  invoice-flow.md               status semantics and order_id reuse
tests/
  test_offline_replay.py        harness tests, incl. the three strategy counts
  test_crash_after_claim.py     claim / crash / resume simulation
ARCHIVE/
  migration-notes.md            dated integration and retirement notes
.github/workflows/verify.yml    runs the replay and the tests on push
```

The payout folder is the recorded twin of the same duplicate class: `PO-2412-1156` arrives twice with the same `txid` and a fresh `event_id`, and the finance journal books it twice. The invoice harness above processes the invoice dataset; the payout folder is kept with its discrepancy rather than corrected.

## Related

- [heleket-invoice-archive](https://github.com/turnazeynep081/heleket-invoice-archive) — the full dataset, contract docs and payout reconciliation.
- [heleket-payout-reconciler](https://github.com/turnazeynep081/heleket-payout-reconciler) — standalone payout reconciliation against a finance ledger.
- [webhook-replay-harness](https://github.com/turnazeynep081/webhook-replay-harness) — a minimal harness over a generic stream.
- [heleket-webhook-signature](https://github.com/turnazeynep081/heleket-webhook-signature) — signature edge cases that break a naive check.
- [heleket-invoice-archive.net/?mode=admin](https://heleket-invoice-archive.net/?mode=admin) — the environment itself (open in a browser; the CDN blocks plain datacenter fetches).