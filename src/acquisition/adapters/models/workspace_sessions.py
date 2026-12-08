"""Ephemeral OpenRouter connections for the local workspace."""

import base64
import hashlib
import re
import secrets
import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from threading import Lock
from uuid import UUID

from acquisition.adapters.models.openrouter_oauth import CreditGrant, OpenRouterOAuth, authorization_url
from acquisition.adapters.openrouter import OpenRouter, WORKSPACE_PRICE_TIERS, workspace_models
from acquisition.contracts import Conflict, digest
from acquisition.application.workspace import BrowserModelScope, ModelSessionExpired, ModelSelectionRejected
from acquisition.reasoning import ModelConfig, ModelError, ModelGateway


@dataclass
class Connection:
    tab: str
    binding: str
    gateway: ModelGateway
    expires: float
    scope: BrowserModelScope | None = None
    grant: CreditGrant | None = None


@dataclass
class AuthorizationAttempt:
    state: str
    verifier: str
    expires: float
    used: bool = False


class OAuthGateway:
    def __init__(self, key, grant, gateway, verify):
        self._key, self._grant, self._gateway, self._verify = key, grant, gateway, verify

    def complete(self, request):
        try:
            self._verify(self._key, self._grant)
        except ModelError:
            # The completion endpoint was never reached.
            raise ModelError("openrouter_funding_unavailable") from None
        return self._gateway.complete(request)


class WorkspaceSessions:
    idle_seconds = 300
    max_connections = 32
    authorization_seconds = 300

    def __init__(self, legacy_gateway, *, legacy_available=lambda: True, gateway_factory=None, catalogue_source=None,
                 clock=None, wall_clock=None, oauth=None, default_model="openai/gpt-6.1-terra", legacy_profile=False):
        self._clock = clock or time.monotonic
        self._wall_clock = wall_clock or time.time
        self._oauth = oauth if oauth is not None else OpenRouterOAuth()
        if (not re.fullmatch(r"[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-]+(?::free)?", default_model)
                or len(default_model) > 160 or default_model.startswith("openrouter/")):
            raise ValueError("Configure one exact OpenRouter model ID")
        self.default_model = default_model
        self._legacy_profile = legacy_profile
        self._legacy_gateway = legacy_gateway
        self._legacy_available = legacy_available
        self._gateway_factory = gateway_factory
        self._catalogue_source = catalogue_source
        self._browser = ContextVar("workspace_browser_model", default=None)
        self._operator = ContextVar("workspace_operator_offer", default=None)
        self._connections = {}
        self._attempts = {}
        self._connection_lock = Lock()
        self._catalogue_lock = Lock()
        self._catalogue = []
        self._refresh_at = 0

    def catalogue(self):
        with self._catalogue_lock:
            if self._clock() >= self._refresh_at:
                self._catalogue = (self._catalogue_source or workspace_models)()
                self._refresh_at = self._clock() + 300
            return self._catalogue

    @staticmethod
    def _check_tab(session):
        try:
            if str(UUID(session or "", version=4)) != session:
                raise ValueError
        except ValueError:
            raise ValueError("Reload the workspace to establish a browser model session.") from None

    def connect(self, key, session, previous=None):
        if not key or not re.fullmatch(r"[A-Za-z0-9_-]{32,512}", key):
            raise ValueError("Enter a valid OpenRouter API key.")
        self._check_tab(session)
        binding = digest({"purpose": "openrouter-browser/v1", "session": session, "key": key})
        gateway = (self._gateway_factory or OpenRouter)(key)
        gateway.validate_key()
        handle = secrets.token_urlsafe(32)
        with self._connection_lock:
            now = self._clock()
            self._prune(now)
            prior = self._connections.get(previous)
            if prior and (prior.tab != session or prior.scope is not None):
                raise Conflict("The previous connection belongs to another browser session.")
            # Reconnecting an identical key and tab also supersedes its old handle
            # when the original acknowledgement was lost.
            replaced = [h for h, c in self._connections.items() if h == previous or c.binding == binding]
            if len(self._connections) - len(replaced) >= self.max_connections:
                raise Conflict("Too many OpenRouter connections. Remove an existing connection and retry.")
            for h in replaced:
                del self._connections[h]
            self._connections[handle] = Connection(session, binding, gateway, now + self.idle_seconds)
        return {"handle": handle, "binding": binding}

    def _prune(self, now):
        wall_now = self._wall_clock()
        for handle in [h for h, c in self._connections.items()
                       if c.expires <= now or (c.grant and c.grant.expires <= wall_now)]:
            del self._connections[handle]
        for owner in [owner for owner, attempt in self._attempts.items() if attempt.expires <= now]:
            del self._attempts[owner]

    def expire(self):
        with self._connection_lock:
            self._prune(self._clock())

    def disconnect(self, handle, tab):
        with self._connection_lock:
            current = self._connections.get(handle)
            if current and current.tab == tab and current.scope is None:
                del self._connections[handle]

    def _linked(self, scope, tab):
        return next(((h, c) for h, c in self._connections.items() if c.scope == scope and c.tab == tab), None)

    def begin_oauth(self, scope, tab):
        self._check_tab(tab)
        owner = (scope, tab)
        with self._connection_lock:
            now = self._clock()
            self._prune(now)
            if self._linked(scope, tab):
                raise Conflict("Disconnect the current OpenRouter connection before connecting again.")
            if owner not in self._attempts and len(self._attempts) >= self.max_connections:
                raise Conflict("Too many OpenRouter connection attempts. Try again in a few minutes.")
            state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
            self._attempts[owner] = AuthorizationAttempt(state, verifier, now + self.authorization_seconds)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        return {"authorization_url": authorization_url(scope.origin + "/openrouter/callback", state, challenge)}

    def complete_oauth(self, scope, tab, state, code):
        self._check_tab(tab)
        if (type(state) is not str or not re.fullmatch(r"[A-Za-z0-9_-]{43}", state)
                or type(code) is not str or not re.fullmatch(r"[!-~]{1,1024}", code)):
            raise ValueError("OpenRouter did not return a valid authorization.")
        owner = (scope, tab)
        with self._connection_lock:
            self._prune(self._clock())
            attempt = self._attempts.get(owner)
            if attempt is None or attempt.used or not secrets.compare_digest(attempt.state, state):
                raise Conflict("The OpenRouter authorization expired or belongs to a different workspace session.")
            attempt.used = True
        try:
            key = self._oauth.exchange(code, attempt.verifier)
            grant = self._oauth.grant(key, self._wall_clock(), fresh=True)
            handle = secrets.token_urlsafe(32)
            binding = digest({"purpose": "openrouter-oauth/v1", "connection": secrets.token_urlsafe(32)})
            gateway = OAuthGateway(key, grant, (self._gateway_factory or OpenRouter)(key),
                                   lambda key, grant: self._verify_dispatch(handle, key, grant))
            with self._connection_lock:
                now = self._clock()
                self._prune(now)
                if self._attempts.get(owner) is not attempt:
                    raise Conflict("The OpenRouter authorization expired or was replaced.")
                lifetime = grant.expires - self._wall_clock()
                if lifetime <= 0 or len(self._connections) >= self.max_connections:
                    raise Conflict("The OpenRouter connection expired or the workspace is at capacity.")
                self._connections[handle] = Connection(tab, binding, gateway, now + lifetime, scope, grant)
                return self._oauth_status(scope, tab)
        finally:
            with self._connection_lock:
                if self._attempts.get(owner) is attempt:
                    del self._attempts[owner]

    def _oauth_status(self, scope, tab):
        existing = self._linked(scope, tab)
        if not existing:
            return {"connection": None}
        handle, connection = existing
        return {"connection": {
            "handle": handle,
            "binding": connection.binding,
            "source": "oauth",
            "model": {"id": self.default_model, "name": self.default_model, "tier": self._default_tier()},
            **connection.grant.public(),
        }}

    def oauth_status(self, scope, tab):
        self._check_tab(tab)
        with self._connection_lock:
            self._prune(self._clock())
            return self._oauth_status(scope, tab)

    def disconnect_oauth(self, scope, tab, handle):
        self._check_tab(tab)
        with self._connection_lock:
            existing = self._linked(scope, tab)
            if existing and existing[0] == handle:
                del self._connections[handle]
                self._attempts.pop((scope, tab), None)

    def _verify_dispatch(self, handle, key, grant):
        self._require_live_oauth(handle)
        if self._oauth.grant(key, self._wall_clock()) != grant:
            raise ModelError("OpenRouter changed this connection's credit limit or expiry.")
        self._require_live_oauth(handle)

    def _require_live_oauth(self, handle):
        with self._connection_lock:
            self._prune(self._clock())
            if handle not in self._connections:
                raise ModelError("The OpenRouter connection expired or was disconnected.")

    @contextmanager
    def browser(self, handle, tab, model=None, tier=None, *, scope=None):
        with self._connection_lock:
            now = self._clock()
            self._prune(now)
            current = self._connections.get(handle)
            if current is None or current.tab != tab or (current.scope is not None and current.scope != scope):
                raise ModelSessionExpired("The OpenRouter connection is unavailable in this session.")
            if current.scope is None:
                current.expires = now + self.idle_seconds
        context = self._browser.set((current, model, tier))
        try:
            yield
        finally:
            self._browser.reset(context)

    @property
    def binding(self):
        current = self._browser.get()
        return current[0].binding if current else None

    def legacy_available(self):
        return self._legacy_available()

    @property
    def has_selection_context(self):
        return self._browser.get() is not None or self._operator.get() is not None

    def _default_tier(self):
        return "Terra" if self.default_model == "openai/gpt-6.1-terra" else "Standard"

    @contextmanager
    def operator(self, offer):
        token = self._operator.set((offer,))
        try:
            yield
        finally:
            self._operator.reset(token)

    def selected(self, max_calls):
        current = self._browser.get()
        if current is None:
            config = ModelConfig(self.default_model, max_calls=max_calls, force_tool_choice=True,
                               max_completion_usd_per_million=5 if self._default_tier() == "Terra" else 2)
            consent = self._operator.get()
            if consent is not None:
                expected = {
                    "model": config.model,
                    "max_prompt_usd_per_million": 0 if config.model.endswith(":free") else config.max_prompt_usd_per_million,
                    "max_completion_usd_per_million": 0 if config.model.endswith(":free") else config.max_completion_usd_per_million,
                }
                offer = consent[0]
                if (type(offer) is not dict or offer != expected
                        or any(type(offer.get(key)) not in (int, float) for key in
                               ("max_prompt_usd_per_million", "max_completion_usd_per_million"))):
                    raise ModelSelectionRejected("The operator model or rate limits changed. Reload and confirm the current offer.")
            return config
        connection, model, tier = current
        if connection.scope is not None:
            if model != self.default_model or tier != self._default_tier():
                raise ModelSelectionRejected("The default model changed. Reload and confirm the current model for new work.")
            return ModelConfig(self.default_model, max_calls=max_calls, force_tool_choice=True,
                               browser_binding=connection.binding,
                               max_completion_usd_per_million=5 if self._default_tier() == "Terra" else 2)
        entry = next((entry for entry in self.catalogue() if entry["id"] == model), None) if model else None
        if entry is None or tier not in WORKSPACE_PRICE_TIERS:
            raise ModelSelectionRejected("Choose an available OpenRouter model in the composer.")
        prompt, completion = WORKSPACE_PRICE_TIERS[tier]
        current_prompt, current_completion = WORKSPACE_PRICE_TIERS[entry["tier"]]
        if current_prompt > prompt or current_completion > completion:
            raise ModelSelectionRejected("This model moved to a higher price tier. Choose a model again before retrying.")
        return ModelConfig(model, max_calls=max_calls, force_tool_choice=True, browser_binding=connection.binding,
                           max_prompt_usd_per_million=prompt, max_completion_usd_per_million=completion)

    def matches(self, frozen):
        return (frozen or {}).get("browser_binding") == self.binding

    def frozen(self, payload, *, max_calls=None):
        if not payload or (self._legacy_profile and not payload.get("browser_binding")):
            return None
        config = ModelConfig(**payload)
        return replace(config, max_calls=max_calls) if max_calls is not None else config

    def gateway(self, config):
        if not config.browser_binding:
            return self._legacy_gateway()
        if config.browser_binding != self.binding:
            raise Conflict("Continue this request from its original OpenRouter session.")
        return self._browser.get()[0].gateway
