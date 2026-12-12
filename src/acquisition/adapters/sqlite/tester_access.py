"""Current Gateplane checks around native SQLite reads and commit boundaries."""
from contextlib import contextmanager
import sqlite3

from acquisition.application import AccessDenied, AccessUnavailable, TesterCommandRejected, invoke_native
from acquisition.application.workspace import WorkspaceIntake, WorkspaceOutcomes
from acquisition.contracts import Conflict, NotFound, canonical


SCHEMA = """
CREATE TABLE IF NOT EXISTS tester_workspace_bindings (
 organization TEXT PRIMARY KEY, application_id TEXT NOT NULL, tenant_id TEXT NOT NULL,
 installation_id TEXT NOT NULL, workspace_id TEXT NOT NULL, payload TEXT NOT NULL,
 UNIQUE(application_id,tenant_id,installation_id,workspace_id));
CREATE TRIGGER IF NOT EXISTS tester_binding_no_update BEFORE UPDATE ON tester_workspace_bindings
 BEGIN SELECT RAISE(ABORT,'Tester workspace binding is immutable'); END;
CREATE TRIGGER IF NOT EXISTS tester_binding_no_delete BEFORE DELETE ON tester_workspace_bindings
 BEGIN SELECT RAISE(ABORT,'Tester workspace binding is immutable'); END;
CREATE TRIGGER IF NOT EXISTS tester_binding_no_replace BEFORE INSERT ON tester_workspace_bindings
 WHEN EXISTS(SELECT 1 FROM tester_workspace_bindings WHERE organization=NEW.organization
 OR (application_id=NEW.application_id AND tenant_id=NEW.tenant_id
 AND installation_id=NEW.installation_id AND workspace_id=NEW.workspace_id))
 BEGIN SELECT RAISE(ABORT,'Tester workspace binding is immutable'); END;
PRAGMA user_version=29;
"""


def validate_schema(connection):
    connection.execute('SELECT organization,application_id,tenant_id,installation_id,workspace_id,payload FROM tester_workspace_bindings LIMIT 0')
    for trigger in ('tester_binding_no_update', 'tester_binding_no_delete', 'tester_binding_no_replace'):
        if not connection.execute("SELECT 1 FROM sqlite_schema WHERE type='trigger' AND name=?", (trigger,)).fetchone():
            raise Conflict('Tester workspace binding guard is unavailable')


def verify_binding(connection, binding):
    row = connection.execute('SELECT application_id,tenant_id,installation_id,workspace_id,payload FROM tester_workspace_bindings WHERE organization=?', (binding.organization,)).fetchone()
    store = connection.execute('SELECT id FROM application_store_identity WHERE singleton=1').fetchone()
    expected = tuple(binding.scope()[k] for k in ('application_id', 'tenant_id', 'installation_id', 'workspace_id')) + (canonical(binding.subject()),)
    if row is None or tuple(row) != expected or store is None or store[0] != binding.store_id:
        raise Conflict('The immutable tester workspace mapping does not match this store')


def provision(database, binding):
    """Trusted operator setup only. Never called by startup, login or replay."""
    with database.transaction() as connection:
        store = connection.execute('SELECT id FROM application_store_identity WHERE singleton=1').fetchone()
        if store is None or store[0] != binding.store_id:
            raise Conflict('Provision the original application store identity')
        existing = connection.execute('SELECT payload FROM tester_workspace_bindings WHERE organization=?', (binding.organization,)).fetchone()
        if existing is not None:
            verify_binding(connection, binding)
            return
        if connection.execute('SELECT 1 FROM tester_workspace_bindings WHERE application_id=? AND tenant_id=? AND installation_id=? AND workspace_id=?',
                tuple(binding.scope()[k] for k in ('application_id', 'tenant_id', 'installation_id', 'workspace_id'))).fetchone():
            raise Conflict('Gateplane workspace already binds another product organization')
        connection.execute('INSERT INTO tester_workspace_bindings VALUES(?,?,?,?,?,?)',
            (binding.organization, binding.application_id, binding.tenant_id, binding.installation_id,
             binding.workspace_id, canonical(binding.subject())))


def guard_sqlite_commit(connection, require_current):
    # SQLite calls this at its actual COMMIT, after any process scheduling gap.
    def authorize(action, argument, _second, _database, _trigger):
        if action == sqlite3.SQLITE_TRANSACTION and argument == 'COMMIT':
            try:
                require_current()
            except AccessUnavailable:
                return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK
    connection.set_authorizer(authorize)


class TesterDatabase:
    """Request-local wrapper. Never patches Database or coordinates other workers."""
    def __init__(self, database, binding, check, guard_commit=guard_sqlite_commit):
        self.database, self.binding, self.check = database, binding, check
        self.guard_commit = guard_commit
        self.native_deadline = None

    @property
    def inspection_only(self):
        return self.database.inspection_only

    def verify(self, connection):
        verify_binding(connection, self.binding)

    @contextmanager
    def connect(self):
        with self.database.connect() as connection:
            self.verify(connection)
            yield connection

    @contextmanager
    def transaction(self):
        with self.database.transaction() as connection:
            self.verify(connection)
            yield connection
            self.verify(connection)
            # Native domain validation, audit and receipt have run within this
            # transaction. Freeze the native bound before the remote call so
            # its latency cannot extend business approval through COMMIT.
            if self.native_deadline is not None:
                self.check.restrict(self.native_deadline(connection))
            require_current = self.check()
            self.guard_commit(connection, require_current)


class TesterNativeApplications:
    def __init__(self, database, binding, intake_factory, outcomes_factory, *, guard_commit=guard_sqlite_commit):
        self.database, self.binding = database, binding
        self.intake_factory, self.outcomes_factory = intake_factory, outcomes_factory
        self.guard_commit = guard_commit

    def invoke(self, principal, check, operation, arguments):
        if any(principal.get(k) != v for k, v in self.binding.scope().items()):
            raise AccessDenied('Use the provisioned workspace scope')
        if operation.startswith('outcomes.') and self.outcomes_factory is None:
            raise AccessDenied('Recorded outcomes are not installed in this composition')
        database = TesterDatabase(self.database, self.binding, check, self.guard_commit)
        actor = principal['actor']['principal_id']
        intake = WorkspaceIntake(self.intake_factory(database), organization=self.binding.organization, actor=actor)
        if operation in {'emails.export', 'emails.download'}:
            database.native_deadline = lambda connection: self.email_deadline(intake, operation, arguments, connection)
        outcomes = (WorkspaceOutcomes(self.outcomes_factory(database), organization=self.binding.organization, actor=actor)
                    if operation.startswith('outcomes.') else None)
        try:
            return invoke_native(intake, outcomes, operation, arguments)
        except (ValueError, NotFound) as error:
            # Use the existing native non-commit checks only after a domain
            # refusal. Unknown commits, authority failures and foreign scope
            # never enter this mapping. A committed original stays reserved.
            flag, definite = None, False
            payload = arguments.get('payload')
            key = payload.get('request_id') if type(payload) is dict else None
            if type(key) is str and key:
                if operation == 'contexts.confirm':
                    flag, definite = 'context_not_saved', intake.preparation_not_committed(key)
                elif operation in {'emails.prepare', 'emails.decision', 'emails.revoke', 'emails.export'}:
                    flag, definite = 'email_not_saved', intake.email_not_committed(operation.split('.')[1], key)
                elif operation in {'companies.save', 'briefs.save'}:
                    with database.connect() as connection:
                        definite = connection.execute('SELECT 1 FROM intake_requests WHERE organization=? AND request_id=?',
                            (intake.organization, key)).fetchone() is None
                    flag = 'intake_not_saved'
            if definite:
                check()()
                raise TesterCommandRejected(error, flag, self.binding.store_id) from None
            raise

    @staticmethod
    def email_deadline(intake, operation, arguments, connection):
        # Reuse native approval validation within its original transaction.
        # Gateplane does not attest this deadline or replace business approval.
        store = intake.intake.email_reviews.store
        if operation == 'emails.export':
            inputs = arguments['payload']
            request = inputs['preparation_request_id']
            subject = inputs['subject_id']
        else:
            receipt = store.read_command(connection, intake.organization, intake.actor, 'export', arguments['request_id'])
            if receipt is None:
                raise NotFound('Email export receipt unavailable')
            inputs = receipt['inputs']
            request = inputs['request_id']
            subject = arguments['subject_id']
        _, _, approval = store.authorize(connection, intake.organization, request,
                                         subject, inputs['approval_id'])
        return approval['expires_at']
