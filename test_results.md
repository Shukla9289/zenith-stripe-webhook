# Observed test results

Run: 2026-12-08T21:09:17+05:30  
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
{"event_id": "evt_zenith_001", "session_id": "cs_test_zenith_001", "amount_total": 4900, "currency": "usd", "payment_status": "paid", "customer_email": "billing@example.com", "plan": "starter_monthly"}
```
