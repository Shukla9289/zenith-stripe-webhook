"""Extra checks. Run from the project root: python -m unittest discover tests -v"""
import copy
import hashlib
import hmac
import json
import sys
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'INPUT_FILES' / 'starter'))
import webhook  # noqa: E402

SECRET = 'unit-test-placeholder'
BODY = (ROOT / 'INPUT_FILES' / 'fixtures' / 'checkout_completed.json').read_bytes()


def sign(timestamp, body=BODY):
    return hmac.new(SECRET.encode(), f'{timestamp}.'.encode() + body,
                    hashlib.sha256).hexdigest()


class SignatureTests(unittest.TestCase):
    def test_accepts_any_matching_v1(self):
        t = int(time.time())
        webhook.verify_signature(BODY, f't={t},v1={"0" * 64},v1={sign(t)}', SECRET)

    def test_rejects_malformed_headers(self):
        t = int(time.time())
        for header in ('', 'junk', f't={t}', f'v1={sign(t)}', f't=abc,v1={sign(t)}',
                       f't={t},t={t},v1={sign(t)}', f't={t},v1=é',
                       f't={"9" * 5000},v1=a', f't={t},v0={sign(t)}'):
            with self.subTest(header=header[:40]):
                with self.assertRaises(webhook.SignatureError):
                    webhook.verify_signature(BODY, header, SECRET)

    def test_rejects_future_timestamp_and_changed_body(self):
        t = int(time.time())
        for body, stamp in ((BODY, t + 600), (BODY + b' ', t)):
            with self.assertRaises(webhook.SignatureError):
                webhook.verify_signature(body, f't={stamp},v1={sign(stamp)}', SECRET)


class MappingTests(unittest.TestCase):
    def test_rejects_bad_json(self):
        for raw in (b'{', b'[]', b'\xff', b'[' * 60000):
            with self.assertRaises(webhook.PayloadError):
                webhook.parse_event(raw)

    def test_rejects_bad_field_values(self):
        for key, value in (('amount_total', True), ('amount_total', '4900'),
                           ('amount_total', 49.0), ('currency', 'USD'),
                           ('customer_details', None), ('metadata', {'plan': ''})):
            event = copy.deepcopy(json.loads(BODY))
            event['data']['object'][key] = value
            with self.subTest(key=key, value=value):
                with self.assertRaises(webhook.PayloadError):
                    webhook.map_payment(event)


class ForwardingTests(unittest.TestCase):
    def test_non_200_replies_are_not_success(self):
        for reply in (201, 302, 400, 500):
            class Stub(BaseHTTPRequestHandler):
                def do_POST(self, code=reply):
                    self.rfile.read(int(self.headers['Content-Length']))
                    self.send_response(code)
                    self.send_header('Location', '/health')
                    self.send_header('Content-Length', '0')
                    self.end_headers()

                def log_message(self, *args):
                    pass

            server = ThreadingHTTPServer(('127.0.0.1', 0), Stub)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                with self.subTest(reply=reply), self.assertRaises(webhook.ForwardError):
                    webhook.forward_payment({}, f'http://127.0.0.1:{server.server_port}/x')
            finally:
                server.shutdown()
                server.server_close()


if __name__ == '__main__':
    unittest.main()
