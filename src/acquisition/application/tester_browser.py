"""Server-only browser proof port. No session DTO can implement this authority.

The identity BFF owns opaque cookies, CSRF, finite expiry, replacement and logout.
A consumer adapter must recheck its authoritative shared store on every check.
There is deliberately no default adapter until the upstream consumer contract ships.
"""
from dataclasses import dataclass
from typing import Protocol
from acquisition.application.tester_access import AccessWindow


@dataclass(frozen=True, repr=False)
class TesterBrowserProof:
    credential: str
    csrf_token: str
    expires_at: float
    binding: str


class TesterBrowserSessions(Protocol):
    def resolve(self, cookie: str, csrf: str | None) -> TesterBrowserProof:
        """Resolve actual human proof; validate session-bound CSRF when supplied.

        Raise InvalidCredential for absent/expired/replaced/revoked sessions,
        AccessDenied for invalid CSRF and AccessUnavailable on store failure.
        Never return a browser DTO, service token or fallback operator credential.
        """
        ...

    def check(self, proof: TesterBrowserProof) -> AccessWindow:
        """Fresh authoritative lineage/expiry check of the SAME proof and binding.

        Check both wall and monotonic expiry; never refresh or replace the proof.
        Called before dispatch, after staging and before return. Its narrowed
        window also gates actual SQLite/Hrana commit.
        """
        ...
