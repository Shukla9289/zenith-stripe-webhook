# Technical Summary: Zenith SaaS payment webhook

## Setup

Python 3.10+ standard library only. Configuration comes from two environment variables, `STRIPE_WEBHOOK_SECRET` and `LOG_ENDPOINT`. The webhook listens on `127.0.0.1:8000/webhook` and the supplied logger on `127.0.0.1:8001/internal/payment-log`. Full commands are in `README.md`.

The supplied logger, fixture sender and fixtures are unchanged.

## Field mapping

| Forwarded field | Source | Rule |
|---|---|---|
| event_id | event.id | non-empty string |
| session_id | event.data.object.id | non-empty string |
| amount_total | event.data.object.amount_total | non-negative integer, minor units |
| currency | event.data.object.currency | three lowercase letters |
| payment_status | event.data.object.payment_status | must be `paid` |
| customer_email | event.data.object.customer_details.email | non-empty string |
| plan | event.data.object.metadata.plan | non-empty string |

## Security and error handling

- HMAC-SHA256 over `timestamp.raw_body`, checked before JSON parsing.
- Constant-time comparison; any one matching `v1` signature is accepted.
- Timestamps more than 300 seconds from server time are rejected.
- Request body limited to 64 KB; stalled connections time out.
- Only the seven contract fields are forwarded.
- Bodies, signatures and secrets are never written to the webhook's logs.
- GET, PUT, PATCH and DELETE on `/webhook` return 405 with an `Allow` header.
- Forwarding has a 3 second timeout, does not follow redirects, and treats only HTTP 200 as success (otherwise 502 or 503).

## Test results

### Observed test results

Run: 2026-12-08T20:08:04+05:30  
Environment: Python 3.12.4, Windows

| # | Case | Expected status | Observed status | Expected new lines | Observed new lines | Result |
|---|---|---|---|---|---|---|
| 01 | Paid checkout, valid signature | 200 | 200 | 1 | 1 | PASS |
| 02 | Invalid signature | 400 | 400 | 0 | 0 | PASS |
| 03 | Stale signature | 400 | 400 | 0 | 0 | PASS |
| 04 | Missing signature | 400 | 400 | 0 | 0 | PASS |
| 05 | Malformed JSON | 400 | 400 | 0 | 0 | PASS |
| 06 | Ignored event type | 200 | 200 | 0 | 0 | PASS |
| 07 | Unpaid session | 200 | 200 | 0 | 0 | PASS |
| 08 | Logger stopped | 502 or 503 | 503 | 0 | 0 | PASS |
| 09 | amount_total removed | 400 | 400 | 0 | 0 | PASS |

Logged record from case 01:

```json
{
  "event_id": "evt_zenith_001",
  "session_id": "cs_test_zenith_001",
  "amount_total": 4900,
  "currency": "usd",
  "payment_status": "paid",
  "customer_email": "billing@example.com",
  "plan": "starter_monthly"
}
```

## Postman verification

- Request: POST `http://127.0.0.1:8001/internal/payment-log`
- Observed status: **200 OK**
- Observed response body:

```json
{
  "accepted": true,
  "event_id": "evt_zenith_001"
}
```

## Limitations

- No de-duplication of repeated deliveries (de-duplicate on `event_id` before production).
- Tested with the supplied local sender; Stripe CLI test mode (optional) was not run.

## Submission details

Job ID: `0bamD7kYbtBsGd27yN2q`

GitHub repository: https://github.com/Shukla9289/zenith-stripe-webhook

Status: Webhook handler implemented. All nine supplied test cases passed.

Postman POST to the logger: 200 OK

Unresolved test failures: none
