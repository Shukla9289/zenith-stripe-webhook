"""Run the nine cases in INPUT_FILES/TEST_CASES.txt against real local servers.

Usage: python run_tests.py   (ports 8000 and 8001 must be free)
Writes the observed results to test_results.md.
"""
import json
import os
import platform
import secrets
import subprocess
import sys
import tempfile
import time
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STARTER = ROOT / 'INPUT_FILES' / 'starter'
FIXTURES = ROOT / 'INPUT_FILES' / 'fixtures'
LOG = STARTER / 'received.jsonl'
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
ENV = dict(os.environ,
           STRIPE_WEBHOOK_SECRET=secrets.token_hex(32),  # throwaway per run
           LOG_ENDPOINT='http://127.0.0.1:8001/internal/payment-log',
           WEBHOOK_PORT='8000', LOGGER_PORT='8001',
           NO_PROXY='127.0.0.1,localhost', no_proxy='127.0.0.1,localhost')


def healthy(port):
    try:
        with OPENER.open(f'http://127.0.0.1:{port}/health', timeout=1) as r:
            return r.status == 200
    except OSError:
        return False


def start(script, port):
    process = subprocess.Popen([sys.executable, str(STARTER / script)], env=ENV,
                               stderr=subprocess.DEVNULL)
    for _ in range(50):
        if process.poll() is None and healthy(port):
            return process
        time.sleep(0.1)
    process.kill()
    raise SystemExit(f'{script} did not start')


def stop(process):
    process.terminate()
    process.wait(timeout=5)


def lines():
    return LOG.read_text(encoding='utf-8').splitlines() if LOG.exists() else []


def send(fixture, mode):
    result = subprocess.run(
        [sys.executable, str(STARTER / 'send_fixture.py'), str(fixture), '--mode', mode],
        env=ENV, capture_output=True, text=True, timeout=20)
    return int(result.stdout.split()[0])


def expected_record(event):
    s = event['data']['object']
    return {'event_id': event['id'], 'session_id': s['id'],
            'amount_total': s['amount_total'], 'currency': s['currency'],
            'payment_status': s['payment_status'],
            'customer_email': s['customer_details']['email'],
            'plan': s['metadata']['plan']}


def main():
    if healthy(8000) or healthy(8001):
        raise SystemExit('Stop the servers already running on ports 8000/8001 first.')
    if LOG.exists():  # start with a fresh log, keeping the old one
        LOG.rename(LOG.with_name(f'received.{time.time_ns()}.bak.jsonl'))

    paid = FIXTURES / 'checkout_completed.json'
    event = json.loads(paid.read_text(encoding='utf-8'))
    results = []
    servers = {}
    with tempfile.TemporaryDirectory() as tmp:
        no_amount = json.loads(paid.read_text(encoding='utf-8'))
        del no_amount['data']['object']['amount_total']
        no_amount_file = Path(tmp) / 'no_amount_total.json'
        no_amount_file.write_text(json.dumps(no_amount), encoding='utf-8')

        cases = [
            ('01', 'Paid checkout, valid signature', paid, 'valid', {200}, 1),
            ('02', 'Invalid signature', paid, 'invalid', {400}, 0),
            ('03', 'Stale signature', paid, 'stale', {400}, 0),
            ('04', 'Missing signature', paid, 'missing', {400}, 0),
            ('05', 'Malformed JSON', FIXTURES / 'malformed.json', 'valid', {400}, 0),
            ('06', 'Ignored event type', FIXTURES / 'ignored_event.json', 'valid', {200}, 0),
            ('07', 'Unpaid session', FIXTURES / 'checkout_unpaid.json', 'valid', {200}, 0),
            ('08', 'Logger stopped', paid, 'valid', {502, 503}, 0),
            ('09', 'amount_total removed', no_amount_file, 'valid', {400}, 0),
        ]
        try:
            servers['logger'] = start('logger.py', 8001)
            servers['webhook'] = start('webhook.py', 8000)
            for number, name, fixture, mode, statuses, added in cases:
                if number == '08':
                    stop(servers.pop('logger'))
                before = len(lines())
                status = send(fixture, mode)
                change = len(lines()) - before
                passed = status in statuses and change == added
                if number == '01':
                    passed = passed and json.loads(lines()[-1]) == expected_record(event)
                if number == '08':
                    servers['logger'] = start('logger.py', 8001)
                want = ' or '.join(str(s) for s in sorted(statuses))
                results.append((number, name, want, status, added, change, passed))
        finally:
            for process in servers.values():
                stop(process)

    report = [
        '# Observed test results', '',
        f'Run: {datetime.now().astimezone().isoformat(timespec="seconds")}  ',
        f'Environment: Python {platform.python_version()}, {platform.system()}', '',
        '| # | Case | Expected status | Observed status | Expected new lines | Observed new lines | Result |',
        '|---|---|---|---|---|---|---|',
    ]
    report += [f'| {n} | {name} | {want} | {got} | {a} | {c} | {"PASS" if ok else "FAIL"} |'
               for n, name, want, got, a, c, ok in results]
    report += ['', 'Logged record from case 01:', '', '```json', *lines(), '```', '']
    text = '\n'.join(report)
    (ROOT / 'test_results.md').write_text(text, encoding='utf-8')
    print(text)
    sys.exit(0 if all(r[-1] for r in results) else 1)


if __name__ == '__main__':
    main()
