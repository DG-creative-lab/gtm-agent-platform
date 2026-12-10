"""Authored, offline proof authority and HTTP/ASGI bridge. NEVER a login adapter.

Only test cookies and synthetic users are accepted. File-backed fixture state
lets tests revoke/replace proof and restart the product in a fresh process.
"""
import asyncio
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
import time

from acquisition.application import TesterBrowserProof, AccessWindow, InvalidCredential, AccessDenied, AccessUnavailable
from acquisition.adapters.gateplane import TesterBinding
from acquisition.adapters.sqlite.reviews import SqliteReviews
from acquisition.bootstrap import build_database, provision_tester_access, build_tester_workspace
from test_tester_access import Peer, stamp


class FixtureSessions:
    def __init__(self, path):
        self.path = Path(path)

    def records(self):
        return json.loads(self.path.read_text())

    def resolve(self, cookie, csrf):
        parsed = SimpleCookie()
        parsed.load(cookie)
        key = parsed.get('offline_session')
        record = self.records().get(key.value if key else '')
        if not record or record.get('revoked') or record['expires_at'] <= time.time():
            raise InvalidCredential()
        if record.get('unavailable'):
            raise AccessUnavailable()
        if csrf is not None and csrf != record['csrf']:
            raise AccessDenied()
        return TesterBrowserProof(record['credential'], record['csrf'], record['expires_at'], key.value)

    def check(self, proof):
        current = self.resolve('offline_session=' + proof.binding, proof.csrf_token)
        if current != proof:
            raise InvalidCredential()
        return AccessWindow(proof.expires_at, time.monotonic() + proof.expires_at - time.time(), time.time, time.monotonic)


async def request(app, path='/api/tester/session', body=None, cookie='offline_session=a', csrf=None, extra=(), method='POST'):
    headers = [(b'host', app.origin.split('://')[1].encode()), (b'origin', app.origin.encode()),
        (b'content-type', b'application/json'), (b'cookie', cookie.encode()), *extra]
    if csrf is not None:
        headers.append((b'x-tester-csrf', csrf.encode()))
    output = []
    async def receive():
        return {'type': 'http.request', 'body': json.dumps(body or {}).encode()}
    async def send(message):
        output.append(message)
    await app({'type':'http', 'method':method, 'path':path, 'query_string':b'', 'headers':headers}, receive, send)
    data = output[1]['body']
    return output[0]['status'], json.loads(data) if data else None


def fixture(root, origin, *, seed=False, frontend_dist=None):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    if frontend_dist is None:
        frontend_dist = root / 'static-fixture'
        frontend_dist.mkdir(exist_ok=True)
        (frontend_dist / 'tester.html').write_text('<!doctype html><title>Authored tester asset</title>')
        (frontend_dist / 'mark.svg').write_text('<svg xmlns="http://www.w3.org/2000/svg"/>')
    database = build_database(root / 'application.sqlite')
    with database.connect() as connection:
        store_id = connection.execute('SELECT id FROM application_store_identity').fetchone()[0]
    peer = Peer()
    bindings = {}
    for index, label in enumerate(('a', 'b'), 1):
        uid = lambda n: f'00000000-0000-0000-000{index}-{n:012d}'
        binding = TesterBinding('acquisition', uid(1), uid(2), uid(3), 'organization-' + label,
            store_id, 'https://issuer.example.test', 'gtm-tester', 'gtm-native-db')
        bindings[label] = binding
        provision_tester_access(root / 'application.sqlite', binding)
        peer.bindings['Bearer service-' + label] = binding
        peer.tokens['human-' + label] = {'schema_version': 1, **binding.scope(),
            'actor': {'kind':'human', 'principal_id':uid(4), 'delegator_id':None, 'grant_id':None},
            'external_identity': {'issuer':binding.issuer, 'subject':'subject-' + label},
            'session_id':'session-' + label, 'credential_expires_at':stamp(time.time() + 3600)}
        SqliteReviews(database, time.time, None).register_actor(binding.organization, uid(4), ('operator','reviewer'))
    records = root / 'offline-proof.json'
    if not records.exists():
        records.write_text(json.dumps({label: {'credential':'human-' + label, 'csrf':'csrf-' + label,
            'expires_at':time.time() + 3600} for label in ('a', 'b')}))
    sessions = FixtureSessions(records)
    def compose(label='a'):
        return build_tester_workspace(root / 'application.sqlite', bindings[label], sessions=sessions,
            frontend_dist=frontend_dist, endpoint=peer.endpoint, control_credential=lambda:'service-' + label,
            origin=origin, environment='test')
    active = (root / 'active-binding').read_text().strip() if (root / 'active-binding').exists() else 'a'
    app = compose(active)
    if seed:
        api = app.application
        def command(operation, payload):
            return api.execute('human-a', operation, payload, api.context('human-a', operation)['scope_id'])
        company = command('companies.save', {'payload': {'request_id':'seed-company','id':None,'expected_revision':0,
            'draft': {'company_name':'Aster','product_name':'Retail advice','claims':[{
                'statement':'Aster offers a retail advice package.','qualification':'Subject to published terms.',
                'source_urls':['https://aster.invalid/product']}], 'official_cta':'Read Aster terms.',
                'cta_url':'https://aster.invalid/terms'}}})['snapshot']
        brief = command('briefs.save', {'payload':{'request_id':'seed-brief','id':None,'expected_revision':0,
            'draft':{'company_id':company['id'],'company_revision':1,'objective':'Compare retail responses.',
                'audience':'UK retail businesses','country':'UK','currency':'GBP','channels':['email'],
                'budget_minor':100,'max_candidates':1,'contact_source':'synthetic'}}})['snapshot']
        preview = command('contexts.preview', {'brief_id':brief['id'],'brief_revision':1})
        command('contexts.confirm', {'payload': {'request_id':'seed-context','brief_id':brief['id'],
            'brief_revision':1,'preview_id':preview['id'],'expected_context_revision':preview['context_revision'],
            'selected_claim_ids':[preview['claims'][0]['id']],'include_description':False,'include_cta':True,
            'review_days':7,'review_note':'Exact synthetic retail source.','issues':[],'confirmed':True}})
        (root / 'seed.json').write_text(json.dumps({'company':company['id'], 'brief':brief['id']}))
    return app, peer, database, sessions, compose


if __name__ == '__main__':
    root = Path(sys.argv[1])
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass
        def do_GET(self):
            self.dispatch()
        def do_POST(self):
            self.dispatch()
        def dispatch(self):
            from urllib.parse import urlsplit
            url = urlsplit(self.path)
            raw = self.rfile.read(int(self.headers.get('Content-Length', 0)))
            async def receive():
                return {'type':'http.request', 'body':raw}
            async def send(message):
                if message['type'] == 'http.response.start':
                    self.send_response(message['status'])
                    for key, value in message['headers']:
                        self.send_header(key.decode(), value.decode())
                    self.end_headers()
                else:
                    self.wfile.write(message['body'])
            asyncio.run(app({'type':'http', 'method':self.command, 'path':url.path,
                'query_string':url.query.encode(), 'headers':[(k.lower().encode(),v.encode()) for k,v in self.headers.items()]}, receive, send))
    server = ThreadingHTTPServer(('127.0.0.1', int(sys.argv[2])), Handler)
    origin = 'http://127.0.0.1:' + str(server.server_port)
    app, peer, *_ = fixture(root, origin, seed=not (root / 'seed.json').exists(), frontend_dist='frontend/dist')
    print(origin, flush=True)
    try:
        server.serve_forever()
    finally:
        peer.close()
