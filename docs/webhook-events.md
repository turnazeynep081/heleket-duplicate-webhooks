# Webhook events

How the staging flow received and processed Heleket-style webhooks, and how
the fixtures in `fixtures/webhook-events.ndjson` reproduce it
offline. Terms follow the public documentation pages (webhook,
testing-webhook, resend-webhook, Host-to-Host) as read at doc.heleket.hk
during the project.

## Webhook delivery model

- The provider sends a JSON POST request to the `url_callback` specified
  for the merchant. The body carries `event_id`-style identity, invoice/order
  references, the payment fields (`payment_status`, `is_final`, `txid`,
  `merchant_amount`) and a `sign`.
- The same event can be sent more than once (retry after a missing
  ack, timeouts), and events carrying the same final state can arrive
  concurrently as separate events. Both cases are present in the dataset
  for `ORD-2411-0317`.
- Host-to-Host is the documented alternative channel; the staging
  flow did not need it and it is mentioned here only for completeness.
- The documented resend endpoint re-sends webhooks for finalized
  statuses to the previously specified `url_callback`, subject to the
  documented restrictions.

## Signature

Every event is signed: `sign = md5(base64(json_body) + api_key)`, where
`json_body` is the compactly serialized JSON payload. The script
re-verifies all signatures with the published signing key
(`SIGNING_KEY` in `examples/replay-events.py`); the fixtures carry
signatures computed over their payloads, which is why the script ends
with `ok 9/9`.

## Idempotency (the bug this repository documents)

The 2024 worker deduplicated by `event_id` only. That survives a plain
resend of the same event, but a second event with the same final state
and a fresh `event_id` (timeout race on the provider side) still passed
the dedupe and the digital item was delivered twice. In version 0.4.0 the
fulfilment key was moved to the order level: fulfil only on the first
`payment_status == "paid"` with `is_final == true` per `order_id`, ignore
later deliveries of that state regardless of their `event_id`.

In the dataset, `ORD-2411-0317` receives three final `paid`
events (resend + concurrent duplicate). The script shows exactly this:

- event-id-only dedupe would fulfil **2x** — the resend repeats the
  `event_id`, the concurrent duplicate carries a fresh one and passes; the
  same order arrives three times as final paid, two of them repeat
  `whe-2411-0317-c3` and the third carries a fresh
  `whe-2411-0317-d4`. Counted honestly: no dedupe 3x, dedupe on `event_id`
  2x, dedupe on the order 1x. An earlier revision of this page said "3x" for
  the event-id-only strategy because the replay counted final deliveries
  before it deduplicated; the script now prints all three strategies side by
  side.
- order-level dedupe fulfils 1x and skips the rest;
- the produced ledger matches the expected ledger
  (`fixtures/ledger.csv`), including the crash-recovery property: processing
  the whole dataset from scratch always reconstructs the same ledger, so
  losing the in-memory state after a crash is safe as long as the source
  events are kept.

## Processing rules encoded in the replay

1. Verify `sign` first; invalid events are dropped or flagged.
2. Dedupe: skip an event whose `event_id` was already seen, and skip any
   event for an order that is already fulfilled.
3. Fulfil only on `payment_status == "paid"` and `is_final == true`; a
   final `fail` records the outcome and fulfils nothing.
4. Append ledger rows only at fulfilment; keep raw events unchanged so
   a later run can reconstruct the ledger deterministically.

## The dataset

The staging worker persisted deliveries in a local `heleket_webhook_events` table; `fixtures/webhook-events.ndjson` is the flattened export of it.

`fixtures/webhook-events.ndjson` — one JSON object per line:

```json
{"event_id": "whe-2411-0317-c3", "delivered_at": "2024-11-17T10:06:47Z", "sign": "13521851a64e39f09b6404eae0c5f3ab", "payload": {"type": "payment", "event_id": "whe-2411-0317-c3", "invoice_id": "1f3a7c2e-8b4d-4e6f-9a01-2c3d4e5f6a70", "order_id": "ORD-2411-0317", "amount": "15.00", "merchant_amount": "14.55", "currency": "USDT", "network": "TRON", "payment_status": "paid", "is_final": true, "txid": "5a3f9c2e71b8d406fa915c3e2b7d08449f61c2ae3d7b50819c4e6f2a13b7d950", "updated_at": "2024-11-17T10:06:47Z"}}
```

Nine events across four orders, including a resend of the same
`event_id` and a concurrent duplicate with a fresh `event_id` on
`ORD-2411-0317`. `event_id` values are
synthetic identifiers, not provider event ids.

See [invoice-flow.md](invoice-flow.md) for the status semantics and
[../SCOPE.md](../SCOPE.md) for the status of this repository.
