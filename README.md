# Zenith SaaS payment webhook

Receives Stripe-compatible `checkout.session.completed` events, verifies the
signature and forwards seven fields to an internal logging endpoint.
Needs Python 3.10+ (standard library only).

## Quick check

    python run_tests.py                       # nine supplied cases
    python -m unittest discover tests -v      # extra security checks

`run_tests.py` starts both servers on ports 8000/8001 with a throwaway secret
and writes the observed results to `test_results.md`.

## Manual run

Generate a secret once:

    python -c "import secrets; print(secrets.token_hex(32))"

In three terminals, `cd INPUT_FILES/starter` and set the same value.

Bash:

    export STRIPE_WEBHOOK_SECRET=<value>
    export LOG_ENDPOINT=http://127.0.0.1:8001/internal/payment-log

PowerShell:

    $env:STRIPE_WEBHOOK_SECRET = "<value>"
    $env:LOG_ENDPOINT = "http://127.0.0.1:8001/internal/payment-log"

Then:

    python logger.py                                                        # terminal 1
    python webhook.py                                                       # terminal 2
    python send_fixture.py ../fixtures/checkout_completed.json --mode valid # terminal 3

## Responses

| Situation | Status |
|---|---|
| Paid checkout forwarded | 200 |
| Other event type, or session not paid | 200 (not forwarded) |
| Bad, stale or missing signature; bad JSON; missing field | 400 |
| Body over 64 KB | 413 |
| GET, PUT, PATCH or DELETE on `/webhook` | 405 |
| Logger rejected the payload | 502 |
| Logger unreachable or timed out | 503 |

## Known limitation

There is no de-duplication: if the same event is delivered twice, it is logged
twice. Before production use, de-duplicate on `event_id`.
