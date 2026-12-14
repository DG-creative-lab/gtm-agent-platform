"""Authored Hrana protocol peer backed by real SQLite, not a managed provider.

Shared by storage/consumer regressions and the opt-in real-issuer intake proof.
"""
import json
import math
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import sqlite3
import threading
import time
from uuid import uuid4
from acquisition.adapters.turso import TursoDatabase
from acquisition.adapters.turso.transport import Http, decode, encode


class Wire:
    def __init__(self, path):
        self.path, self.sessions = path, {}
        self.round_float_bindings = False
        self.before_execute = None
        owner = self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):pass
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                baton = body.get('baton')
                if baton is None:
                    baton = uuid4().hex
                    db = sqlite3.connect(owner.path, isolation_level=None, check_same_thread=False, timeout=0)
                    db.row_factory = sqlite3.Row
                    owner.sessions[baton] = db
                db = owner.sessions[baton]
                results = []
                def execute(stmt):
                    if owner.before_execute:
                        owner.before_execute(db, stmt['sql'])
                    def binding(value):
                        decoded=decode(value)
                        # Reproduce the measured one-ULP loss in remote JSON
                        # float bindings, independently of the adapter encoder.
                        if owner.round_float_bindings and value['type']=='float':
                            return math.nextafter(decoded,-math.inf)
                        return decoded
                    args = ({(v['name'][1:] if v['name'].startswith((':','@','$','?')) else v['name']):binding(v['value']) for v in stmt['named_args']}
                            if 'named_args' in stmt else [binding(v) for v in stmt.get('args', [])])
                    try:
                        cursor = db.execute(stmt['sql'], args)
                        return {'type':'ok','response':{'result':{
                            'cols':[{'name':c[0]} for c in cursor.description or []],
                            'rows':[[encode(v) for v in row] for row in cursor.fetchall()],
                            'affected_row_count':cursor.rowcount,'last_insert_rowid':str(cursor.lastrowid) if cursor.lastrowid is not None else None}}}
                    except sqlite3.Error as error:
                        return {'type':'error','error':{'code':error.sqlite_errorname}}
                for request in body['requests']:
                    if request['type'] == 'close':
                        db.close();del owner.sessions[baton];baton = None
                        results.append({'type':'ok','response':{'type':'close'}});continue
                    steps, errors = [], []
                    def condition(c):
                        if c['type']=='is_autocommit':return not db.in_transaction
                        if c['type']=='not':return not condition(c['cond'])
                        if c['type']=='and':return all(condition(v) for v in c['conds'])
                        if c['type']=='ok':return steps[c['step']] is not None
                        raise AssertionError('Unexpected condition')
                    for step in request['batch']['steps']:
                        if step.get('condition') and not condition(step['condition']):
                            steps.append(None);errors.append(None);continue
                        result = execute(step['stmt'])
                        steps.append(result['response']['result'] if result['type']=='ok' else None)
                        errors.append(result['error'] if result['type']=='error' else None)
                    results.append({'type':'ok','response':{'type':'batch',
                        'result':{'step_results':steps,'step_errors':errors}}})
                payload = json.dumps({'baton':baton,'results':results}).encode()
                self.send_response(200);self.send_header('Content-Length',str(len(payload)));self.end_headers()
                self.wfile.write(payload)
        self.server = ThreadingHTTPServer(('127.0.0.1',0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()

    def database(self, initialize=False, *, clock=time.time):
        http = Http('https://example.turso.io', 'test-only')
        http.url = 'http://127.0.0.1:%s/v2/pipeline' % self.server.server_port
        db = TursoDatabase.__new__(TursoDatabase)
        db.send, db.lock_seconds = http, 5
        if initialize:db._initialize(False, clock, False)
        return db

    def close(self):
        self.server.shutdown();self.thread.join();self.server.server_close()
        for db in self.sessions.values():db.close()
