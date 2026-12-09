"""Consumer wire faults plus native SQLite/ASGI isolation, commit and recovery.

The peer below is an independently authored protocol fixture, not Gateplane or
an issuer. Separate opt-in composed conformance executes the actual service.
"""
import asyncio
import copy
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timezone
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from acquisition.adapters.gateplane import TesterBinding, GateplaneHTTP, GateplaneAuthority
from acquisition.adapters.sqlite.reviews import SqliteReviews
from acquisition.application import AccessDenied, AccessUnavailable
from acquisition.bootstrap import build_database, build_tester_access, provision_tester_access
from test_external_outcomes import NOW, manifest, report, event


def encoded(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def stamp(value):
    return datetime.fromtimestamp(value, timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


class Peer:
    def __init__(self):
        self.bindings, self.tokens, self.calls = {}, {}, []
        self.capabilities = {}
        self.decisions, self.unavailable, self.denied = 0, False, False
        self.override, self.before_reply, self.bindings_by_key = None, None, {}
        peer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):pass
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                status, value = peer.respond(self.path, self.headers.get('Authorization'), body)
                raw = value if type(value) is bytes else encoded(value)
                self.send_response(status)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(raw)))
                self.end_headers();self.wfile.write(raw)
        self.server = HTTPServer(('127.0.0.1', 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever)
        self.thread.start()
        self.endpoint = 'http://127.0.0.1:' + str(self.server.server_port)

    def close(self):
        self.server.shutdown();self.server.server_close();self.thread.join()

    def respond(self, path, auth, body):
        self.calls.append((path, auth, copy.deepcopy(body)))
        if self.unavailable:return 503, {}
        if self.denied:return 403, {}
        binding = self.bindings.get(auth)
        token = body.get('actor_evidence', {}).get('subject_token')
        principal = self.tokens.get(token)
        if binding is None or principal is None:return 401, {}
        if token in self.capabilities and body.get('capability') not in self.capabilities[token]:return 403, {}
        if principal['workspace_id'] != binding.workspace_id:return 403, {}
        if path == '/api/v2/access/workspace-context':
            assert set(body) == {'schema_version', 'actor_evidence', 'workspace_id', 'capability'}
            if body['workspace_id'] != binding.workspace_id:return 403, {}
            result = copy.deepcopy(principal)
        else:
            assert path == '/api/v2/access/decisions'
            assert set(body) == {'schema_version', 'application_id', 'installation_id', 'tenant_id', 'workspace_id',
                'request_id', 'correlation_id', 'idempotency_key', 'actor_evidence', 'capability', 'target', 'facts',
                'input_hash', 'subject_hash', 'effect', 'run_id'}
            assert body['target'] == {'namespace': 'acquisition', 'type': 'workspace', 'id': binding.workspace_id}
            key = (body['installation_id'], body['idempotency_key'])
            stable = {k: body[k] for k in ('input_hash', 'subject_hash', 'target', 'effect', 'capability')}
            if key in self.bindings_by_key and self.bindings_by_key[key] != stable:return 409, {}
            self.bindings_by_key[key] = stable
            self.decisions += 1
            now = time.time()
            result = {k: body[k] for k in ('schema_version', 'application_id', 'installation_id', 'tenant_id', 'workspace_id',
                'request_id', 'correlation_id', 'target', 'input_hash', 'subject_hash')}
            result.update(decision_id='decision-' + str(self.decisions), actor=principal['actor'], outcome='allow', reason='allowed',
                authority_versions={'principal':'p1','tenant_membership':'t1','installation':'i1','workspace_membership':'w1',
                    'policy':'human-workspace-'+body['effect']+'.v1','configuration':'config1','grant':None,'parent_grants':{}},
                checked_at=stamp(now), valid_until=stamp(now + 5), valid_for_ms=4000,
                obligations=['product.verify_current_resource.v1'] +
                    (['product.enforce_business_approval.v1'] if body['effect'] == 'write' else []))
        if self.before_reply:self.before_reply(path, self.decisions)
        if self.override:result = self.override(path, result)
        return 200, result


async def asgi_request(app, token, operation, arguments, *, raw=None, headers=None, path='/api/tester/commands', query=b'', expected_scope=None):
    base = [(b'host', b'tester.example.test'),(b'origin',b'https://tester.example.test'),
        (b'content-type', b'application/json'), (b'authorization', ('Bearer ' + token).encode())]
    async def submit(target, body):
        output=[]
        async def receive():return {'type':'http.request','body':body}
        async def send(value):output.append(value)
        await app({'type':'http','method':'POST','path':target,'query_string':query,'headers':base if headers is None else headers},receive,send)
        return output[0]['status'],json.loads(output[1]['body'])
    if expected_scope is None and raw is None and headers is None and not query and path=='/api/tester/commands':
        status,context=await submit('/api/tester/context',encoded({'operation':operation}))
        if status!=200:return status,context
        expected_scope=context['scope_id']
    return await submit(path,raw if raw is not None else encoded({'operation':operation,'arguments':arguments,'expected_scope':expected_scope}))


class TesterAccessTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.peer = Peer();self.addCleanup(self.peer.close)
        self.path = Path(self.temp.name) / 'application.sqlite'
        self.db = build_database(self.path)
        with self.db.connect() as conn:self.store_id = conn.execute('SELECT id FROM application_store_identity').fetchone()[0]
        self.apps, self.scopes = {}, {}
        for index, label in enumerate(('a','b'), 1):
            def uid(suffix):return f'00000000-0000-0000-000{index}-{suffix:012d}'
            b = TesterBinding('acquisition',uid(1),uid(2),uid(3),'organization-'+label,self.store_id,
                'https://issuer.example.test','gtm-tester','gtm-native-db')
            self.scopes[label] = b
            provision_tester_access(self.path, b)
            self.peer.bindings['Bearer service-' + label] = b
            self.peer.tokens['human-' + label] = {'schema_version':1, **b.scope(),
                'actor':{'kind':'human','principal_id':uid(4),'delegator_id':None,'grant_id':None},
                'external_identity':{'issuer':b.issuer,'subject':'subject-'+label},'session_id':'session-'+label,
                'credential_expires_at':stamp(time.time()+3600)}
            SqliteReviews(self.db, time.time, None).register_actor(b.organization, uid(4), ('operator',))
            self.apps[label] = self.compose(label)

    def compose(self, label):
        return build_tester_access(self.path,self.scopes[label],endpoint=self.peer.endpoint,
            control_credential=lambda:'service-'+label,origin='https://tester.example.test',environment='test')

    def call(self, op, args, label='a', token=None, **kwargs):
        return asyncio.run(asgi_request(self.apps[label], token or 'human-'+label, op, args, **kwargs))

    def save(self, key='company', name='Fielddesk', label='a'):
        return self.call('companies.save', {'payload':{'request_id':key,'id':None,'expected_revision':0,
            'draft':{'company_name':name}}},label)

    def count(self, table):
        with self.db.connect() as c:return c.execute('SELECT count(*) FROM '+table).fetchone()[0]

    def registration(self):
        status, company = self.save();self.assertEqual(status,200,company)
        status, brief = self.call('briefs.save',{'payload':{'request_id':'brief','id':None,'expected_revision':0,
            'draft':{'company_id':company['snapshot']['id'],'company_revision':1,'channels':['email']}}})
        self.assertEqual(status,200,brief)
        data = {'source':encoded(manifest(self.scopes['a'].organization)).decode(),
                'selection':{'brief_id':brief['snapshot']['id'],'brief_revision':1}}
        status, preview = self.call('outcomes.preview', {'operation':'register','payload':data})
        self.assertEqual(status,200,preview)
        command = {'operation':'register','payload':data | {'request_id':'register','preview_id':preview['preview_id']}}
        status, receipt = self.call('outcomes.command',command);self.assertEqual(status,200,receipt)
        return receipt, command

    def test_two_organizations_cannot_substitute_identity_object_or_client_roles(self):
        status, a = self.save();self.assertEqual(status,200,a)
        status, b = self.save(label='b');self.assertEqual(status,200,b)
        self.assertNotEqual(a['snapshot']['id'],b['snapshot']['id'])
        self.assertEqual(a['snapshot']['actor'],self.peer.tokens['human-a']['actor']['principal_id'])
        for label, other in (('a',b),('b',a)):
            self.assertEqual(self.call('companies.get',{'id':other['snapshot']['id'],'revision':None},label)[0],404)
            self.assertEqual(self.call('companies.list',{'after_id':'','limit':50},label,
                token='human-'+('b' if label=='a' else 'a'))[0],403)
        status, _ = self.call('companies.save',{'payload':{'organization':'organization-b','actor':'local-operator'}})
        self.assertEqual(status,400);self.assertEqual(self.count('intake_company_revisions'),2)
        self.assertEqual(self.call('companies.list',{'after_id':'','limit':50,'role':'admin'})[0],400)
        self.assertEqual(self.call('emails.decision',{})[0],403)
        self.assertEqual(self.call('youtube.generate',{})[0],403)
        self.assertEqual(self.call('conversations.resume',{})[0],403)

    def test_revocation_at_commit_rolls_back_draft_and_receipt(self):
        def revoke(path, count):
            if path.endswith('/decisions') and count == 1:self.peer.denied=True
        self.peer.before_reply = revoke
        status, _ = self.save();self.assertEqual(status,403)
        self.assertEqual(self.count('intake_company_revisions'),0)
        self.assertEqual(self.count('intake_requests'),0)
        self.peer.denied=False;self.peer.before_reply=None
        self.assertEqual(self.save()[0],200)

    def test_outage_at_commit_rolls_back_and_never_falls_back_to_local_operator(self):
        def fail(path, count):
            if path.endswith('/decisions') and count == 1:self.peer.unavailable=True
        self.peer.before_reply=fail
        self.assertEqual(self.save()[0],503)
        self.assertEqual(self.count('intake_requests'),0)
        with self.db.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM review_actors WHERE id='local-operator'").fetchone()[0],0)

    def test_revocation_after_commit_blocks_reply_then_exact_retry_reconciles(self):
        def revoke(path, count):
            if path.endswith('/decisions') and count == 2:self.peer.denied=True
        self.peer.before_reply=revoke
        self.assertEqual(self.save()[0],403)
        self.assertEqual(self.count('intake_requests'),1)
        self.assertEqual(self.save()[0],403)
        self.peer.denied=False;self.peer.before_reply=None
        status, receipt = self.save();self.assertEqual(status,200,receipt);self.assertTrue(receipt['replayed'])
        self.assertEqual(self.count('intake_company_revisions'),1)
        self.assertEqual(self.save(name='Changed exact inputs')[0],409)

    def test_lost_reply_restart_and_fresh_process_keep_one_original_admission(self):
        status, original = self.save();self.assertEqual(status,200,original)
        self.apps['a']=self.compose('a')
        status, retry=self.save();self.assertEqual(status,200,retry)
        self.assertEqual(original['snapshot'],retry['snapshot']);self.assertTrue(retry['replayed'])
        program='''import asyncio,json,sys
from acquisition.bootstrap import build_tester_access
from acquisition.adapters.gateplane import TesterBinding
from test_tester_access import asgi_request
b=TesterBinding(**json.loads(sys.argv[2]))
app=build_tester_access(sys.argv[1],b,endpoint=sys.argv[3],control_credential=lambda:'service-a',origin='https://tester.example.test',environment='test')
status,value=asyncio.run(asgi_request(app,'human-a','companies.get',{'id':sys.argv[4],'revision':1}))
print(json.dumps({'status':status,'value':value}))'''
        from dataclasses import asdict
        result=subprocess.run([sys.executable,'-c',program,str(self.path),json.dumps(asdict(self.scopes['a'])),
            self.peer.endpoint,original['snapshot']['id']],env={**os.environ,'PYTHONPATH':'src:tests'},capture_output=True,text=True,timeout=20)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(json.loads(result.stdout),{'status':200,'value':original['snapshot']})

    def test_competing_identical_http_commands_converge_on_one_native_receipt(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(lambda _:self.save(),range(2)))
        self.assertEqual([s for s,_ in results],[200,200])
        self.assertEqual(results[0][1]['snapshot'],results[1][1]['snapshot'])
        self.assertEqual(sorted(v['replayed'] for _,v in results),[False,True])
        self.assertEqual(self.count('intake_requests'),1)
        self.assertEqual(self.count('intake_company_revisions'),1)

    def test_original_context_survives_restart_and_rejects_workspace_or_actor_switch(self):
        status,context=asyncio.run(asgi_request(self.apps['a'],'human-a','companies.save',{},
            path='/api/tester/context',raw=encoded({'operation':'companies.save'})))
        self.assertEqual(status,200,context)
        data={'payload':{'request_id':'uncertain','id':None,'expected_revision':0,'draft':{'company_name':'Original'}}}
        status,original=self.call('companies.save',data,expected_scope=context['scope_id']);self.assertEqual(status,200,original)
        # Both target workspaces are legitimately provisioned, but a retry may
        # not silently become a different workspace's new request.
        self.assertEqual(self.call('companies.save',data,'b',expected_scope=context['scope_id'])[0],409)
        peer=copy.deepcopy(self.peer.tokens['human-a']);peer['actor']['principal_id']='another-authorized-human'
        self.peer.tokens['human-peer']=peer
        self.assertEqual(self.call('companies.save',data,token='human-peer',expected_scope=context['scope_id'])[0],409)
        self.apps['a']=self.compose('a')
        status,retry=self.call('companies.save',data,expected_scope=context['scope_id'])
        self.assertEqual(status,200,retry);self.assertTrue(retry['replayed'])
        self.assertEqual(retry['snapshot'],original['snapshot'])
        self.assertEqual(self.count('intake_requests'),1)

    def test_revocation_while_waiting_for_writer_lock_blocks_queued_save(self):
        admitted=threading.Event()
        self.peer.before_reply=lambda path,count:admitted.set() if path.endswith('/decisions') else None
        with ThreadPoolExecutor(max_workers=1) as pool:
            with self.db.transaction():
                pending=pool.submit(self.save)
                self.assertTrue(admitted.wait(5))
                self.peer.denied=True
            self.assertEqual(pending.result(timeout=10)[0],403)
        self.assertEqual(self.count('intake_requests'),0)
        self.assertEqual(self.count('intake_company_revisions'),0)

    def test_outcomes_import_finalize_exact_download_and_receipts_recheck_authority(self):
        receipt, command = self.registration();cohort_id=receipt['result']['cohort_id']
        status, view=self.call('outcomes.view',{'cohort_id':cohort_id});self.assertEqual(status,200,view)
        cohort=view['cohort']
        source=report(cohort,[event(m,'qualified_enquiry' if i==0 else 'no_qualified_enquiry',at=NOW if i==0 else NOW+100)
            for i,m in enumerate(cohort['assignments'])],final=True)
        data={'source':encoded(source).decode(),'cohort_id':cohort_id}
        status,p=self.call('outcomes.preview',{'operation':'import','payload':data});self.assertEqual(status,200,p)
        # Native outcome keys are scoped by operation. Reusing the registration
        # ID for import and finalization must remain valid at the access layer.
        imported={'operation':'import','payload':data|{'request_id':'register','preview_id':p['preview_id']}}
        status,r=self.call('outcomes.command',imported)
        self.assertEqual(status,200,r)
        self.assertEqual(self.call('outcomes.command',imported),(200,r))
        changed=copy.deepcopy(imported);changed['payload']['source']+=' '
        self.assertEqual(self.call('outcomes.command',changed)[0],409)
        self.assertEqual(self.call('outcomes.command',imported),(200,r))
        status,p=self.call('outcomes.preview',{'operation':'finalize','payload':{'cohort_id':cohort_id}});self.assertEqual(status,200,p)
        status,r=self.call('outcomes.command',{'operation':'finalize','payload':{'cohort_id':cohort_id,'request_id':'register','preview_id':p['preview_id']}})
        self.assertEqual(status,200,r)
        args={'cohort_id':cohort_id,'report_id':'report'}
        status,s=self.call('outcomes.snapshot',args);self.assertEqual(status,200,s);self.assertEqual(s['snapshot'],source)
        self.assertEqual(self.call('outcomes.download',args|{'snapshot_id':'wrong'})[0],409)
        self.assertEqual(self.call('outcomes.download',args|{'snapshot_id':s['snapshot_id']})[1],s)
        self.assertEqual(self.call('outcomes.view',{'cohort_id':cohort_id},'b')[0],404)
        self.peer.denied=True
        self.assertEqual(self.call('outcomes.download',args|{'snapshot_id':s['snapshot_id']})[0],403)
        self.assertEqual(self.call('outcomes.receipt',{'operation':'register','request_id':'register'})[0],403)
        self.assertEqual(self.call('outcomes.command',command)[0],403)
        self.assertEqual(self.count('model_calls'),0);self.assertEqual(self.count('runs'),0)
        self.assertEqual(self.count('learning_beliefs'),0)

    def test_same_actor_and_installation_keep_workspace_command_keys_distinct(self):
        sibling=replace(self.scopes['a'],workspace_id='00000000-0000-0000-0001-000000000099',organization='organization-sibling')
        self.scopes['sibling']=sibling;provision_tester_access(self.path,sibling)
        self.peer.bindings['Bearer service-sibling']=sibling
        self.peer.tokens['human-sibling']=copy.deepcopy(self.peer.tokens['human-a'])
        self.peer.tokens['human-sibling']['workspace_id']=sibling.workspace_id
        self.apps['sibling']=self.compose('sibling')
        status,first=self.save(key='same-request');self.assertEqual(status,200,first)
        status,second=self.save(key='same-request',label='sibling');self.assertEqual(status,200,second)
        self.assertNotEqual(first['snapshot']['id'],second['snapshot']['id'])
        for label,original in (('a',first),('sibling',second)):
            status,retry=self.save(key='same-request',label=label)
            self.assertEqual(status,200,retry);self.assertTrue(retry['replayed'])
            self.assertEqual(retry['snapshot'],original['snapshot'])
            self.assertEqual(self.save(key='same-request',name='Changed',label=label)[0],409)
        self.assertEqual(self.count('intake_requests'),2)

    def test_four_mib_final_report_survives_json_envelope_and_finishes_once(self):
        receipt,_=self.registration();cohort_id=receipt['result']['cohort_id']
        status,view=self.call('outcomes.view',{'cohort_id':cohort_id});self.assertEqual(status,200,view)
        cohort=view['cohort']
        rows=[event(cohort['assignments'][i%6],'qualified_enquiry',event_id='large-event-'+str(i)) for i in range(5000)]
        value=report(cohort,rows,identity='large-final',final=True)
        document=encoded(value).decode()
        self.assertGreater(len(document.encode()),1024*1024)
        self.assertLess(len(document.encode()),4*1024*1024)
        document+=' '*(4*1024*1024-len(document.encode()))
        # Independent native parser accepts the exact source-size boundary.
        from acquisition.bootstrap import build_outcomes
        self.assertEqual(build_outcomes(self.path).parse_document(document),value)
        data={'cohort_id':cohort_id,'source':document}
        self.assertGreater(len(encoded({'operation':'outcomes.preview','arguments':{'operation':'import','payload':data},'expected_scope':'x'*64})),4*1024*1024)
        status,preview=self.call('outcomes.preview',{'operation':'import','payload':data})
        self.assertEqual(status,200,preview)
        self.assertEqual(self.call('outcomes.preview',{'operation':'import','payload':data|{'source':document+' '}})[0],400)
        command={'operation':'import','payload':data|{'request_id':'large-import','preview_id':preview['preview_id']}}
        status,imported=self.call('outcomes.command',command);self.assertEqual(status,200,imported)
        self.assertEqual(self.call('outcomes.command',command),(200,imported))
        status,preview=self.call('outcomes.preview',{'operation':'finalize','payload':{'cohort_id':cohort_id}})
        self.assertEqual(status,200,preview)
        final={'operation':'finalize','payload':{'cohort_id':cohort_id,'request_id':'large-finalize','preview_id':preview['preview_id']}}
        status,result=self.call('outcomes.command',final);self.assertEqual(status,200,result)
        audits=self.count('learning_events')
        status,replay=self.call('outcomes.command',final);self.assertEqual(status,200,replay)
        self.assertEqual(replay['result']['original_receipt'],result['result'])
        self.assertEqual(replay['result']['observation'],'HISTORICAL_RECEIPT_NO_CURRENT_AUTHORITY')
        self.assertEqual(self.count('learning_events'),audits)
        status,snapshot=self.call('outcomes.snapshot',{'cohort_id':cohort_id,'report_id':'large-final'})
        self.assertEqual(status,200,snapshot);self.assertEqual(snapshot['snapshot'],value)
        self.assertEqual(self.call('outcomes.view',{'cohort_id':cohort_id})[1]['received'],6)
        self.assertEqual(self.count('model_calls'),0)

    def test_removed_native_operator_is_not_recreated_despite_gateplane_allow(self):
        receipt, command=self.registration()
        with self.db.transaction() as db:db.execute('DELETE FROM review_actors WHERE organization=?',(self.scopes['a'].organization,))
        self.assertEqual(self.call('outcomes.command',command)[0],400)
        with self.db.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM review_actors WHERE organization=?',(self.scopes['a'].organization,)).fetchone()[0],0)
        self.assertEqual(self.call('outcomes.view',{'cohort_id':receipt['result']['cohort_id']})[0],200)

    def test_revocation_during_native_outcome_audit_rolls_back_all_journals(self):
        status,company=self.save();self.assertEqual(status,200,company)
        status,brief=self.call('briefs.save',{'payload':{'request_id':'brief','id':None,'expected_revision':0,
            'draft':{'company_id':company['snapshot']['id'],'company_revision':1}}});self.assertEqual(status,200,brief)
        data={'source':encoded(manifest(self.scopes['a'].organization)).decode(),
            'selection':{'brief_id':brief['snapshot']['id'],'brief_revision':1}}
        status,p=self.call('outcomes.preview',{'operation':'register','payload':data});self.assertEqual(status,200,p)
        from acquisition.adapters.sqlite.external_outcomes import SqliteExternalOutcomes
        original=SqliteExternalOutcomes.audit
        def revoke(store,*args):
            original(store,*args);self.peer.denied=True
        with patch.object(SqliteExternalOutcomes,'audit',revoke):
            status,value=self.call('outcomes.command',{'operation':'register','payload':data|{'request_id':'register','preview_id':p['preview_id']}})
        self.assertEqual(status,403,value)
        self.assertEqual(self.count('learning_commands'),0);self.assertEqual(self.count('learning_events'),0)

    def test_context_substitution_expiry_and_revoked_tokens_have_no_effect(self):
        for field,replacement in [('tenant_id',self.scopes['b'].tenant_id),('workspace_id',self.scopes['b'].workspace_id),
                ('external_identity',{'issuer':'https://other.test','subject':'subject-a'}),
                ('credential_expires_at',stamp(time.time()-1)),('schema_version',True)]:
            with self.subTest(field=field):
                self.peer.override=lambda path,v:v|{field:replacement} if path.endswith('/workspace-context') else v
                self.assertEqual(self.save()[0],503);self.assertEqual(self.count('intake_requests'),0)
        self.peer.override=None
        del self.peer.tokens['human-a']
        self.assertEqual(self.save()[0],401);self.assertEqual(self.count('intake_requests'),0)

    def test_replaced_store_after_startup_cannot_receive_original_request(self):
        replacement=Path(self.temp.name)/'other.sqlite'
        other=build_database(replacement)
        with other.connect() as db:db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        # Both provisioned objects are real stores, but their identities differ.
        self.path.write_bytes(replacement.read_bytes())
        self.assertEqual(self.save()[0],409);self.assertEqual(self.count('intake_requests'),0)

    def test_malformed_or_substituted_decisions_have_zero_native_effect(self):
        changes=[lambda v:v|{'schema_version':2},lambda v:v|{'actor':self.peer.tokens['human-b']['actor']},
            lambda v:v|{'workspace_id':self.scopes['b'].workspace_id},lambda v:v|{'input_hash':'sha256:'+'a'*64},
            lambda v:v|{'subject_hash':'sha256:'+'b'*64},lambda v:v|{'target':{'namespace':'acquisition','type':'workspace','id':'foreign'}},
            lambda v:v|{'obligations':[]},lambda v:v|{'obligations':v['obligations']+['unknown.obligation']},
            lambda v:v|{'authority_versions':v['authority_versions']|{'tenant_membership':None}},
            lambda v:v|{'authority_versions':v['authority_versions']|{'policy':'unsupported-policy.v2'}},
            lambda v:v|{'valid_for_ms':0},lambda v:v|{'valid_for_ms':True},lambda v:v|{'valid_until':stamp(time.time()-1)},
            lambda v:v|{'checked_at':stamp(time.time()+10)},lambda v:v|{'outcome':'approval_required'}]
        for change in changes:
            with self.subTest(change=changes.index(change)):
                self.peer.override=lambda path,v:change(v) if path.endswith('/decisions') else v
                self.assertIn(self.save(key='fault-'+str(changes.index(change)))[0],(403,503))
                self.assertEqual(self.count('intake_requests'),0)

    def test_transport_rejects_ambiguous_credentials_origin_and_duplicate_json(self):
        good=[(b'host',b'tester.example.test'),(b'origin',b'https://tester.example.test'),(b'content-type',b'application/json'),(b'authorization',b'Bearer human-a')]
        for headers in (good+[(b'authorization',b'Bearer human-b')],good+[(b'cookie',b'session=old')],
                [(k,b'https://foreign.test' if k==b'origin' else v) for k,v in good],
                [(k,b'foreign.test' if k==b'host' else v) for k,v in good]):
            self.assertIn(self.call('companies.list',{'after_id':'','limit':50},headers=headers)[0],(400,403))
        self.assertEqual(self.call('companies.list',{},raw=b'{"operation":"companies.list","operation":"companies.save","arguments":{}}')[0],400)
        self.assertEqual(self.call('companies.list',{},query=b'token=human-a')[0],404)
        oversized=encoded({'operation':'companies.list','arguments':{'after_id':'','limit':50},'expected_scope':'x'*64})
        oversized+=b' '*(6*4*1024*1024+64*1024+1-len(oversized))
        self.assertEqual(self.call('companies.list',{},raw=oversized)[0],400)
        self.assertEqual(len(self.peer.calls),0)

    def test_store_mapping_and_hosted_startup_fail_closed_without_provisioning(self):
        before=self.path.read_bytes()
        options=dict(endpoint=self.peer.endpoint,control_credential=lambda:'service-a',origin='https://tester.example.test')
        with self.assertRaises(ValueError):build_tester_access(self.path,self.scopes['a'],environment='production',**options)
        with self.assertRaises(ValueError):build_tester_access(self.path,replace(self.scopes['a'],store_id='store_wrong'),environment='test',**options)
        with self.assertRaises(ValueError):build_tester_access(Path(self.temp.name)/'missing.sqlite',self.scopes['a'],environment='test',**options)
        self.assertEqual(self.path.read_bytes(),before)
        self.assertEqual(len(self.peer.calls),0)

    def test_durable_binding_rejects_retargeting_and_remains_immutable(self):
        binding=self.scopes['a']
        for replacement in (replace(binding,tenant_id=self.scopes['b'].tenant_id),
                replace(binding,organization='another-organization'),replace(binding,issuer='https://different.test')):
            with self.subTest(binding=replacement):
                from acquisition.contracts import Conflict
                with self.assertRaises(Conflict):provision_tester_access(self.path,replacement)
        provision_tester_access(self.path,binding)
        with self.db.connect() as db:
            import sqlite3
            for command in ("DELETE FROM tester_workspace_bindings", "UPDATE tester_workspace_bindings SET payload='{}'",
                    "INSERT OR REPLACE INTO tester_workspace_bindings SELECT * FROM tester_workspace_bindings"):
                with self.assertRaises(sqlite3.IntegrityError):db.execute(command)
            self.assertEqual(db.execute('SELECT count(*) FROM tester_workspace_bindings').fetchone()[0],2)

    def test_binding_migration_is_atomic_and_keeps_existing_history(self):
        self.assertEqual(self.save()[0],200)
        with self.db.connect() as db:
            original=[tuple(r) for r in db.execute('SELECT * FROM intake_requests')]
            for trigger in ('tester_binding_no_update','tester_binding_no_delete','tester_binding_no_replace'):
                db.execute('DROP TRIGGER '+trigger)
            db.execute('DROP TABLE tester_workspace_bindings');db.execute('PRAGMA user_version=28')
        from acquisition.adapters.sqlite.database import Database
        apply=Database._apply_migration
        def fail(db,script):
            apply(db,script)
            if 'user_version=29' in script:raise OSError('interrupted binding migration')
        with patch.object(Database,'_apply_migration',side_effect=fail):
            with self.assertRaises(OSError):build_database(self.path)
        with self.db.connect() as db:
            self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0],28)
            self.assertIsNone(db.execute("SELECT 1 FROM sqlite_schema WHERE name='tester_workspace_bindings'").fetchone())
            self.assertEqual([tuple(r) for r in db.execute('SELECT * FROM intake_requests')],original)
        build_database(self.path)
        with self.db.connect() as db:
            self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0],29)
            self.assertEqual([tuple(r) for r in db.execute('SELECT * FROM intake_requests')],original)

    def test_gateplane_transport_never_retries_or_follows_redirects_and_redacts(self):
        self.peer.override=lambda path,v:b'{"schema_version":1,"schema_version":1}'
        status,value=self.call('companies.list',{'after_id':'','limit':50})
        self.assertEqual(status,503);self.assertNotIn('human-a',json.dumps(value));self.assertEqual(len(self.peer.calls),1)
        self.peer.override=None;self.peer.unavailable=True
        self.assertEqual(self.call('companies.list',{'after_id':'','limit':50})[0],503)
        self.assertEqual(len(self.peer.calls),2)

    def test_monotonic_deadline_prevents_delayed_decision_use(self):
        ticks=[0.0]
        transport=GateplaneHTTP(self.peer.endpoint,lambda:'service-a',environment='test')
        authority=GateplaneAuthority(self.scopes['a'],transport,monotonic=lambda:ticks[0])
        principal=authority.context('human-a','acquisition:intake.read.v1')
        def delay(path,count):
            if path.endswith('/decisions'):ticks[0]+=5
        self.peer.before_reply=delay
        with self.assertRaises(AccessUnavailable):authority.authorize('human-a',principal,'companies.list',{'after_id':'','limit':50},'read')

    def test_expiry_after_remote_check_is_rechecked_at_sqlite_commit(self):
        native=self.apps['a'].application.applications
        authority=self.apps['a'].application.authority
        ticks=[0.0];authority.monotonic=lambda:ticks[0]
        transaction=native.database.transaction
        @contextmanager
        def delayed():
            with transaction() as db:
                yield db
                ticks[0]+=10
        with patch.object(native.database,'transaction',delayed):
            self.assertEqual(self.save()[0],503)
        self.assertEqual(self.count('intake_requests'),0)
        self.assertEqual(self.count('intake_company_revisions'),0)


if __name__=='__main__':unittest.main()
