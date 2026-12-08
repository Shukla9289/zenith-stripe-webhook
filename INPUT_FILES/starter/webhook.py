"""Zenith SaaS payment webhook (Python standard library only).

Flow: read raw bytes -> verify signature -> parse JSON -> map fields -> forward.
"""
import hashlib
import hmac
import http.client
import json
import os
import re
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MAX_BODY_BYTES = 65536       # same limit as the supplied logger
TOLERANCE_SECONDS = 300      # maximum clock difference for a signature
FORWARD_TIMEOUT_SECONDS = 3  # shorter than the fixture sender's 5 s timeout


class SignatureError(Exception):
    """The Stripe-Signature header is missing, malformed, stale or wrong."""


class PayloadError(Exception):
    """The event is not valid JSON or lacks required fields."""


class ForwardError(Exception):
    """The logging endpoint did not accept the payload."""

    def __init__(self, status):
        super().__init__('forwarding failed')
        self.status = status  # HTTP status to return to the sender


# --- Signature verification -------------------------------------------------

def verify_signature(raw_body, signature_header, secret):
    """Check a header of the form 't=<unix>,v1=<hex>[,v1=<hex>...]'."""
    if not signature_header:
        raise SignatureError('missing signature')

    timestamps, candidates = [], []
    for item in signature_header.split(','):
        key, separator, value = item.strip().partition('=')
        if not separator:
            raise SignatureError('malformed signature header')
        if key == 't':
            timestamps.append(value)
        elif key == 'v1':
            candidates.append(value)
        # Other schemes (for example v0) are ignored.

    if len(timestamps) != 1 or not re.fullmatch(r'[0-9]{1,12}', timestamps[0]):
        raise SignatureError('malformed timestamp')
    timestamp = timestamps[0]
    if abs(time.time() - int(timestamp)) > TOLERANCE_SECONDS:
        raise SignatureError('timestamp outside tolerance')

    # The signed content is "<timestamp>.<raw body>", so verify before parsing.
    expected = hmac.new(secret.encode(), timestamp.encode() + b'.' + raw_body,
                        hashlib.sha256).hexdigest().encode()
    # compare_digest is constant-time; any one matching v1 is enough.
    if not any(hmac.compare_digest(expected, c.encode()) for c in candidates):
        raise SignatureError('signature mismatch')


# --- Parsing and mapping ----------------------------------------------------

def parse_event(raw_body):
    """Decode the verified bytes into an event object."""
    try:
        event = json.loads(raw_body.decode('utf-8'))
    except (ValueError, RecursionError):
        raise PayloadError('malformed JSON') from None
    if not isinstance(event, dict) or not isinstance(event.get('type'), str):
        raise PayloadError('not an event object')
    return event


def _object(parent, key):
    value = parent.get(key)
    if not isinstance(value, dict):
        raise PayloadError(f'missing object: {key}')
    return value


def _text(parent, key):
    value = parent.get(key)
    if not isinstance(value, str) or not value:
        raise PayloadError(f'missing or invalid field: {key}')
    return value


def map_payment(event):
    """Return the seven contract fields, or None if nothing must be forwarded."""
    if event.get('type') != 'checkout.session.completed':
        return None

    session = _object(_object(event, 'data'), 'object')
    if _text(session, 'payment_status') != 'paid':
        return None

    amount = session.get('amount_total')
    if type(amount) is not int or amount < 0:  # type() also rejects booleans
        raise PayloadError('missing or invalid field: amount_total')
    currency = _text(session, 'currency')
    if not re.fullmatch(r'[a-z]{3}', currency):
        raise PayloadError('missing or invalid field: currency')

    # Build a new dict so that nothing else from the event is forwarded.
    return {
        'event_id': _text(event, 'id'),
        'session_id': _text(session, 'id'),
        'amount_total': amount,  # minor units, unchanged
        'currency': currency,
        'payment_status': 'paid',
        'customer_email': _text(_object(session, 'customer_details'), 'email'),
        'plan': _text(_object(session, 'metadata'), 'plan'),
    }


# --- Forwarding -------------------------------------------------------------

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A followed redirect turns POST into GET and could fake a success."""

    def redirect_request(self, *args, **kwargs):
        return None


# ProxyHandler({}) keeps internal traffic from going through a system proxy.
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)


def forward_payment(payload, url):
    """POST the payload; only an HTTP 200 counts as delivered."""
    try:
        request = urllib.request.Request(
            url, data=json.dumps(payload).encode(),
            headers={'Content-Type': 'application/json'}, method='POST')
        with _OPENER.open(request, timeout=FORWARD_TIMEOUT_SECONDS) as response:
            if response.status != 200:
                raise ForwardError(502)
    except urllib.error.HTTPError:           # logger answered with an error
        raise ForwardError(502) from None
    except (OSError, http.client.HTTPException, ValueError):  # unreachable
        raise ForwardError(503) from None


# --- HTTP server ------------------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    timeout = 10  # drop clients that stall while sending

    def reply(self,status,data):
        body=json.dumps(data).encode()
        self.send_response(status)
        self.send_header('Content-Type','application/json')
        self.send_header('Content-Length',str(len(body)))
        self.end_headers(); self.wfile.write(body)

    def do_GET(self):
        if self.path=='/health': self.reply(200,{'status':'ok'})
        elif self.path=='/webhook': self.method_not_allowed()
        else: self.reply(404,{'error':'not found'})

    def method_not_allowed(self):
        """405 with an Allow header for known paths, 404 otherwise."""
        allowed = {'/webhook': 'POST', '/health': 'GET'}.get(self.path)
        if not allowed:
            return self.reply(404, {'error': 'not found'})
        body = json.dumps({'error': 'method not allowed'}).encode()
        self.send_response(405)
        self.send_header('Allow', allowed)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_PUT = do_PATCH = do_DELETE = method_not_allowed

    def read_body(self):
        """Return the raw request bytes, or None after replying with an error."""
        length = self.headers.get('Content-Length', '')
        if not re.fullmatch(r'[0-9]{1,10}', length) or int(length) == 0:
            self.reply(400, {'error': 'invalid content length'})
            return None
        if int(length) > MAX_BODY_BYTES:
            self.reply(413, {'error': 'payload too large'})
            return None
        raw_body = self.rfile.read(int(length))
        if len(raw_body) != int(length):
            self.reply(400, {'error': 'incomplete body'})
            return None
        return raw_body

    def do_POST(self):
        if self.path!='/webhook': return self.reply(404,{'error':'not found'})
        raw_body = self.read_body()
        if raw_body is None:
            return
        try:
            verify_signature(raw_body, self.headers.get('Stripe-Signature'),
                             os.environ['STRIPE_WEBHOOK_SECRET'])
            payload = map_payment(parse_event(raw_body))
            if payload is None:
                return self.reply(200, {'received': True, 'forwarded': False})
            forward_payment(payload, os.environ['LOG_ENDPOINT'])
        except SignatureError as error:
            self.log_message('rejected: %s', error)  # never log body or secret
            return self.reply(400, {'error': 'invalid signature'})
        except PayloadError as error:
            self.log_message('rejected: %s', error)
            return self.reply(400, {'error': 'invalid payload'})
        except ForwardError as error:
            self.log_message('logging endpoint failed (HTTP %s)', error.status)
            return self.reply(error.status, {'error': 'forwarding failed'})
        self.reply(200, {'received': True, 'forwarded': True})


if __name__=='__main__':
    if not os.environ.get('STRIPE_WEBHOOK_SECRET') or not os.environ.get('LOG_ENDPOINT'):
        raise SystemExit('Set STRIPE_WEBHOOK_SECRET and LOG_ENDPOINT before startup')
    ThreadingHTTPServer(('127.0.0.1',int(os.getenv('WEBHOOK_PORT','8000'))),Handler).serve_forever()
