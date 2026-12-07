"""Product-owned tester commands. Gateplane access never grants business approval.

This deliberately exposes intake drafts and recorded outcomes only. Conversation,
generation, campaign review, delivery and worker admission are separate integrations.
"""
from typing import Protocol
from collections.abc import Callable
from dataclasses import dataclass
import json

from acquisition.contracts import Conflict, NotFound, canonical
from acquisition.application.workspace.intake import WorkspaceIntake
from acquisition.application.workspace.outcomes import WorkspaceOutcomes


class AccessDenied(Exception):
    pass


class AccessUnavailable(Exception):
    pass


class InvalidCredential(AccessDenied):
    pass


@dataclass(frozen=True)
class AccessWindow:
    """One fresh decision's bounds, never a saved authorization receipt."""
    expires_at: float
    deadline: float
    clock: Callable[[], float]
    monotonic: Callable[[], float]

    def __call__(self):
        if self.monotonic() >= self.deadline or self.clock() >= self.expires_at:
            raise AccessUnavailable('The access decision expired before use')

    def commit_deadline(self):
        self()
        # Translate the remaining monotonic allowance conservatively for the
        # remote SQL clock. Transport time cannot extend the original decision.
        return min(self.expires_at, self.clock() + self.deadline - self.monotonic())


class TesterAuthority(Protocol):
    def context(self, credential: str, capability: str) -> dict: ...
    def scope_id(self, principal: dict) -> str: ...
    def authorize(self, credential: str, principal: dict, operation: str,
                  arguments: dict, effect: str) -> AccessWindow: ...


class TesterApplications(Protocol):
    def invoke(self, principal: dict, check, operation: str, arguments: dict) -> dict: ...


# Exact, bounded capabilities. A role label or platform admin is never a bypass.
OPERATIONS = {
    'companies.list': ('acquisition:intake.read.v1', 'read', {'after_id', 'limit'}),
    'companies.get': ('acquisition:intake.read.v1', 'read', {'id', 'revision'}),
    'companies.save': ('acquisition:intake.write.v1', 'write', {'payload'}),
    'briefs.list': ('acquisition:intake.read.v1', 'read', {'after_id', 'limit'}),
    'briefs.get': ('acquisition:intake.read.v1', 'read', {'id', 'revision'}),
    'briefs.save': ('acquisition:intake.write.v1', 'write', {'payload'}),
    'outcomes.list': ('acquisition:outcomes.read.v1', 'read', {'company_id', 'after_id'}),
    'outcomes.view': ('acquisition:outcomes.read.v1', 'read', {'cohort_id'}),
    'outcomes.snapshot': ('acquisition:outcomes.read.v1', 'read', {'cohort_id', 'report_id'}),
    'outcomes.download': ('acquisition:outcomes.read.v1', 'read', {'cohort_id', 'report_id', 'snapshot_id'}),
    'outcomes.receipt': ('acquisition:outcomes.read.v1', 'read', {'operation', 'request_id'}),
    'outcomes.preview': ('acquisition:outcomes.write.v1', 'read', {'operation', 'payload'}),
    'outcomes.command': ('acquisition:outcomes.write.v1', 'write', {'operation', 'payload'}),
}


def operation_spec(operation, arguments):
    if type(operation) is not str or operation not in OPERATIONS:
        raise AccessDenied('This tester capability is not installed')
    capability, effect, fields = OPERATIONS[operation]
    if type(arguments) is not dict or set(arguments) != fields:
        raise ValueError('Use the exact tester command fields')
    if operation.startswith('outcomes.') and operation.rsplit('.', 1)[1] in {'preview', 'command', 'receipt'}:
        if arguments['operation'] not in {'register', 'import', 'finalize'}:
            raise ValueError('Use an installed recorded outcome operation')
    return capability, effect


class TesterAccess:
    def __init__(self, authority: TesterAuthority, applications: TesterApplications, *, operations=None):
        self.authority, self.applications = authority, applications
        self.operations = frozenset(OPERATIONS if operations is None else operations)
        if not self.operations or not self.operations <= OPERATIONS.keys():
            raise ValueError('Select installed tester operations')

    def context(self, credential, operation):
        # This identifies a potential request scope, not execution permission.
        if type(operation) is not str or operation not in self.operations:
            raise AccessDenied('This tester capability is not installed')
        principal = self.authority.context(credential, OPERATIONS[operation][0])
        return {'scope_id': self.authority.scope_id(principal)}

    def execute(self, credential, operation, arguments, expected_scope):
        if type(operation) is not str or operation not in self.operations:
            raise AccessDenied('This tester capability is not installed')
        # Freeze caller-owned inputs before either remote admission or SQL.
        arguments = json.loads(canonical(arguments))
        capability, effect = operation_spec(operation, arguments)
        principal = self.authority.context(credential, capability)
        if type(expected_scope) is not str or expected_scope != self.authority.scope_id(principal):
            raise Conflict('Recover this request in its original workspace and actor scope')

        def check():
            return self.authority.authorize(credential, principal, operation, arguments, effect)

        check()()
        result = self.applications.invoke(principal, check, operation, arguments)
        # Historical receipts and downloads need fresh permission too. If this
        # fails after commit, only the original native request may be reconciled.
        check()()
        return result


def invoke_native(intake: WorkspaceIntake, outcomes: WorkspaceOutcomes, operation, arguments):
    """No adapter lookup or identity selection in the application command router."""
    family, action = operation.split('.')
    if family in {'companies', 'briefs'}:
        if action == 'list':
            return intake.listing(family, **arguments)
        if action == 'get':
            return intake.get(family, arguments['id'], arguments['revision'])
        return intake.save(family, arguments['payload'])
    if action == 'list':
        return outcomes.listing(**arguments)
    if action == 'view':
        return outcomes.view(arguments['cohort_id'])
    if action in {'snapshot', 'download'}:
        result = outcomes.snapshot(arguments['cohort_id'], arguments['report_id'])
        if action == 'download' and arguments['snapshot_id'] != result['snapshot_id']:
            raise Conflict('Download the exact displayed report snapshot')
        return result
    if action == 'receipt':
        return outcomes.receipt(arguments['operation'], arguments['request_id'])
    if action == 'preview':
        return outcomes.preview(arguments['operation'], arguments['payload'])
    if action == 'command':
        return outcomes.command(arguments['operation'], arguments['payload'])
    raise NotFound('Tester command unavailable')
