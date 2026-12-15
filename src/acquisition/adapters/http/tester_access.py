"""Separate, opt-in ASGI boundary. Does not expose or weaken the loopback server.

Receives actual upstream human Bearer evidence from a trusted login client/BFF.
The separate browser composition requires an explicit upstream session proof
port and serves the tester bundle. Neither composition implements login storage.
"""
from asyncio import to_thread, wait_for
import json
import time
import math
from pathlib import Path
from mimetypes import guess_type

from acquisition.application import PREPARATION_OPERATIONS, AccessWindow, AccessDenied, AccessUnavailable, InvalidCredential, TesterCommandRejected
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
    paths = frozenset({'/api/tester/commands', '/api/tester/context'})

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
            if scope['method'] != 'POST' or scope['path'] not in self.paths or scope.get('query_string', b''):
                raise NotFound()
            headers = {}
            for name, value in scope['headers']:
                name = name.decode('ascii').lower()
                if name in headers:
                    raise ValueError()
                headers[name] = value.decode('ascii')
            if (headers.get('origin') != self.origin
                    or headers.get('host') != self.origin.split('://', 1)[1]
                    or headers.get('content-type', '').split(';')[0] != 'application/json'):
                raise AccessDenied()
            self.validate_credentials(headers)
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
            result = await to_thread(self.dispatch, scope['path'], headers, body)
            status = 200
        except TesterCommandRejected as error:
            status = 404 if isinstance(error.cause, NotFound) else 409 if isinstance(error.cause, Conflict) else 400
            result = {'error': 'native_request_not_saved', error.flag: True, 'store_id': error.store_id}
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

    def validate_credentials(self, headers):
        # Bearer-only API: no cookies, query proof or browser role/scope claims.
        if 'cookie' in headers:
            raise AccessDenied()
        auth = headers.get('authorization', '')
        if not auth.startswith('Bearer ') or not auth[7:] or ' ' in auth[7:]:
            raise InvalidCredential()

    def dispatch(self, path, headers, body):
        context = path == '/api/tester/context'
        if type(body) is not dict or set(body) != ({'operation'} if context else {'operation', 'arguments', 'expected_scope'}):
            raise ValueError()
        credential = headers['authorization'][7:]
        if context:
            return self.application.context(credential, body['operation'])
        return self.application.execute(credential, body['operation'], body['arguments'], body['expected_scope'])


class TesterWorkspaceASGI(TesterASGI):
    paths = frozenset({'/api/tester/session', '/api/tester/commands'})

    def __init__(self, application, *, sessions, store_id, origin, environment, frontend_dist, identity_app=None):
        super().__init__(application, origin=origin, environment=environment)
        if sessions is None or type(store_id) is not str or not store_id:
            raise ValueError('An explicit server-only session proof adapter and store binding are required')
        self.sessions, self.store_id, self.identity_app = sessions, store_id, identity_app
        root = Path(frontend_dist).resolve()
        self.assets = {'/': (root / 'tester.html').read_bytes()}
        # Snapshot authored assets once. No runtime filesystem traversal or SPA
        # fallback can serve the loopback index, source, private files or API URLs.
        for folder in ('assets', 'brand'):
            for path in (root / folder).rglob('*'):
                if path.is_file() and path.resolve().is_relative_to(root):
                    self.assets['/' + path.relative_to(root).as_posix()] = path.read_bytes()
        self.assets['/mark.svg'] = (root / 'mark.svg').read_bytes()

    def validate_credentials(self, headers):
        if any(k in headers for k in ('authorization', 'x-workspace-token', 'x-intake-store')):
            raise AccessDenied()
        if not headers.get('cookie'):
            raise InvalidCredential()

    def dispatch(self, path, headers, body):
        context = path == '/api/tester/session'
        if type(body) is not dict or set(body) != (set() if context else {'operation', 'arguments', 'expected_scope'}):
            raise ValueError()
        csrf = None if context else headers.get('x-tester-csrf')
        if not context and not csrf:
            raise AccessDenied()
        proof = self.sessions.resolve(headers['cookie'], csrf)
        clock, monotonic = self.application.clock, self.application.monotonic
        # Freeze the original finite session deadline before any remote context
        # or policy request. Revalidation cannot extend it or refresh its proof.
        expires = proof.expires_at
        if type(expires) not in (int, float) or not math.isfinite(expires):
            raise AccessUnavailable()
        original = AccessWindow(expires, monotonic() + expires - clock(), clock, monotonic)
        original()

        def guard():
            original()
            current = self.sessions.check(proof)
            original()
            current()
            return AccessWindow(min(original.expires_at, current.expires_at),
                min(original.deadline, current.deadline), clock, monotonic)

        guard()()
        if context:
            result = self.application.context(proof.credential, 'companies.list', describe=True)
            guard()()
            return {**result, 'store_id': self.store_id, 'csrf_token': proof.csrf_token,
                'preparation_enabled': set(PREPARATION_OPERATIONS) <= self.application.operations}
        return self.application.execute(proof.credential, body['operation'], body['arguments'],
            body['expected_scope'], request_guard=guard)

    async def __call__(self, scope, receive, send):
        if scope['type'] == 'lifespan' and self.identity_app is not None:
            await self.identity_app(scope, receive, send)
            return
        if scope['type'] != 'http':
            await super().__call__(scope, receive, send)
            return
        headers = scope.get('headers', [])
        hosts = [v for k, v in headers if k.lower() == b'host']
        if hosts != [self.origin.split('://', 1)[1].encode()]:
            await self.static_response(send, 403, b'', 'text/plain')
            return
        if scope['path'] in {'/login', '/callback', '/session', '/logout'} and self.identity_app is not None:
            # The supplied BFF retains its own Origin, state/nonce, CSRF and
            # callback parsing. No product code decodes or exchanges OIDC proof.
            await self.identity_app(scope, receive, send)
            return
        if scope['method'] == 'GET' and scope['path'] in self.assets and not scope.get('query_string', b''):
            sites = [v for k, v in headers if k.lower() == b'sec-fetch-site']
            if sites and sites != [b'same-origin'] and scope['path'] != '/':
                await self.static_response(send, 403, b'', 'text/plain')
                return
            content_type = 'text/html' if scope['path'] == '/' else guess_type(scope['path'])[0] or 'application/octet-stream'
            await self.static_response(send, 200, self.assets[scope['path']], content_type)
            return
        await super().__call__(scope, receive, send)

    async def static_response(self, send, status, content, content_type):
        await send({'type': 'http.response.start', 'status': status, 'headers': [
            (b'content-type', content_type.encode()), (b'cache-control', b'no-store'),
            (b'x-content-type-options', b'nosniff'), (b'referrer-policy', b'no-referrer'),
            (b'x-frame-options', b'DENY'), (b'cross-origin-resource-policy', b'same-origin'),
            (b'content-security-policy', b"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")]})
        await send({'type': 'http.response.body', 'body': content})
