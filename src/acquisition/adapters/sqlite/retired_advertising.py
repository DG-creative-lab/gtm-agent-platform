"""Frozen schema compatibility for retired advertising journals. No execution API."""

import json

from acquisition.conversations import advertising_request
from acquisition.contracts import Conflict, NotFound

from .execution import run_origin

YOUTUBE = """
CREATE TABLE IF NOT EXISTS youtube_revisions(
 organization TEXT NOT NULL, profile TEXT NOT NULL, campaign TEXT NOT NULL,
 revision INTEGER NOT NULL CHECK(revision>0), payload TEXT NOT NULL,
 PRIMARY KEY(organization,profile,campaign,revision));
CREATE TABLE IF NOT EXISTS youtube_requests(
 organization TEXT NOT NULL, actor TEXT NOT NULL, operation TEXT NOT NULL, request TEXT NOT NULL,
 inputs TEXT NOT NULL, receipt TEXT NOT NULL, PRIMARY KEY(organization,actor,operation,request));
CREATE TABLE IF NOT EXISTS youtube_preparations(
 organization TEXT NOT NULL, profile TEXT NOT NULL, id TEXT NOT NULL, conversation TEXT NOT NULL,
 revision INTEGER NOT NULL, run TEXT NOT NULL REFERENCES runs(id), payload TEXT NOT NULL,
 PRIMARY KEY(organization,profile,id), UNIQUE(organization,conversation,revision),
 FOREIGN KEY(organization,conversation) REFERENCES conversations(organization,id));
CREATE TABLE IF NOT EXISTS youtube_interactions(
 organization TEXT NOT NULL, profile TEXT NOT NULL, conversation TEXT NOT NULL, revision INTEGER NOT NULL,
 operation TEXT NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(organization,conversation,revision),
 FOREIGN KEY(organization,conversation) REFERENCES conversations(organization,id));
CREATE TABLE IF NOT EXISTS youtube_results(
 organization TEXT NOT NULL, profile TEXT NOT NULL, operation TEXT NOT NULL, payload TEXT NOT NULL,
 PRIMARY KEY(organization,profile,operation));
CREATE TABLE IF NOT EXISTS youtube_approvals(
 organization TEXT NOT NULL, profile TEXT NOT NULL, id TEXT NOT NULL, campaign TEXT NOT NULL,
 payload TEXT NOT NULL, PRIMARY KEY(organization,profile,id));
CREATE TABLE IF NOT EXISTS youtube_revocations(
 organization TEXT NOT NULL, profile TEXT NOT NULL, approval TEXT NOT NULL, payload TEXT NOT NULL,
 PRIMARY KEY(organization,profile,approval),
 FOREIGN KEY(organization,profile,approval) REFERENCES youtube_approvals(organization,profile,id));
"""
for _table in ('youtube_revisions', 'youtube_requests', 'youtube_preparations',
               'youtube_interactions', 'youtube_results', 'youtube_approvals', 'youtube_revocations'):
    YOUTUBE += f"""
CREATE TRIGGER IF NOT EXISTS {_table}_no_update BEFORE UPDATE ON {_table}
 BEGIN SELECT RAISE(ABORT,'YouTube history is immutable'); END;
CREATE TRIGGER IF NOT EXISTS {_table}_no_delete BEFORE DELETE ON {_table}
 BEGIN SELECT RAISE(ABORT,'YouTube history is immutable'); END;
"""
    _keys = {
        'youtube_revisions': ('profile', 'campaign', 'revision'),
        'youtube_requests': ('actor', 'operation', 'request'),
        'youtube_preparations': ('profile', 'id'),
        'youtube_interactions': ('conversation', 'revision'),
        'youtube_results': ('profile', 'operation'),
        'youtube_approvals': ('profile', 'id'),
        'youtube_revocations': ('profile', 'approval'),
    }[_table]
    _condition = ' AND '.join(key + '=NEW.' + key for key in ('organization', *_keys))
    YOUTUBE += f"""
CREATE TRIGGER IF NOT EXISTS {_table}_no_replace BEFORE INSERT ON {_table}
 WHEN EXISTS(SELECT 1 FROM {_table} WHERE {_condition})
 BEGIN SELECT RAISE(ABORT,'YouTube history is immutable'); END;
"""
YOUTUBE += 'PRAGMA user_version=26;'


def validate_youtube_schema(db):
    columns = {
        'youtube_revisions': 'organization,profile,campaign,revision,payload',
        'youtube_requests': 'organization,actor,operation,request,inputs,receipt',
        'youtube_preparations': 'organization,profile,id,conversation,revision,run,payload',
        'youtube_interactions': 'organization,profile,conversation,revision,operation,payload',
        'youtube_results': 'organization,profile,operation,payload',
        'youtube_approvals': 'organization,profile,id,campaign,payload',
        'youtube_revocations': 'organization,profile,approval,payload',
    }
    for table, names in columns.items():
        db.execute('SELECT ' + names + ' FROM ' + table + ' LIMIT 0')


def legacy_youtube_preview(db):
    """The reviewed, unpublished YouTube preview used schema 25 before #137."""
    if (db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='youtube_revisions'").fetchone()
            and not db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='intake_planning_sources'").fetchone()):
        validate_youtube_schema(db)
        return True
    return False



def advertising_history_in(db, organization, conversation):
    """Inspect current scoped history using the caller's transaction/connection."""
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
    if any(db.execute(
            'SELECT 1 FROM ' + table + ' WHERE organization=? AND conversation=? LIMIT 1',
            (organization, conversation)).fetchone() is not None
            for table in ('youtube_interactions', 'youtube_preparations') if table in tables):
        return True
    if 'conversation_messages' in tables and any(advertising_request(row[0]) for row in db.execute(
            'SELECT content FROM conversation_messages WHERE organization=? AND conversation_id=?',
            (organization, conversation))):
        return True
    # Routing follow-ups have their own immutable journal, not user-message rows.
    return 'conversation_actions' in tables and any(
        advertising_request(json.loads(row[0])['inputs']['content']) for row in db.execute(
            'SELECT payload FROM conversation_actions WHERE organization=? AND conversation_id=?',
            (organization, conversation)))


def has_advertising_history(database, organization, conversation):
    """Only disclose whether this exact scoped conversation must remain read-only."""
    with database.connect() as db:
        return advertising_history_in(db, organization, conversation)


def retired_run(db, organization, run_id):
    """Resolve immutable scoped provenance; the execution index is rebuildable."""
    if db.execute('SELECT 1 FROM runs WHERE organization=? AND id=?',
                  (organization, run_id)).fetchone() is None:
        raise NotFound('Run not found in this organization')
    indexed = db.execute('SELECT owner_organization,conversation_id,revision FROM execution_runs '
                         'WHERE organization=? AND run_id=?', (organization, run_id)).fetchone()
    from .admission_guard import binding
    intent = binding(db, organization, run_id)
    if intent is None:
        origin = run_origin(db, organization, run_id)
    else:
        owner = intent.ownership
        origin = (owner.organization, owner.scope_id, owner.revision) if owner.kind == 'conversation' else None
    if indexed is not None and tuple(indexed) != origin:
        raise Conflict('Execution scope differs from the original run admission')
    return origin is not None and advertising_history_in(db, origin[0], origin[1])
