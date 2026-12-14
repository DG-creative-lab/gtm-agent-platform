"""Optional private-package bridge. No Gateplane internals or second session store."""
import asyncio
from concurrent.futures import TimeoutError as FutureTimeout, CancelledError
import ssl
import time
import re

from acquisition.application import AccessWindow, InvalidCredential, AccessDenied, AccessUnavailable


GATEPLANE_COMMIT = '6f09014fe6e5d0d085ad3b471ce1f52def86d88e'


def require_versions(*, browser=True):
    from gateplane_client import __version__ as client_version, build_identity as client_identity
    if client_version != '0.1.0':
        raise ValueError('Install the pinned private access client version')
    identities = {'gateplane-access-client': client_identity()}
    if browser:
        from gateplane_browser import __version__ as browser_version, build_identity as browser_identity
        if browser_version != '0.1.0':
            raise ValueError('Install the pinned private browser version')
        identities['gateplane-browser'] = browser_identity()
    for name, identity in identities.items():
        if (type(identity) is not dict or set(identity) != {'package','version','source_commit','manifest_sha256','package_sha256'}
                or identity['package'] != name or identity['version'] != '0.1.0'
                or not re.fullmatch(r'[0-9a-f]{40}', identity['source_commit'])
                or any(not re.fullmatch(r'[0-9a-f]{64}', identity[key]) for key in ('manifest_sha256','package_sha256'))):
            raise ValueError('Install attributable private Gateplane artifacts')
    if len({identity['source_commit'] for identity in identities.values()}) != 1:
        raise ValueError('Install Gateplane packages from the same reviewed source')
    if any(identity['source_commit'] != GATEPLANE_COMMIT for identity in identities.values()):
        raise ValueError('Install Gateplane artifacts from the pinned reviewed source')
    return identities


class InstalledAccessHTTP:
    def __init__(self, endpoint, credential, environment, tls):
        from gateplane_client import AccessHTTP
        require_versions(browser=False)
        self.client = AccessHTTP(endpoint, credential, environment=environment, tls_context=tls)

    def post(self, path, payload):
        from gateplane_client import AccessDenied as Denied, InvalidCredential as Invalid, AccessUnavailable as Unavailable, AccessConflict
        from acquisition.contracts import Conflict
        try:
            return self.client.post(path, payload)
        except Invalid:
            raise InvalidCredential('Current identity proof is required') from None
        except Denied:
            raise AccessDenied('Current workspace access is required') from None
        except AccessConflict:
            raise Conflict('Current request binding changed') from None
        except Unavailable:
            raise AccessUnavailable('Current access authority is unavailable') from None


class InstalledBrowser:
    def __init__(self, settings, secrets):
        from gateplane_browser import (ApplicationRegistration, BrowserProfile, ApplicationInvitationProfile,
            AuthlibBrowserProvider, HTTPBrowserContext, HTTPBrowserInvitations, RedisBrowserSessions, create_backend)
        from redis.asyncio import Redis
        self.package_provenance = require_versions()
        self.loop = None
        self.tls = ssl.create_default_context(cafile=settings.get('ca_file'))
        profile = dict(settings['profile'])
        profile['application'] = ApplicationRegistration(**profile['application'])
        if profile.get('invitation_profile') is not None:
            profile['invitation_profile'] = ApplicationInvitationProfile(**profile['invitation_profile'])
        self.profile = BrowserProfile(**profile)
        self.redis = Redis.from_url(secrets['redis_url'], decode_responses=True,
            socket_connect_timeout=2, socket_timeout=2)
        self.provider = AuthlibBrowserProvider(self.profile, client_secret=secrets['human_client_secret'],
            control_client_id=settings['control_client_id'], control_secret=secrets['control_client_secret'], tls_context=self.tls)
        store = RedisBrowserSessions(self.redis, self.profile.digest, secrets['redis_encryption_key'])
        endpoint = settings['gateplane_origin'].rstrip('/')
        context = HTTPBrowserContext(endpoint + '/api/v2/access/context', self.provider.control_token, tls_context=self.tls)
        invitations = (HTTPBrowserInvitations(self.profile.invitation_profile, endpoint + '/api/v2/access/invitations/accept',
            self.provider.control_token, tls_context=self.tls)
            if self.profile.invitation_profile is not None else None)
        self.backend = create_backend(self.profile, store, self.provider, context,
            invitations=invitations, return_to_workspace=True)

    def call(self, coroutine):
        from gateplane_browser import BrowserInvalid, BrowserDenied, BrowserUnavailable
        try:
            owner = asyncio.get_running_loop()
        except RuntimeError:
            owner = None
        loop = self.loop
        if loop is None or not loop.is_running() or owner is loop:
            coroutine.close()
            raise AccessUnavailable('The browser service is not ready')
        try:
            future = asyncio.run_coroutine_threadsafe(coroutine, loop)
        except RuntimeError:
            coroutine.close()
            raise AccessUnavailable() from None
        try:
            return future.result(3)
        except BrowserInvalid:
            raise InvalidCredential() from None
        except BrowserDenied:
            raise AccessDenied() from None
        except (BrowserUnavailable, FutureTimeout, CancelledError):
            future.cancel()
            raise AccessUnavailable() from None

    def resolve(self, cookie, csrf):
        return self.call(self.backend.sessions.resolve(cookie, csrf))

    def check(self, proof):
        window = self.call(self.backend.sessions.check(proof))
        return AccessWindow(window.expires_at, window.deadline, time.time, time.monotonic)

    def credential(self):
        return self.call(self.provider.control_token())

    async def __call__(self, scope, receive, send):
        if scope['type'] == 'lifespan':
            self.loop = asyncio.get_running_loop()
            try:
                await self.backend.app(scope, receive, send)
            finally:
                self.loop = None
                await self.redis.aclose()
        elif self.loop is None:
            await send({'type':'http.response.start','status':503,'headers':[(b'cache-control',b'no-store')]})
            await send({'type':'http.response.body','body':b''})
        else:
            await self.backend.app(scope, receive, send)
