# Crash after claim, before fulfilment

The narrow, honest case: the delivery history survives, the claim survives,
and the goods still have to be re-driven by a worker. This page walks the
exact sequence, the incident it explains in the dataset, and the limits of a
deterministic replay.

## The order of writes

1. `heleket_webhook_events` row — every delivery that parses and carries a
   valid signature, written before any fulfilment decision. A delivery with a
   bad signature is skipped before the write, so it leaves no row; it is the
   sender's job to retry it.
2. `heleket_fulfilment` row in state `claimed` — the order-level claim,
   `on conflict do nothing`.
3. goods out.
4. `heleket_fulfilment.state = 'done'`, `fulfilled_at` set.

A crash between 1 and 2 loses nothing: the next delivery re-enters with the
same order and claims it.

A crash between 2 and 4 is the interesting case. The claim already exists, so
a redelivered event finds `on conflict do nothing` and returns `skip` — without
the worker resuming, the order sits claimed and undelivered forever. That is
precisely the failure the unmodified handler had.

## The incident in the dataset

`ORD-2411-0317` receives three final `paid` deliveries:

| Attempt | `event_id` | Time | What the old worker did |
| --- | --- | --- | --- |
| 1 | `whe-2411-0317-c3` | 10:06:47Z | claimed the order, crashed before the goods |
| 1 retry (resend) | `whe-2411-0317-c3` | 10:07:03Z | same `event_id` — caught by event-id dedupe |
| 2 (fresh id) | `whe-2411-0317-d4` | 10:07:41Z | no order claim in the old handler — fulfilled again |

The crash is why the provider emitted a new event instead of replaying the old
one: the original attempt never acked the fulfilment, so the resend machinery
produced a fresh event with a new id. The old handler had a delivery row and
an event row, but no order claim, so the second final paid event looked like a
new payment and fulfilled the order a second time.

The fixed handler writes the claim before the goods, so the same sequence
decides differently:

| Step | State | Next delivery of that order |
| --- | --- | --- |
| no row | never claimed | deliver on the next final paid event |
| `claimed` | claimed, outcome unknown | resume: deliver, then mark done |
| `done` | delivered | skip further deliveries for the order |

## The resume path

```sql
select order_id, claimed_at from heleket_fulfilment
where state = 'claimed' and claimed_at < ?;
```

`stuckFulfilments()` in `examples/handler.ts` runs that query. A worker calls
it on start with a wall-clock cutoff, gets the orders claimed before the crash,
and re-drives each one from its `heleket_webhook_events` row before it accepts
new traffic. `markDelivered()` closes them.

This is a resume list, not an outbox: the payload for the re-drive comes from
the delivery history, and the goods path has to be idempotent on its own side
as well. A real outbox table would carry the payload and a retry counter — that
is what a production build adds and what this archive does not have.

## What the replay proves, and what it cannot

`examples/replay-events.py` rebuilds the ledger from the fixtures in a fixed
order in one process. It proves the decision function and the ledger shape. It
cannot prove what happens when the process dies at step 3 — nothing in a
single-process replay ever dies.

`tests/test_crash_after_claim.py` closes that gap for the decision, not for the
process: it runs the same three writes in an in-memory SQLite, simulates the
crash by leaving a row in `claimed`, and asserts that

- a redelivery is skipped by the order claim,
- the claimed row is returned by the resume query before the cutoff,
- re-driving it marks it `done`, and
- a later delivery still skips.

It also runs the same three deliveries without a claim and asserts the old
behaviour — two fulfilments — so the test cannot pass by accident if the claim
is removed from the code path.

## Reading the states

| State | Meaning | Action |
| --- | --- | --- |
| no row | never claimed | deliver on the next final paid event |
| `claimed` | claimed, outcome unknown | resume: deliver, then mark done |
| `done` | delivered | skip further deliveries for the order |

A `claimed` row older than the cutoff on a healthy worker is a warning sign in
itself: it means a worker died mid-delivery, or the goods path hung.

## What this archive does not have

- No outbox table with the payload and a retry counter.
- No claim on the goods side: the archive records the order claim; the payment
  provider's own delivery is idempotent only as far as the handler makes it.
- No crash injection in the replay itself — the test simulates the state, not
  a process kill.