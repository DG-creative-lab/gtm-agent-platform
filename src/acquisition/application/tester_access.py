"""Product-owned tester commands. Gateplane access never grants business approval.

Intake and recorded outcomes retain their existing surface. Preparation and
synthetic email review/export require separate explicit composition. Model
dispatch, delivery and conversation workers are not installed.
"""
from typing import Protocol
from collections.abc import Callable
from dataclasses import dataclass
import json
import hashlib
import math
import time

from acquisition.contracts import Conflict, NotFound, canonical
from acquisition.application.workspace.intake import WorkspaceIntake
from acquisition.application.workspace.outcomes import WorkspaceOutcomes


class AccessDenied(Exception):
    pass


class AccessUnavailable(Exception):
    pass


class InvalidCredential(AccessDenied):
    pass


class TesterCommandRejected(Exception):
    """A native validation refusal with a currently verified absent receipt."""
    def __init__(self, cause, flag, store_id):
        super().__init__('The native request was not saved')
        self.cause, self.flag, self.store_id = cause, flag, store_id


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


class AccessCheck:
    """One request's fresh authority, narrowed by immutable native deadlines."""
    def __init__(self, authorize, clock, monotonic):
        self.authorize, self.clock, self.monotonic = authorize, clock, monotonic
        self.native_window = None

    def restrict(self, expires_at):
        if type(expires_at) not in (int, float) or not math.isfinite(expires_at):
            raise AccessUnavailable('The native authority deadline is unavailable')
        # Freeze before the remote decision. A later reply or clock rollback
        # cannot recreate time that the original approval did not grant.
        now, tick = self.clock(), self.monotonic()
        expires, deadline = expires_at, tick + expires_at - now
        if self.native_window is not None:
            expires = min(expires, self.native_window.expires_at)
            deadline = min(deadline, self.native_window.deadline)
        window = AccessWindow(expires, deadline, self.clock, self.monotonic)
        window()
        self.native_window = window

    def __call__(self):
        if self.native_window is not None:
            self.native_window()
        current = self.authorize()
        if self.native_window is not None:
            self.native_window()
            current = AccessWindow(min(current.expires_at, self.native_window.expires_at),
                min(current.deadline, self.native_window.deadline), current.clock, current.monotonic)
        current()
        return current


class TesterAuthority(Protocol):
    def context(self, credential: str, capability: str) -> dict: ...
    def scope_id(self, principal: dict) -> str: ...
    def authorize(self, credential: str, principal: dict, operation: str,
                  arguments: dict, effect: str) -> AccessWindow: ...


class TesterApplications(Protocol):
    def invoke(self, principal: dict, check: AccessCheck, operation: str, arguments: dict) -> dict: ...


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


# Distinct grants never follow from intake access or a native actor role alone.
PREPARATION_OPERATIONS = {
    'contexts.preview': ('acquisition:preparation.read.v1', 'read', {'brief_id', 'brief_revision'}),
    'contexts.history': ('acquisition:preparation.read.v1', 'read', {'brief_id'}),
    'contexts.request': ('acquisition:preparation.read.v1', 'read', {'request_id'}),
    'contexts.confirm': ('acquisition:preparation.write.v1', 'write', {'payload'}),
    'emails.eligibility': ('acquisition:preparation.read.v1', 'read', {'context_request_id'}),
    'emails.prepare': ('acquisition:preparation.write.v1', 'write', {'payload'}),
    'emails.view': ('acquisition:preparation.read.v1', 'read', {'request_id'}),
    'emails.decision': ('acquisition:email_review.write.v1', 'write', {'payload'}),
    'emails.revoke': ('acquisition:email_review.write.v1', 'write', {'payload'}),
    'emails.export': ('acquisition:email_export.write.v1', 'write', {'payload'}),
    'emails.receipt': ('acquisition:preparation.read.v1', 'read', {'operation', 'request_id'}),
    'emails.download': ('acquisition:email_export.read.v1', 'read', {'request_id', 'subject_id'}),
}
ALL_OPERATIONS = OPERATIONS | PREPARATION_OPERATIONS


def operation_spec(operation, arguments):
    if type(operation) is not str or operation not in ALL_OPERATIONS:
        raise AccessDenied('This tester capability is not installed')
    capability, effect, fields = ALL_OPERATIONS[operation]
    if type(arguments) is not dict or set(arguments) != fields:
        raise ValueError('Use the exact tester command fields')
    if operation.startswith('outcomes.') and operation.rsplit('.', 1)[1] in {'preview', 'command', 'receipt'}:
        if arguments['operation'] not in {'register', 'import', 'finalize'}:
            raise ValueError('Use an installed recorded outcome operation')
    return capability, effect


class TesterAccess:
    def __init__(self, authority: TesterAuthority, applications: TesterApplications, *, operations=None,
                 clock=time.time, monotonic=time.monotonic):
        self.authority, self.applications = authority, applications
        self.clock, self.monotonic = clock, monotonic
        self.operations = frozenset(OPERATIONS if operations is None else operations)
        if not self.operations or not self.operations <= ALL_OPERATIONS.keys():
            raise ValueError('Select installed tester operations')

    def context(self, credential, operation, *, describe=False):
        # This identifies a potential request scope, not execution permission.
        if type(operation) is not str or operation not in self.operations:
            raise AccessDenied('This tester capability is not installed')
        principal = self.authority.context(credential, ALL_OPERATIONS[operation][0])
        return {'scope_id': self.authority.scope_id(principal), **({'actor': principal['actor']['principal_id']} if describe else {})}

    def execute(self, credential, operation, arguments, expected_scope, *, request_guard=None):
        if type(operation) is not str or operation not in self.operations:
            raise AccessDenied('This tester capability is not installed')
        # Freeze caller-owned inputs before either remote admission or SQL.
        arguments = json.loads(canonical(arguments))
        capability, effect = operation_spec(operation, arguments)
        principal = self.authority.context(credential, capability)
        if type(expected_scope) is not str or expected_scope != self.authority.scope_id(principal):
            raise Conflict('Recover this request in its original workspace and actor scope')

        def authorize():
            before = request_guard() if request_guard is not None else None
            if before is not None:
                before()
            window = self.authority.authorize(credential, principal, operation, arguments, effect)
            if request_guard is not None:
                after = request_guard()
                before()
                after()
                window = AccessWindow(min(window.expires_at, before.expires_at, after.expires_at),
                    min(window.deadline, before.deadline, after.deadline), self.clock, self.monotonic)
            return window

        check = AccessCheck(authorize, self.clock, self.monotonic)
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
        return {**intake.save(family, arguments['payload']), 'store_id': intake.store_identity()}
    if family == 'contexts':
        if action == 'preview':
            return intake.preparation_preview(arguments['brief_id'], arguments['brief_revision'])
        if action == 'history':
            return intake.preparation_history(arguments['brief_id'])
        if action == 'request':
            return intake.preparation_request(arguments['request_id'])
        return intake.confirm_preparation(arguments['payload'])
    if family == 'emails':
        if action == 'eligibility':
            return intake.email_eligibility(arguments['context_request_id'])
        if action == 'view':
            return intake.email_view(arguments['request_id'])
        if action == 'receipt':
            return intake.email_receipt(arguments['operation'], arguments['request_id'])
        if action == 'download':
            content = intake.email_download(arguments['request_id'], arguments['subject_id'])
            return {'store_id': intake.store_identity(), 'subject_id': arguments['subject_id'],
                    'content_type': 'application/json', 'content': content.decode('utf-8'),
                    'content_sha256': hashlib.sha256(content).hexdigest()}
        return intake.email_command(action, arguments['payload'])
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
