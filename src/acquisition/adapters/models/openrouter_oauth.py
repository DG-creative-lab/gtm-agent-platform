"""OpenRouter OAuth transport and verification of a bounded credit grant."""

import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from urllib.parse import urlencode

from acquisition.adapters.openrouter import BASE, NoRedirect
from acquisition.reasoning import ModelError


MAX_CREDIT_USD = Decimal("1")
MAX_LIFETIME_SECONDS = 3600
AUTH_URL = "https://openrouter.ai/auth"
GRANT_REJECTED = "Authorize a non-resetting OpenRouter key with at most $1 of credit and at most one hour of validity."


@dataclass(frozen=True)
class CreditGrant:
    limit: Decimal
    expires: float

    def public(self):
        return {
            "credit_limit_usd": str(self.limit),
            "expires_at": datetime.fromtimestamp(self.expires, timezone.utc).isoformat(),
        }


def authorization_url(callback, state, challenge):
    return AUTH_URL + "?" + urlencode({
        "callback_url": callback,
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "key_label": "Direct Acquisition",
        "limit": str(MAX_CREDIT_USD),
        "expiration": "1-hour",
    })


class OpenRouterOAuth:
    def __init__(self):
        self._opener = urllib.request.build_opener(NoRedirect())

    def _json(self, path, *, key=None, payload=None):
        headers = {"Authorization": "Bearer " + key} if key else {"Content-Type": "application/json"}
        data = json.dumps(payload).encode() if payload is not None else None
        request = urllib.request.Request(BASE + path, data=data, headers=headers)
        try:
            with self._opener.open(request, timeout=8) as response:
                raw = response.read(65_537)
                if response.status != 200 or len(raw) > 65_536:
                    raise ValueError
                result = json.loads(raw, parse_float=Decimal)
                if type(result) is not dict:
                    raise ValueError
                return result
        except urllib.error.HTTPError as error:
            error.close()
        except (OSError, ModelError, ValueError, RecursionError):
            pass
        raise ModelError("OpenRouter could not verify the connection. Try connecting again.") from None

    def exchange(self, code, verifier):
        key = self._json("/auth/keys", payload={
            "code": code,
            "code_verifier": verifier,
            "code_challenge_method": "S256",
        }).get("key")
        if type(key) is not str or not re.fullmatch(r"sk-or-v1-[a-f0-9]{64}", key):
            raise ModelError("OpenRouter returned an invalid connection.")
        return key

    def grant(self, key, now, *, fresh=False):
        data = self._json("/key", key=key).get("data")
        try:
            limit = data["limit"]
            remaining = data["limit_remaining"]
            expiry = datetime.fromisoformat(data["expires_at"])
            if (type(limit) not in (int, Decimal) or not 0 < limit <= MAX_CREDIT_USD
                    or limit != Decimal(limit).quantize(Decimal("0.01"))
                    or type(remaining) not in (int, Decimal) or not 0 < remaining <= limit
                    or (fresh and remaining != limit)
                    or data["limit_reset"] is not None or expiry.tzinfo is None
                    or data["is_management_key"] is not False
                    or data["is_provisioning_key"] is not False
                    or type(data["include_byok_in_limit"]) is not bool
                    or data["byok_usage"] != 0):
                raise ValueError
            expires = expiry.timestamp()
            if not now < expires <= now + MAX_LIFETIME_SECONDS:
                raise ValueError
        except (KeyError, TypeError, ValueError, OverflowError, ArithmeticError):
            raise ModelError(GRANT_REJECTED) from None
        return CreditGrant(Decimal(limit), expires)
