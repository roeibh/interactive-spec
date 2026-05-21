# Webhook Delivery Service Design

## Background

Customers want event notifications delivered to their own HTTP endpoints when things happen in their tenant (order created, payment received, user invited). Today we have ad-hoc per-event delivery scattered across services with inconsistent retry logic. We need a single Webhook Delivery Service that owns this for the whole product.

## Scope

A backend service that accepts internal "publish event" calls, persists each delivery attempt, signs and sends the HTTP POST to the customer endpoint, retries on failure with exponential backoff, and reports delivery health back via metrics and an audit log.

No UI in v1. Configuration of webhook subscriptions is via existing admin APIs.

## API

The service exposes one internal endpoint:

### `POST /internal/webhooks/publish`

Called by other services to publish an event.

**Request body:**

```json
{
  "tenant_id": "tnt_abc123",
  "event_type": "order.created",
  "payload": { "order_id": "...", "summary": "..." },
  "idempotency_key": "optional-uuid"
}
```

**Response:** 202 Accepted with `{ "delivery_id": "wd_..." }`. Delivery is asynchronous.

**Errors:**
- 400 if `event_type` is not in the registered set.
- 404 if `tenant_id` has no subscriptions for this event type.
- 409 if `idempotency_key` was used in the last 24h with a different payload.

## Pipeline

Each publish goes through these stages:

1. **Validate** — schema check, tenant active, event type known. Reject on failure.
2. **Fan out** — look up all subscriptions for this `tenant_id` + `event_type`. Create one `WebhookDelivery` row per subscription.
3. **Enqueue** — push delivery IDs onto the delivery queue.
4. **Worker dequeue** — workers pull deliveries, fetch subscription config (URL, secret).
5. **Sign and POST** — compute HMAC-SHA256 over the payload using the subscription secret, send POST with an `X-Signature` header, 10s timeout.
6. **Record outcome** — store status code, response body (truncated to 4KB), latency.
7. **Retry on failure** — if status was not 2xx, retry with exponential backoff (1m, 5m, 25m, 2h, 12h, 48h, then give up). Max 7 attempts.

## Data Model

```
WebhookDelivery {
  id: string (wd_...)
  tenant_id: string
  subscription_id: string
  event_type: string
  payload: jsonb
  idempotency_key: string?
  created_at: timestamp
  status: pending | delivering | succeeded | failed | giving_up
  attempts: int
  next_retry_at: timestamp?
  last_status_code: int?
  last_response_body: text?
  last_latency_ms: int?
}
```

## Failure Modes

- **Customer endpoint down** — retries kick in, status moves to `failed` between attempts. After max attempts: `giving_up`, emit metric `webhook.gave_up`, send Slack alert to internal ops.
- **Slow endpoint** — 10s timeout, counted as failure, retried.
- **5xx response** — retried.
- **4xx response** — retried up to 3 times (the customer config might be wrong; we don't want one bad subscription to dominate retries).
- **Invalid signature secret** — never our problem to detect; we just sign with whatever the subscription has.

## Observability

- Metrics: `webhook.published`, `webhook.delivered`, `webhook.failed`, `webhook.gave_up`, `webhook.latency_ms` (histogram). All tagged by `event_type` and `status_code`.
- Audit log: every delivery attempt appears in a per-tenant audit log queryable by an admin API.

## Open Questions

- Should we cap deliveries-per-second per customer endpoint to avoid overwhelming small endpoints? Probably yes, default 10 rps.
- Do we expose the audit log to customers directly? Out of scope for v1; admins can pull via API.

## Out of Scope

- Customer-facing UI for managing subscriptions (lives in existing settings UI).
- Replay of historical deliveries.
- Per-event-type custom transforms.
