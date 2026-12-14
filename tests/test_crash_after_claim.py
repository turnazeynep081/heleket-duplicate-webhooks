"""Crash after claim: the order claim, not the event id, is what stops the second fulfilment.

Runs the three writes from examples/handler.ts against an in-memory SQLite:

    delivery row -> event row -> order claim -> mark done

The test simulates a crash by leaving a fulfilment row in state 'claimed', then
checks that a redelivery is skipped, that the resume query returns the row
before the cutoff, and that re-driving it marks it done. A second handler with
no order claim but event-id dedupe reproduces the old behaviour (two
fulfilments), so the test fails if the claim is removed from the path.

Standard library only; no network, no external systems.
"""

import sqlite3
import unittest

DELIVERY_SQL = """
insert into heleket_webhook_deliveries
  (event_id, order_id, payment_status, is_final, txid, merchant_amount, delivered_at)
values (?, ?, ?, ?, ?, ?, ?)
on conflict (event_id, delivered_at) do nothing
"""

EVENT_SQL = """
insert into heleket_webhook_events
  (event_id, order_id, payment_status, is_final, txid, merchant_amount, delivered_at)
values (?, ?, ?, ?, ?, ?, ?)
on conflict (event_id) do nothing
"""

CLAIM_SQL = """
insert into heleket_fulfilment (order_id, state) values (?, 'claimed')
on conflict (order_id) do nothing
"""

MARK_DONE_SQL = """
update heleket_fulfilment set state = 'done', fulfilled_at = ? where order_id = ?
"""

STUCK_SQL = """
select order_id from heleket_fulfilment
where state = 'claimed' and claimed_at < ?
order by claimed_at
"""

SCHEMA = """
create table heleket_webhook_events (
  event_id text primary key,
  order_id text not null,
  payment_status text not null,
  is_final integer not null,
  txid text,
  merchant_amount text,
  delivered_at text not null
);
create table heleket_webhook_deliveries (
  event_id text not null,
  order_id text not null,
  payment_status text not null,
  is_final integer not null,
  txid text,
  merchant_amount text,
  delivered_at text not null,
  primary key (event_id, delivered_at)
);
create table heleket_fulfilment (
  order_id text primary key,
  state text not null check (state in ('claimed', 'done')),
  claimed_at text not null default (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
  fulfilled_at text
);
"""


def paid(event_id, order_id, delivered_at, txid="txid-1"):
    return {
        "event_id": event_id,
        "order_id": order_id,
        "payment_status": "paid",
        "is_final": True,
        "txid": txid,
        "merchant_amount": "14.55",
        "delivered_at": delivered_at,
    }


class OrderClaimHandler:
    """The fixed path: claim the order before the goods, mark done after."""

    def __init__(self):
        self.db = sqlite3.connect(":memory:")
        self.db.executescript(SCHEMA)
        self.fulfilments = 0

    def on_event(self, event, delivered_at):
        self.db.execute(
            DELIVERY_SQL,
            (
                event["event_id"],
                event["order_id"],
                event["payment_status"],
                1 if event["is_final"] else 0,
                event.get("txid"),
                event.get("merchant_amount"),
                delivered_at,
            ),
        )
        self.db.execute(
            EVENT_SQL,
            (
                event["event_id"],
                event["order_id"],
                event["payment_status"],
                1 if event["is_final"] else 0,
                event.get("txid"),
                event.get("merchant_amount"),
                delivered_at,
            ),
        )

        if not (event["payment_status"] == "paid" and event["is_final"]):
            return "skip"

        claimed = self.db.execute(CLAIM_SQL, (event["order_id"],)).rowcount == 1
        if not claimed:
            return "skip"

        self.db.execute(MARK_DONE_SQL, (delivered_at, event["order_id"]))
        self.fulfilments += 1
        return "fulfil"

    def claim_only(self, order_id, claimed_at):
        """Leave a claimed row behind, as a crash between the claim and the goods would."""
        inserted = self.db.execute(CLAIM_SQL, (order_id,)).rowcount == 1
        if inserted:
            self.db.execute(
                "update heleket_fulfilment set claimed_at = ? where order_id = ?",
                (claimed_at, order_id),
            )
        return inserted

    def stuck(self, cutoff):
        return [row[0] for row in self.db.execute(STUCK_SQL, (cutoff,))]

    def mark_delivered(self, order_id, at):
        self.db.execute(MARK_DONE_SQL, (at, order_id))


class EventIdOnlyHandler:
    """The old 2024 behaviour: dedupe on event_id, no order claim."""

    def __init__(self):
        self.seen = set()
        self.fulfilments = 0

    def on_event(self, event, delivered_at):
        if event["event_id"] in self.seen:
            return "skip"
        self.seen.add(event["event_id"])
        if event["payment_status"] == "paid" and event["is_final"]:
            self.fulfilments += 1
            return "fulfil"
        return "skip"


class CrashAfterClaimTest(unittest.TestCase):
    def setUp(self):
        self.handler = OrderClaimHandler()
        self.events = [
            paid("whe-2411-0317-c3", "ORD-2411-0317", "2024-11-17T10:06:47Z"),
            paid("whe-2411-0317-c3", "ORD-2411-0317", "2024-11-17T10:07:03Z"),
            paid("whe-2411-0317-d4", "ORD-2411-0317", "2024-11-17T10:07:41Z"),
        ]

    def tearDown(self):
        self.handler.db.close()

    def test_order_claim_fulfils_once_across_resend_and_fresh_duplicate(self):
        verdicts = [self.handler.on_event(e, e["delivered_at"]) for e in self.events]
        self.assertEqual(verdicts, ["fulfil", "skip", "skip"])
        self.assertEqual(self.handler.fulfilments, 1)

    def test_event_id_only_handler_fulfils_twice_on_the_same_input(self):
        old = EventIdOnlyHandler()
        verdicts = [old.on_event(e, e["delivered_at"]) for e in self.events]
        self.assertEqual(verdicts, ["fulfil", "skip", "fulfil"])
        self.assertEqual(old.fulfilments, 2)

    def test_claimed_row_is_skipped_and_returned_by_the_resume_query(self):
        self.assertTrue(self.handler.claim_only("ORD-CRASH", "2026-12-15T00:00:00Z"))
        redelivery = paid("whe-crash-d4", "ORD-CRASH", "2026-12-15T00:16:00Z")

        self.assertEqual(self.handler.on_event(redelivery, redelivery["delivered_at"]), "skip")
        self.assertIn("ORD-CRASH", self.handler.stuck("2026-12-15T00:16:00Z"))

        self.handler.mark_delivered("ORD-CRASH", "2026-12-15T00:16:30Z")
        self.assertEqual(self.handler.stuck("2026-12-15T00:16:00Z"), [])
        self.assertEqual(
            self.handler.on_event(redelivery, redelivery["delivered_at"]),
            "skip",
        )

    def test_claimed_row_after_the_cutoff_is_not_reported(self):
        self.handler.claim_only("ORD-FRESH", "2026-12-15T00:59:00Z")
        self.assertEqual(self.handler.stuck("2026-12-15T00:30:00Z"), [])


if __name__ == "__main__":
    unittest.main()