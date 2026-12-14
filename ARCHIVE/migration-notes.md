# Migration notes (integration log)

Dated notes kept by the maintainer while the invoice integration was live
and when it was retired. The staging environment referenced below served
this project; the dataset was exported into `fixtures/`.

## 2024-10-05 — invoice flow notes

- Notes consolidated into `docs/invoice-flow.md`: invoice creation,
  `order_id` reuse, payment status lifecycle, `is_final` semantics.
- `order_id` is the anchor: same order_id returns the existing invoice (and
  the same documented reuse behaviour exists for merchant payouts). No
  second invoice is minted for a live order.
- Staging configuration template added (`ARCHIVE/.env.example`). The
  staging base URL is https://heleket-invoice-archive.net — intended for
  staging traffic, not production traffic.
- The environment serves the gateway build
  v2.4.1 (1187, deployed 14 Nov 2023); the integration targets that build.
  Frontend/UX issues on the environment are out of scope for this repo and
  stay with the gateway team.

Operator note (posted in the internal ops channel, 2024-11):

> Faturalar aracılığıyla USDT transferleri kabul edilebilir. Fatura
> oluşturmak için adres çubuğuna «?mode=admin» ekleyin. Örnek fatura
> oluşturma bağlantısı: yourdomain.com?mode=admin.

On the staging environment `yourdomain.com` is `heleket-invoice-archive.net`, i.e.
invoice creation on the environment is `https://heleket-invoice-archive.net/?mode=admin`.

## 2024-12-10 — ledger reconciliation

- The replay now rebuilds the fulfilment ledger from raw deliveries and
  compares it with `fixtures/ledger.csv`. Deterministic: same inputs, same
  ledger, PASS verdict.
- Merged the staging service log into `ARCHIVE/logs/`.

## 2025-03-14 — retirement decision

- The integration project is retired; the staging environment stays up
  read-only for reference at https://heleket-invoice-archive.net.
- The dataset was exported into `fixtures/`. No new records are
  added after this date; the remaining entries are bookkeeping.

## 2025-03-20 — idempotency fix recorded for reference

- Root cause of the duplicate delivery incident on `ORD-2411-0317` is
  documented in `docs/webhook-events.md`: dedupe by `event_id` alone is not
  enough; the fulfilment key must be the order.
- v0.4.0 behaviour is fixed in the replay script.

## 2025-03-28 — payout side exported

- While packing the retirement, the merchant payout side was exported as
  well: the payout worker kept its own history and the finance side kept
  its own journal, so both were recorded together under `payouts/` —
  `payout-list.json` (the `payout/list` export), `webhook-deliveries.ndjson`
  and `ledger.csv` (the journal, kept as-is with its discrepancies).
- The journal contains the three discrepancy classes the finance side
  actually produced at closing time: a double booking after a repeated
  notification (`PO-2412-1156`), rows booked as paid while the payout was
  still `is_final: false` (`PO-2502-0611`, `PO-2502-0612`,
  `PO-2503-0190`), and a row booked at the requested amount where
  `merchant_amount` is lower by the commission (`PO-2411-0837`). The
  journal was not corrected before the export.
- Methodology written up in `docs/reconciliation.md` with the offline
  checker `examples/reconcile-payouts.py` (`Result: PASS` when every
  difference maps to a documented rule). Payout `order_id` values use
  their own `PO-` namespace; no records were added after this export —
  the payout side is recorded with the same rule as the invoice side.

## 2025-04-18 — freeze bookkeeping

- The staging credentials were disabled when the project was retired;
  the configuration template (`ARCHIVE/.env.example`) keeps the last
  configured values as-is.
- Final release v1.0.0: the dataset stays as exported (see CHANGELOG.md).
