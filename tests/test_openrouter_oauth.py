import base64
import hashlib
import io
import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timezone
from threading import Event
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from acquisition.adapters.models.openrouter_oauth import OpenRouterOAuth
from acquisition.adapters.models.workspace_sessions import WorkspaceSessions
from acquisition.application.workspace import BrowserModelScope, ModelSelectionRejected, ModelSessionExpired
from acquisition.contracts import Conflict
from acquisition.reasoning import ModelError
from acquisition.reasoning import ModelConfig, Inference


class Response(io.BytesIO):
    status = 200


class OpenRouterOAuthTests(unittest.TestCase):
    def setUp(self):
        self.now = 1793404800.
        self.key = "sk-or-v1-" + "a" * 64
        self.scope = BrowserModelScope("org-a", "workspace-a", "operator-a", "http://localhost:8768")
        self.tab = str(uuid4())
        self.gateway = Mock()
        self.gateway.complete.return_value = {"answer": "saved"}
        self.opened = []
        self.metadata = {
            "limit": 1,
            "limit_remaining": 1,
            "limit_reset": None,
            "expires_at": datetime.fromtimestamp(self.now + 3600, timezone.utc).isoformat(),
            "is_management_key": False,
            "is_provisioning_key": False,
            "include_byok_in_limit": False,
            "byok_usage": 0,
        }
        self.oauth = OpenRouterOAuth()
        self.oauth._opener = Mock(open=self._open)
        self.sessions = self._sessions()

    def _sessions(self):
        return WorkspaceSessions(
            lambda: self.fail("Unexpected operator funding"), legacy_available=lambda: False,
            gateway_factory=lambda _: self.gateway, clock=lambda: self.now, wall_clock=lambda: self.now,
            oauth=self.oauth, default_model="vendor/pilot",
        )

    def _open(self, request, *, timeout):
        self.opened.append(request)
        if request.full_url == "https://openrouter.ai/api/v1/auth/keys":
            self.assertEqual(request.get_method(), "POST")
            return Response(json.dumps({"key": self.key}).encode())
        self.assertEqual(request.full_url, "https://openrouter.ai/api/v1/key")
        self.assertEqual(request.get_method(), "GET")
        self.assertEqual(request.get_header("Authorization"), "Bearer " + self.key)
        return Response(json.dumps({"data": self.metadata}).encode())

    def _start(self):
        result = self.sessions.begin_oauth(self.scope, self.tab)
        url = urlsplit(result["authorization_url"])
        self.assertEqual((url.scheme, url.netloc, url.path), ("https", "openrouter.ai", "/auth"))
        return {key: values[0] for key, values in parse_qs(url.query).items()}

    def _connect(self):
        state = self._start()["state"]
        return self.sessions.complete_oauth(self.scope, self.tab, state, "fixture-code")["connection"]

    def test_exchange_binds_pkce_to_the_original_actor_workspace_origin_and_tab(self):
        authorization = self._start()
        self.assertEqual(authorization["callback_url"], self.scope.origin + "/openrouter/callback")
        self.assertEqual(authorization["code_challenge_method"], "S256")
        self.assertEqual(authorization["limit"], "1")
        self.assertEqual(authorization["expiration"], "1-hour")
        for scope, tab in (
            (replace(self.scope, organization="org-b"), self.tab),
            (replace(self.scope, workspace="workspace-b"), self.tab),
            (replace(self.scope, actor="operator-b"), self.tab),
            (replace(self.scope, origin="http://127.0.0.1:8768"), self.tab),
            (self.scope, str(uuid4())),
        ):
            with self.subTest(scope=scope, tab=tab):
                with self.assertRaises(Conflict):
                    self.sessions.complete_oauth(scope, tab, authorization["state"], "fixture-code")
        self.assertEqual(self.opened, [])

        result = self.sessions.complete_oauth(self.scope, self.tab, authorization["state"], "fixture-code")
        exchange = json.loads(self.opened[0].data)
        digest = hashlib.sha256(exchange["code_verifier"].encode()).digest()
        challenge = base64.urlsafe_b64encode(digest).decode().rstrip("=")
        self.assertEqual(challenge, authorization["code_challenge"])
        self.assertEqual(exchange["code"], "fixture-code")
        self.assertEqual(exchange["code_challenge_method"], "S256")
        self.assertEqual(self.sessions.oauth_status(self.scope, self.tab), result)
        connection = result["connection"]
        self.assertEqual(connection["credit_limit_usd"], "1")
        self.assertEqual(connection["expires_at"], self.metadata["expires_at"])
        self.assertNotIn(self.key, json.dumps(result))
        self.assertNotIn(exchange["code_verifier"], json.dumps(result))
        self.assertEqual(self._sessions().oauth_status(self.scope, self.tab), {"connection": None})
        with self.assertRaises(Conflict):
            self.sessions.complete_oauth(self.scope, self.tab, authorization["state"], "fixture-code")
        self.assertEqual(len(self.opened), 2)

    def test_only_a_bounded_unused_authorization_can_install_a_connection(self):
        original = self.metadata.copy()
        for change in (
            {"limit": None}, {"limit": 1.25}, {"limit": float("nan")},
            {"limit_remaining": 0}, {"limit_remaining": 0.5}, {"limit_reset": "weekly"}, {"expires_at": None},
            {"expires_at": "2099-01-01T00:00:00Z"}, {"is_management_key": True},
        ):
            with self.subTest(change=change):
                self.metadata = original | change
                state = self._start()["state"]
                with self.assertRaises(ModelError):
                    self.sessions.complete_oauth(self.scope, self.tab, state, "fixture-code")
                with self.assertRaises(Conflict):
                    self.sessions.complete_oauth(self.scope, self.tab, state, "fixture-code")
                self.assertEqual(self.sessions.oauth_status(self.scope, self.tab), {"connection": None})
        self.metadata = original
        expired = self._start()["state"]
        self.now += self.sessions.authorization_seconds
        with self.assertRaises(Conflict):
            self.sessions.complete_oauth(self.scope, self.tab, expired, "fixture-code")
        self.gateway.complete.assert_not_called()

    def test_a_replaced_authorization_cannot_install_after_an_in_flight_exchange(self):
        state = self._start()["state"]
        entered, release = Event(), Event()
        exchange = self.oauth.exchange

        def delay_exchange(code, verifier):
            entered.set()
            if not release.wait(5):
                self.fail("Fixture did not release OpenRouter")
            return exchange(code, verifier)

        self.oauth.exchange = delay_exchange
        with ThreadPoolExecutor() as pool:
            response = pool.submit(self.sessions.complete_oauth, self.scope, self.tab, state, "fixture-code")
            try:
                self.assertTrue(entered.wait(5))
                with self.assertRaises(Conflict):
                    self.sessions.complete_oauth(self.scope, self.tab, state, "fixture-code")
                replacement = self._start()["state"]
            finally:
                release.set()
            with self.assertRaises(Conflict):
                response.result(timeout=5)
        self.assertEqual(self.sessions.oauth_status(self.scope, self.tab), {"connection": None})
        self.assertEqual(len(self.opened), 2)
        self.sessions.complete_oauth(self.scope, self.tab, replacement, "replacement-code")
        self.assertIsNotNone(self.sessions.oauth_status(self.scope, self.tab)["connection"])

    def test_terra_default_sends_its_reviewed_prices_and_old_work_keeps_its_limits(self):
        self.sessions.default_model = "openai/gpt-6.1-terra"
        operator = self.sessions.selected(5)
        self.assertIsNone(operator.browser_binding)
        self.assertEqual(self.sessions.frozen(operator.payload()), operator)
        connection = self._connect()
        self.assertEqual(connection["model"]["tier"], "Terra")
        with self.sessions.browser(connection["handle"], self.tab, connection["model"]["id"], "Terra", scope=self.scope):
            frozen = self.sessions.selected(2)
        self.assertEqual(frozen.model, "openai/gpt-6.1-terra")
        self.assertEqual(frozen.max_completion_usd_per_million, 5)
        request = Inference(self.gateway, None, frozen, lambda: self.now).prepare_request([], [])
        self.assertEqual(request["provider"]["max_price"], {"prompt": 1, "completion": 5, "request": 0})
        self.assertEqual(request["max_tokens"], 1600)
        self.assertEqual(request["tool_choice"], "required")
        self.assertEqual(frozen.max_calls, 2)
        self.sessions.default_model = "openai/gpt-oss-120b"
        self.assertEqual(ModelConfig(**frozen.payload()), frozen)
        with self.sessions.browser(connection["handle"], self.tab, self.sessions.default_model, "Standard", scope=self.scope):
            self.assertEqual(self.sessions.selected(2).max_completion_usd_per_million, 2)
        with self.assertRaises(ValueError):
            ModelConfig("openai/gpt-oss-120b", max_completion_usd_per_million=5)
        with self.assertRaises(ValueError):
            ModelConfig("openai/gpt-6.1-terra", max_completion_usd_per_million=5.01)

    def test_frozen_work_uses_its_original_model_and_expired_or_replaced_funding_cannot_dispatch(self):
        connection = self._connect()
        handle = connection["handle"]
        with self.sessions.browser(handle, self.tab, "vendor/pilot", "Standard", scope=self.scope):
            frozen = self.sessions.selected(2)
            gateway = self.sessions.gateway(frozen)
        self.sessions.default_model = "vendor/next"
        with self.sessions.browser(handle, self.tab, "vendor/pilot", "Standard", scope=self.scope):
            with self.assertRaises(ModelSelectionRejected):
                self.sessions.selected(2)
            self.assertEqual(self.sessions.gateway(frozen).complete({}), {"answer": "saved"})
        with self.sessions.browser(handle, self.tab, "vendor/next", "Standard", scope=self.scope):
            self.assertEqual(self.sessions.selected(2).model, "vendor/next")
        with self.assertRaises(ModelSessionExpired), self.sessions.browser(handle, str(uuid4()), scope=self.scope):
            self.fail("A different tab acquired the connection")
        self.metadata["limit_reset"] = "daily"
        with self.assertRaisesRegex(ModelError, "openrouter_funding_unavailable"):
            gateway.complete({})
        self.metadata["limit_reset"] = None
        self.sessions.disconnect_oauth(self.scope, self.tab, handle)
        with self.assertRaisesRegex(ModelError, "openrouter_funding_unavailable"):
            gateway.complete({})
        fresh = self._connect()
        with self.sessions.browser(fresh["handle"], self.tab, scope=self.scope):
            with self.assertRaises(Conflict):
                self.sessions.gateway(frozen)
        self.now += 3600
        with self.assertRaises(ModelSessionExpired), self.sessions.browser(fresh["handle"], self.tab, scope=self.scope):
            self.fail("An expired connection was accepted")
        self.assertEqual(self.sessions.oauth_status(self.scope, self.tab), {"connection": None})
        self.gateway.complete.assert_called_once()
