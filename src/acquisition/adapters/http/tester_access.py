"""Separate, opt-in ASGI boundary. Does not expose or weaken the loopback server.

Receives actual upstream human Bearer evidence from a trusted login client/BFF.
This first consumer has no login/cookie/session implementation or static UI.
"""
from asyncio import to_thread, wait_for
import json
import time

from acquisition.application import AccessDenied, AccessUnavailable, InvalidCredential
from acquisition.contracts import Conflict, NotFound


# One native four-MiB UTF-8 JSON source can expand by six when embedded in a
# JSON string (for example ASCII DEL serialized as \\u007f). Bound that envelope
# plus metadata here; the native parser still enforces the source's own limit.
MAX_REQUEST_BYTES = 6 * 4 * 1024 * 1024 + 64 * 1024


def parse_request(raw):
    def pairs(items):
        value = {}
        for k, v in items:
            if k in value:
                raise ValueError('Duplicate field')
            value[k] = v
        return value
    return json.loads(raw.decode('utf-8'), object_pairs_hook=pairs,
                      parse_constant=lambda _: (_ for _ in ()).throw(ValueError('Nonfinite JSON')))


class TesterASGI:
    def __init__(self, application, *, origin, environment):
        if environment not in {'local', 'development', 'test'}:
            raise ValueError('Tester access has not passed hosted activation')
        if (type(origin) is not str or not origin.startswith(('https://', 'http://127.0.0.1:'))
                or origin.endswith('/') or any(c in origin for c in ('\r', '\n', '?', '#', '@'))
                or '/' in origin.split('://', 1)[1]):
            raise ValueError('Use one exact tester client origin')
        self.application, self.origin = application, origin

    async def __call__(self, scope, receive, send):
        if scope['type'] == 'lifespan':
            while True:
                message = await receive()
                if message['type'] == 'lifespan.startup':
                    await send({'type': 'lifespan.startup.complete'})
                elif message['type'] == 'lifespan.shutdown':
                    await send({'type': 'lifespan.shutdown.complete'})
                    return
        if scope['type'] != 'http':
            return
        status, result = 400, {'error': 'invalid_request'}
        try:
            if scope['method'] != 'POST' or scope['path'] not in {'/api/tester/commands', '/api/tester/context'} or scope.get('query_string', b''):
                raise NotFound()
            headers = {}
            for name, value in scope['headers']:
                name = name.decode('ascii').lower()
                if name in headers:
                    raise ValueError()
                headers[name] = value.decode('ascii')
            # Bearer-only API: cookies, query proof and browser role/scope headers
            # cannot become credentials. No credentialed CORS or proxy defaults.
            if ('cookie' in headers or headers.get('origin') != self.origin
                    or headers.get('host') != self.origin.split('://', 1)[1]
                    or headers.get('content-type', '').split(';')[0] != 'application/json'):
                raise AccessDenied()
            auth = headers.get('authorization', '')
            if not auth.startswith('Bearer ') or not auth[7:] or ' ' in auth[7:]:
                raise InvalidCredential()
            parts, total, deadline = [], 0, time.monotonic() + 10
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise ValueError()
                message = await wait_for(receive(), remaining)
                if message['type'] != 'http.request':
                    return  # A disconnect before admission has no product effect.
                part = message.get('body', b'')
                total += len(part)
                if total > MAX_REQUEST_BYTES:
                    raise ValueError()
                parts.append(part)
                if not message.get('more_body', False):
                    break
            body = parse_request(b''.join(parts))
            context = scope['path'] == '/api/tester/context'
            if type(body) is not dict or set(body) != ({'operation'} if context else {'operation', 'arguments', 'expected_scope'}):
                raise ValueError()
            if context:
                result = await to_thread(self.application.context, auth[7:], body['operation'])
            else:
                result = await to_thread(self.application.execute, auth[7:], body['operation'], body['arguments'], body['expected_scope'])
            status = 200
        except InvalidCredential:
            status, result = 401, {'error': 'invalid_credential', 'recovery': 'reconcile_original_request'}
        except AccessDenied:
            status, result = 403, {'error': 'access_denied', 'recovery': 'reconcile_original_request'}
        except NotFound:
            status, result = 404, {'error': 'not_found'}
        except Conflict:
            status, result = 409, {'error': 'conflict', 'recovery': 'reconcile_original_request'}
        except (ValueError, TypeError, KeyError, UnicodeError, TimeoutError, RecursionError):
            status, result = 400, {'error': 'invalid_request'}
        except AccessUnavailable:
            status, result = 503, {'error': 'authority_unavailable', 'recovery': 'reconcile_original_request'}
        except Exception:
            # An uncertain native commit is not a safe invitation to create a
            # replacement request. Do not leak SQL, tokens or filesystem paths.
            status, result = 503, {'error': 'workspace_unavailable', 'recovery': 'reconcile_original_request'}
        raw = json.dumps(result, ensure_ascii=False, allow_nan=False).encode()
        await send({'type': 'http.response.start', 'status': status, 'headers': [
            (b'content-type', b'application/json'), (b'cache-control', b'no-store'),
            (b'x-content-type-options', b'nosniff'), (b'referrer-policy', b'no-referrer')]})
        await send({'type': 'http.response.body', 'body': raw})
