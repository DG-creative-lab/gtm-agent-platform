"""Explicit local owner-session permission, not hosted membership or a connection registry."""
from secrets import token_hex

from acquisition.youtube import demo_provider


class RehearsalDemoFunding:
    def __init__(self, scope, actor, provider):
        self.scope, self.actor = scope, actor
        demo_provider(provider)
        self.connection = {key: provider[key] for key in ('provider', 'account', 'connection_id', 'connection_generation')}
        self.enabled, self.generation = True, 1
        # A new session never silently reactivates an old session's funding grants.
        self._binding_id = 'local-demo-funding_' + token_hex(16)

    def require(self, scope, actor, provider):
        connection = {key: provider.get(key) for key in self.connection}
        if not self.enabled or scope != self.scope or actor != self.actor or connection != self.connection:
            raise PermissionError('Demo funding unavailable')
        return {'binding_id': self._binding_id, 'generation': self.generation}
