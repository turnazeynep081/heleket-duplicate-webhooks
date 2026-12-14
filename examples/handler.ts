// The 2024 fulfilment handler, trimmed to the signing, dedupe and crash path.
//
// Four things this revision does that the first one did not:
//   * the event is parsed *from* the verified body, so the caller cannot hand in
//     an object that disagrees with what was signed;
//   * the row carries every column the schema requires, delivered_at included;
//   * the financial parameters are compared against the invoice before anything
//     is called fulfilled;
//   * a reused event_id with different content is reported, not silently ignored.
import { createHash, timingSafeEqual } from "node:crypto";

// minimal slice of the driver used by the handler
type Db = { run(sql: string, params: unknown[]): { changes: number; rows?: unknown[] } };

/** The invoice record a delivery must agree with. */
export type ExpectedInvoice = {
  uuid: string;
  order_id: string;
  amount: string;
  currency: string;
  network: string;
};

type HeleketEvent = {
  event_id: string;
  invoice_id: string;
  order_id: string;
  amount: string;
  currency: string;
  network: string;
  // statuses per docs/webhook-events.md; unknown values are parked, never dropped
  payment_status: string;
  is_final: boolean;
  merchant_amount?: string;
  txid?: string | null;
  updated_at?: string;
  sign: string;
};

const INSERT_DELIVERY_SQL = `
  insert into heleket_webhook_deliveries
    (event_id, order_id, payment_status, is_final, txid, merchant_amount, sign, raw_body, delivered_at)
  values (?, ?, ?, ?, ?, ?, ?, ?, ?)
  on conflict (event_id, delivered_at) do nothing`;

const INSERT_EVENT_SQL = `
  insert into heleket_webhook_events
    (event_id, order_id, payment_status, is_final, txid, merchant_amount, delivered_at)
  values (?, ?, ?, ?, ?, ?, ?)
  on conflict (event_id) do nothing`;

// order level claim: the fulfilment key is the order, not the event.
// Written *before* delivery and marked done *after* it, so a crash in between
// leaves a 'claimed' row that stuckFulfilments() finds.
const CLAIM_SQL = `
  insert into heleket_fulfilment (order_id, state) values (?, 'claimed')
  on conflict (order_id) do nothing returning order_id`;

const MARK_DONE_SQL = `
  update heleket_fulfilment set state = 'done', fulfilled_at = ? where order_id = ?`;

const STUCK_SQL = `
  select order_id, claimed_at from heleket_fulfilment
  where state = 'claimed' and claimed_at < ?`;

const EVENT_STATE_SQL = `select payment_status, is_final from heleket_webhook_events where event_id = ?`;

const VERIFIED_SQL = `select order_id from heleket_verified_payments where order_id = ? and payer_txid = ?`;

const FULFIL_STATUSES = new Set(["paid", "paid_over"]);
const PARK_STATUSES = new Set(["wrong_amount_waiting", "wrong_amount", "locked"]);
const TERMINAL_OR_TRANSIENT = new Set([
  "wait", "process", "check", "confirm_check", "wrong_amount_waiting",
  "paid", "paid_over", "wrong_amount", "fail", "cancel", "system_fail", "locked",
]);

/** sign = md5(base64(raw body) + api_key), over the bytes as received. */
function expectedSign(rawBody: string, apiKey: string): string {
  return createHash("md5")
    .update(Buffer.from(rawBody, "utf-8").toString("base64") + apiKey)
    .digest("hex");
}

function verifySign(sign: string, rawBody: string, apiKey: string): boolean {
  const expected = Buffer.from(expectedSign(rawBody, apiKey));
  const actual = Buffer.from(sign);
  return expected.length === actual.length && timingSafeEqual(expected, actual);
}

function requireString(value: unknown, field: string): string {
  if (typeof value !== "string" || value.length === 0) {
    throw new Error(`INVALID_EVENT: ${field} is not a non-empty string`);
  }
  return value;
}

function requireBoolean(value: unknown, field: string): boolean {
  if (typeof value === "boolean") return value;
  // a stringified payload must not be read truthily: Boolean("false") is true
  if (value === "true") return true;
  if (value === "false") return false;
  throw new Error(`INVALID_EVENT: ${field} is not a boolean`);
}

/**
 * The envelope may repeat `event_id`; the signed copy is the authority.
 * If both are present and differ, the delivery is ambiguous.
 */
function signed_event_id(payload: Record<string, unknown>, outer: Record<string, unknown>): string {
  const inner = payload.event_id;
  const wrapper = outer.event_id;
  if (inner !== undefined && wrapper !== undefined && inner !== wrapper) {
    throw new Error(`INVALID_EVENT: envelope event_id ${String(wrapper)} != signed ${String(inner)}`);
  }
  return requireString(inner ?? wrapper, "event_id");
}

/**
 * Parse the delivered body into an event, rejecting anything the signing path
 * cannot vouch for. Everything downstream uses this object only.
 */
export function parseEvent(rawBody: string): HeleketEvent {
  let parsed: unknown;
  try {
    parsed = JSON.parse(rawBody);
  } catch {
    throw new Error("INVALID_EVENT: body is not JSON");
  }
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
    throw new Error("INVALID_EVENT: body is not an object");
  }
  const outer = parsed as Record<string, unknown>;
  const payload = (
    outer.payload && typeof outer.payload === "object" ? outer.payload : outer
  ) as Record<string, unknown>;
  return {
    event_id: signed_event_id(payload, outer),
    invoice_id: requireString(payload.invoice_id, "invoice_id"),
    order_id: requireString(payload.order_id, "order_id"),
    amount: requireString(payload.amount, "amount"),
    currency: requireString(payload.currency, "currency"),
    network: requireString(payload.network, "network"),
    payment_status: requireString(payload.payment_status, "payment_status"),
    is_final: requireBoolean(payload.is_final, "is_final"),
    merchant_amount: typeof payload.merchant_amount === "string" ? payload.merchant_amount : undefined,
    txid: typeof payload.txid === "string" ? payload.txid : null,
    updated_at: typeof payload.updated_at === "string" ? payload.updated_at : undefined,
    sign: requireString(outer.sign ?? payload.sign, "sign"),
  };
}

/** Financial agreement between the delivery and the invoice record. */
function financialMismatch(e: HeleketEvent, inv: ExpectedInvoice): string | null {
  if (e.order_id !== inv.order_id) return `order_id ${e.order_id} != ${inv.order_id}`;
  if (e.invoice_id !== inv.uuid) return `invoice_id ${e.invoice_id} != ${inv.uuid}`;
  if (e.currency !== inv.currency) return `currency ${e.currency} != ${inv.currency}`;
  if (e.network !== inv.network) return `network ${e.network} != ${inv.network}`;
  const paid = Number(e.amount);
  const due = Number(inv.amount);
  if (!Number.isFinite(paid) || !Number.isFinite(due)) {
    return `amount not numeric: ${e.amount} / ${inv.amount}`;
  }
  if (paid < due) return `paid ${e.amount} below invoice ${inv.amount}`;
  return null;
}

export type Decision = "fulfil" | "skip" | "park" | "conflict" | "awaiting_verification";

/**
 * @param rawBody     body exactly as received, before any JSON parser touches it
 * @param expected    the invoice this delivery belongs to
 * @param deliveredAt receipt timestamp, ISO-8601 UTC
 */
export function onEvent(
  rawBody: string,
  apiKey: string,
  db: Db,
  expected: ExpectedInvoice,
  deliveredAt: string,
): Decision {
  let e: HeleketEvent;
  try {
    e = parseEvent(rawBody);
  } catch {
    return "park"; // unparseable deliveries are kept for review, not dropped
  }
  if (!verifySign(e.sign, rawBody, apiKey)) return "skip";

  // every arrival is kept verbatim first: a crash after this point leaves a trace,
  // and a resend is preserved instead of collapsing into the first row
  db.run(INSERT_DELIVERY_SQL, [
    e.event_id, e.order_id, e.payment_status, e.is_final ? 1 : 0,
    e.txid ?? null, e.merchant_amount ?? null, e.sign, rawBody, deliveredAt,
  ]);
  // normalised state, one row per event identity
  db.run(INSERT_EVENT_SQL, [
    e.event_id, e.order_id, e.payment_status, e.is_final ? 1 : 0,
    e.txid ?? null, e.merchant_amount ?? null, deliveredAt,
  ]);

  // same event_id, different content: the sender reused an identity
  const prior = db.run(EVENT_STATE_SQL, [e.event_id]).rows?.[0] as
    | { payment_status: string; is_final: number }
    | undefined;
  if (prior && (prior.payment_status !== e.payment_status || prior.is_final !== (e.is_final ? 1 : 0))) {
    return "conflict";
  }

  if (!TERMINAL_OR_TRANSIENT.has(e.payment_status)) return "park";
  if (PARK_STATUSES.has(e.payment_status)) return "park";
  if (!FULFIL_STATUSES.has(e.payment_status) || !e.is_final) return "skip";

  const mismatch = financialMismatch(e, expected);
  if (mismatch) return "park";

  // a signed paid event is an assertion, not proof: it must match an
  // independently verified payment row before anything is fulfilled
  if (!e.txid || !db.run(VERIFIED_SQL, [e.order_id, e.txid]).rows?.length) {
    return "awaiting_verification";
  }

  return db.run(CLAIM_SQL, [e.order_id]).changes ? "fulfil" : "skip";
}

/** Called once the goods are out. Until then the order stays 'claimed'. */
export function markDelivered(orderId: string, db: Db, at = new Date().toISOString()): void {
  db.run(MARK_DONE_SQL, [at, orderId]);
}

/** Orders claimed but never marked done — the resume list after a restart. */
export function stuckFulfilments(db: Db, claimedBefore: string): Array<{ order_id: string; claimed_at: string }> {
  return (db.run(STUCK_SQL, [claimedBefore]).rows ?? []) as Array<{ order_id: string; claimed_at: string }>;
}
