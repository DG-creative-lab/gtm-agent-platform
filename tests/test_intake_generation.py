"""Offline generation binds exact native intake, paid-call receipts and review authority."""
from dataclasses import replace
import json
import os,subprocess,sys
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor
import unittest
import test_intake_email as foundation
from acquisition.bootstrap import build_intake
from acquisition.contracts import canonical,digest,Conflict
from acquisition.reasoning import ModelConfig

class OfflineGateway:
    def __init__(self):self.requests=[];self.after=None
    def complete(self,request):
        self.requests.append(request)
        data=json.loads(request['messages'][-1]['content'])
        name=request['tools'][0]['function']['name']
        if name=='propose_intake_email':
            args={'source_id':data['source_id'],'rows':[{'recipient_context_id':r['recipient_context_id'],
                'product_fact_id':data['product_facts']['facts'][0]['id'],'subject':'A question about your plans',
                'opening':'Would you like to explore this option?','question':'What would help you decide?'} for r in data['recipients']]}
        else:
            args={'candidate_hash':data['candidate_hash'],'rows':[{'recipient_context_id':r['recipient_context_id'],
                'verdict':'pass','reason':'none'} for r in data['rendered']]}
        if self.after:self.after(len(self.requests))
        return {'message':{'role':'assistant','tool_calls':[{'id':'call','type':'function','function':{'name':name,'arguments':canonical(args)}}]}}

class IntakeGenerationTests(unittest.TestCase):
    seed=foundation.IntakeEmailTests.seed
    review_inputs=foundation.IntakeEmailTests.review_inputs
    command=foundation.IntakeEmailTests.command
    preview=foundation.IntakeEmailTests.preview
    view=foundation.IntakeEmailTests.view
    approve=foundation.IntakeEmailTests.approve
    export=foundation.IntakeEmailTests.export
    counts=foundation.IntakeEmailTests.counts
    # Only the dedicated generation tests are collected; legacy behavior remains in its own suite.
    def setUp(self):
        foundation.IntakeEmailTests.setUp(self);self.gateway=OfflineGateway();self.config=ModelConfig('offline/authored',max_calls=2,force_tool_choice=True)
        self.app=build_intake(self.path,clock=lambda:self.now,gateway=self.gateway,model_config=self.config)
    def generation_command(self):
        from acquisition.campaigns import IntakeEmailGenerationRequest
        old=self.command()
        return IntakeEmailGenerationRequest(old.context_request_id,old.preview_id,old.evidence,True)
    def generate(self,key='generated'):
        return self.app.email_generation.generate('one','operator',key,self.generation_command())
    def test_generated_framing_uses_exact_facts_then_existing_approval_and_export(self):
        result=self.generate();self.assertEqual(result['status'],'completed');self.assertEqual(len(self.gateway.requests),2)
        batch=self.view('generated')['batch'];self.assertEqual(batch['schema'],'intake-email-batch/v3')
        self.assertFalse(self.view('generated')['approval_valid'])
        self.assertNotIn('UNSELECTED',canonical(batch))
        for row in batch['content']['rows']:
            self.assertIn('Aster offers a retail advice package.',row['email']['text'])
            self.assertIn('Subject to the published terms.',row['email']['text'])
            self.assertIn('Read Aster terms.',row['email']['text'])
        approval=self.approve(request='generated');view=self.view('generated')
        self.export(request='generated',approval=approval,subject=view['subject']['id'])
        data=json.loads(self.app.email_reviews.download('one','operator','export',view['subject']['id']))
        self.assertEqual(data['emails'],batch['content']['rows']);self.assertEqual(data['live_send_authority'],'none')
        self.assertEqual(self.generate(),result);self.assertEqual(len(self.gateway.requests),2)
        with self.assertRaises(Conflict):self.generate('new-key')

    def admit(self):
        return self.app.email_generation.store.admit('one','operator','generated',self.generation_command(),self.config)
    def test_original_admission_restart_and_changed_inputs_do_not_repeat_budget(self):
        command=self.generation_command();stage=self.admit()
        self.assertEqual(self.gateway.requests,[])
        with self.assertRaises(Conflict):self.app.email_generation.generate('one','operator','generated',replace(command,evidence=replace(command.evidence,note='Different note.')))
        with self.assertRaises(Conflict):self.generate('fresh-key')
        restored=build_intake(self.path,clock=lambda:self.now,gateway=self.gateway,model_config=replace(self.config,model='other/model'))
        result=restored.email_generation.resume('one','generated')
        self.assertEqual(result['status'],'completed');self.assertEqual(len(self.gateway.requests),2)
        self.assertEqual(result['model_config'],self.config.payload())
        with self.assertRaises(Conflict):restored.email_generation.generate('one','operator','generated',command)
        from acquisition.contracts import NotFound
        with self.assertRaises(NotFound):restored.email_generation.request('foreign','generated')
    def test_source_edit_between_calls_blocks_screen_and_publication(self):
        def change(n):
            if n==1:self.app.save_company('one','operator','changed',replace(self.company_draft,product_name='Changed'),company_id=self.company['id'],expected_revision=1)
        self.gateway.after=change
        result=self.generate();self.assertEqual(result['status'],'failed');self.assertEqual(len(self.gateway.requests),1)
        self.assertTrue(self.app.emails.not_committed('one','generated'))
        self.assertEqual(self.app.email_generation.resume('one','generated'),result)
    def test_source_expiry_and_operator_revocation_prevent_first_call(self):
        for failure in ('expiry','revocation'):
            with self.subTest(failure=failure):
                if failure=='revocation':self.setUp()
                self.admit()
                if failure=='expiry':self.now+=86400*8
                else:
                    with self.app.store.database.transaction() as db:db.execute("UPDATE review_actors SET enabled=0 WHERE organization='one' AND id='operator'")
                result=self.app.email_generation.resume('one','generated')
                self.assertEqual(result['status'],'failed');self.assertEqual(self.gateway.requests,[])
    def test_uncertain_first_or_second_call_never_repeats_on_any_key(self):
        for number in (1,2):
            with self.subTest(number=number):
                if number==2:self.setUp()
                def uncertain(n):
                    if n==number:raise OSError('Offline injected unknown outcome')
                self.gateway.after=uncertain
                result=self.generate();self.assertEqual(result['status'],'failed')
                self.assertTrue(any(c['status']=='unknown' for c in result['calls']))
                self.gateway.after=None
                self.app.email_generation.resume('one','generated')
                self.assertEqual(len(self.gateway.requests),number)
                with self.assertRaises(Conflict):self.generate('new-key')
    def test_stop_queued_or_inflight_has_no_publication_or_repeated_calls(self):
        for inflight in (False,True):
            with self.subTest(inflight=inflight):
                if inflight:self.setUp()
                self.admit()
                if inflight:self.gateway.after=lambda n:self.app.email_generation.stop('one','generated')
                else:self.app.email_generation.stop('one','generated')
                result=self.app.email_generation.resume('one','generated')
                self.assertEqual(result['status'],'cancelled');self.assertLessEqual(len(self.gateway.requests),1)
                self.assertTrue(self.app.emails.not_committed('one','generated'))
    def test_settled_response_loss_publishes_after_restart_without_provider(self):
        with patch.object(self.app.email_generation.store,'publish',side_effect=OSError('Lost process before publication')):
            with self.assertRaises(OSError):self.generate()
        self.assertEqual(self.app.email_generation.request('one','generated')['status'],'ready_to_publish')
        restored=build_intake(self.path,clock=lambda:self.now)
        result=restored.email_generation.resume('one','generated')
        self.assertEqual(result['status'],'completed');self.assertEqual(len(self.gateway.requests),2)
        original=restored.email_reviews.view('one','generated')
        with patch.object(self.gateway,'complete',side_effect=AssertionError('Read must not infer')):
            for _ in range(3):self.assertEqual(restored.email_reviews.view('one','generated'),original)
    def test_process_death_after_recorded_proposal_reuses_receipt(self):
        stage=self.admit()
        code="""import os,sys
from acquisition.bootstrap import build_intake
from acquisition.adapters.sqlite.inference import SqliteCalls
from test_intake_generation import OfflineGateway
original=SqliteCalls.record
def crash(self,*args,**kwargs):
 original(self,*args,**kwargs)
 os._exit(42)
SqliteCalls.record=crash
app=build_intake(sys.argv[1],clock=lambda:float(sys.argv[2]),gateway=OfflineGateway())
app.email_generation.resume('one','generated')
"""
        child=subprocess.run([sys.executable,'-c',code,str(self.path),str(self.now)],env=os.environ|{'PYTHONPATH':'src:tests'},capture_output=True,text=True)
        self.assertEqual(child.returncode,42,child.stderr)
        self.now+=181
        restored=build_intake(self.path,clock=lambda:self.now,gateway=self.gateway)
        result=restored.email_generation.resume('one','generated')
        self.assertEqual(result['status'],'completed');self.assertEqual(len(self.gateway.requests),1)
        self.assertEqual([c['status'] for c in result['calls']],['recorded','recorded'])
    def test_concurrent_admission_and_native_plan_substitution(self):
        with ThreadPoolExecutor(2) as pool:
            stages=list(pool.map(lambda _:self.admit(),range(2)))
        self.assertEqual(stages[0],stages[1]);self.assertEqual(self.counts()['runs'],1)
        with self.app.store.database.transaction() as db:
            db.execute("UPDATE tasks SET inputs=json_set(inputs,'$.request_id','substitute') WHERE run_id=?",(stages[0]['run_id'],))
        with self.assertRaises(Conflict):self.app.email_generation.resume('one','generated')
        self.assertEqual(self.gateway.requests,[])
    def test_rejected_screen_and_missing_recipient_never_publish(self):
        for failure in ('reject','missing'):
            with self.subTest(failure=failure):
                if failure=='missing':self.setUp()
                original=self.gateway.complete
                def invalid(request):
                    result=original(request);fn=result['message']['tool_calls'][0]['function'];args=json.loads(fn['arguments'])
                    if failure=='reject' and fn['name']=='record_channel_screen':args['rows'][0]|={'verdict':'reject','reason':'unsupported_fact'}
                    if failure=='missing' and fn['name']=='propose_intake_email':args['rows'].pop()
                    fn['arguments']=canonical(args);return result
                self.gateway.complete=invalid
                result=self.generate();self.assertEqual(result['status'],'failed')
                self.assertEqual(len(self.gateway.requests),2 if failure=='reject' else 1)
                self.assertTrue(self.app.emails.not_committed('one','generated'))
    def test_two_authored_products_never_inherit_approval_or_default_facts(self):
        first=self.generate();first_subject=self.view('generated')['subject']['id'];self.approve(request='generated')
        self.app.save_company('one','operator','birch',replace(self.company_draft,company_name='Birch',product_name='Birch advice',
            claims=(replace(self.company_draft.claims[0],statement='Birch offers tailored advice.'),)),company_id=self.company['id'],expected_revision=1)
        self.app.save_brief('one','operator','birch-brief',replace(self.brief_draft,company_revision=2,channels=('email',)),brief_id=self.brief['id'],expected_revision=2)
        self.context_request='birch-review';self.review_inputs(3)
        self.generate('birch-generated');v=self.view('birch-generated')
        self.assertFalse(v['approval_valid']);self.assertNotEqual(v['subject']['id'],first_subject)
        for row in v['batch']['content']['rows']:
            self.assertIn('Birch offers tailored advice.',row['email']['text'])
            self.assertNotIn('Aster offers',row['email']['text'])

    def test_stop_after_settlement_before_publication_prevents_late_draft(self):
        with patch.object(self.app.email_generation.store,'publish',side_effect=OSError('Process interrupted')):
            with self.assertRaises(OSError):self.generate()
        self.assertEqual(self.app.email_generation.stop('one','generated')['status'],'cancelled')
        self.assertEqual(self.app.email_generation.resume('one','generated')['status'],'cancelled')
        self.assertTrue(self.app.emails.not_committed('one','generated'))
        self.assertEqual(len(self.gateway.requests),2)

    def test_fixed_preparation_cannot_take_an_admitted_generation_identity(self):
        self.admit()
        with self.assertRaises(Conflict):self.app.emails.prepare('one','operator','generated',self.command())
        self.assertTrue(self.app.emails.not_committed('one','generated'))
        self.assertEqual(self.gateway.requests,[])
    def test_substituted_model_request_cannot_reserve_budget(self):
        from acquisition.reasoning import CallScope
        stage=self.admit();claim=self.app.email_generation.tasks.claim('one',self.now,180,run_id=stage['run_id'])
        scope=CallScope('one',claim.run_id,claim.task_id,claim.token)
        with self.assertRaises(Conflict):self.app.email_generation.calls.reserve(scope,stage['id']+':proposal','substituted-envelope',2,self.now)
        self.assertEqual(self.app.email_generation.calls.inspect('one',stage['run_id']),[])
    def test_publication_rechecks_operator_generation_after_insert_and_rolls_back(self):
        with self.app.store.database.transaction() as db:
            db.execute("CREATE TRIGGER generation_authority_probe AFTER INSERT ON intake_requests WHEN new.request_id LIKE 'intake-email:%' BEGIN UPDATE review_actors SET generation=generation+1 WHERE organization='one' AND id='operator'; END")
        with self.assertRaises(Conflict):self.generate()
        self.assertEqual(len(self.gateway.requests),2)
        self.assertTrue(self.app.emails.not_committed('one','generated'))
        self.assertEqual(self.app.email_generation.request('one','generated')['status'],'ready_to_publish')

    def test_stop_before_initial_admission_blocks_delayed_post(self):
        result=self.app.email_generation.stop('one','generated')
        self.assertEqual(result['status'],'cancelled_before_admission')
        with self.assertRaises(Conflict):self.generate()
        self.assertEqual(self.gateway.requests,[]);self.assertEqual(self.counts()['runs'],0)

    def test_missing_unsupported_or_contradictory_intake_never_admits_or_falls_back(self):
        for case in ('missing','unsupported','contradictory'):
            with self.subTest(case=case):
                if case!='missing':self.setUp()
                draft=replace(self.brief_draft,channels=('email',),objective='' if case=='missing' else self.brief_draft.objective)
                if case=='unsupported':draft=replace(draft,channels=('postal',))
                self.app.save_brief('one','operator','blocked-brief',draft,brief_id=self.brief['id'],expected_revision=2)
                self.context_request='blocked-review'
                self.review_inputs(3,issues=('Conflicting evidence remains unresolved.',) if case=='contradictory' else ())
                before=self.counts()
                with self.assertRaises(Conflict):self.generate()
                self.assertEqual(self.counts(),before);self.assertEqual(self.gateway.requests,[])
    def test_inspection_and_verified_pause_keep_history_without_new_generation(self):
        self.generate();batch=self.view('generated')['batch'];before=self.counts()
        restored=build_intake(self.path,clock=lambda:self.now,read_only=True,gateway=self.gateway,model_config=self.config)
        self.assertEqual(restored.email_reviews.view('one','generated')['batch'],batch)
        with self.assertRaises(Conflict):restored.email_generation.generate('one','operator','different',self.generation_command())
        self.assertFalse(restored.email_generation.not_admitted('one','different'))
        self.assertEqual(self.counts(),before);self.assertEqual(len(self.gateway.requests),2)
        paused=build_intake(self.path,clock=lambda:self.now,verified_admissions=True,gateway=self.gateway,model_config=self.config)
        self.assertEqual(paused.email_reviews.view('one','generated')['batch'],batch)
        with self.assertRaises(Conflict):paused.email_generation.generate('one','operator','different',self.generation_command())
        self.assertFalse(paused.email_generation.not_admitted('one','different'))
        self.assertEqual(len(self.gateway.requests),2)

    def test_admitted_prompt_and_tools_survive_later_builder_changes(self):
        stage=self.admit();contract=stage['prompt_contract']
        with patch('acquisition.adapters.sqlite.intake_generation.generation_messages',side_effect=AssertionError('Do not rebuild the admitted prompt')):
            result=self.app.email_generation.resume('one','generated')
        self.assertEqual(result['status'],'completed')
        self.assertEqual(self.gateway.requests[0],contract['proposal'])
        self.assertEqual(self.gateway.requests[1]['messages'][0],contract['screen_system'])
        self.assertEqual(self.gateway.requests[1]['tools'],[contract['screen_tool']])
        self.assertEqual(self.view('generated')['batch']['generation']['prompt_contract_hash'],digest(contract))

    def test_generation_history_never_recreates_administratively_removed_reviewer(self):
        self.app.initialize_email_defaults('one')
        self.generate()
        subject=self.view('generated')['subject']['id']
        self.app.email_reviews.decide('one','local-reviewer','local-approve','generated',subject,'approve','Reviewed all exact synthetic emails.',3600)
        self.assertTrue(self.view('generated')['approval_valid'])
        with self.app.store.database.transaction() as db:
            db.execute("DELETE FROM review_actors WHERE organization='one' AND id='local-reviewer'")
        self.app.initialize_email_defaults('one')
        with self.app.store.database.connect() as db:
            self.assertIsNone(db.execute("SELECT 1 FROM review_actors WHERE organization='one' AND id='local-reviewer'").fetchone())
        self.assertFalse(self.view('generated')['approval_valid'])


class IntakeGenerationHttpTests(unittest.TestCase):
    import test_workspace as workspace_module
    setUp=workspace_module.WorkspaceHttpTests.setUp
    stop=workspace_module.WorkspaceHttpTests.stop
    request=workspace_module.WorkspaceHttpTests.request
    seed=foundation.foundation.IntakePreparationTests.seed
    review_inputs=foundation.foundation.IntakePreparationTests.review_inputs
    def test_guarded_generation_uses_existing_exact_review_and_provider_free_reconciliation(self):
        self.now=foundation.NOW;self.app=build_intake(self.root/'data'/'conversations.sqlite',clock=lambda:self.now)
        self.seed(organization='local-conversations')
        self.app.save_brief(self.organization,'operator','email-brief',replace(self.brief_draft,channels=('email',)),brief_id=self.brief['id'],expected_revision=1)
        self.context_request='email-review';self.review_inputs(2)
        _,body,_=self.request('/api/intake/emails/eligibility?context_request_id=email-review');p=json.loads(body)
        command={'request_id':'generated','context_request_id':'email-review','preview_id':p['id'],'allow_model_generation':True,
            'evidence':{'reference_ids':[r['id'] for r in p['references']],'checked_on':p['checked_on'],'review_days':1,
                'note':'Reviewed exact wording and sources.','confirmed_official_sources':True,'confirmed_exact_wording':True}}
        h={'X-Intake-Store':p['store_id']};gateway=OfflineGateway()
        with patch.object(self.server.workspace.models,'_legacy_gateway',return_value=gateway):
            for path in ('/api/intake/email-generations','/api/intake/email-generations/resume','/api/intake/email-generations/stop'):
                self.assertEqual(self.request(path,headers=h|{'Origin':self.base})[0],404)
            for bad in ({'Origin':'https://attacker.invalid'},{'X-Workspace-Token':''},{'Host':'attacker.invalid'}):
                self.assertEqual(self.request('/api/intake/email-generations',command,h|bad)[0],403)
            self.assertEqual(self.request('/api/intake/email-generations',command,h|{'X-Intake-Store':'other'})[0],409)
            for field in ('organization','actor','model'):
                code,body,_=self.request('/api/intake/email-generations',command|{field:'foreign'},h)
                self.assertEqual(code,409,body);self.assertTrue(json.loads(body)['email_not_saved'])
            malformed=command|{'request_id':'malformed-array','evidence':command['evidence']|{'reference_ids':{v:True for v in command['evidence']['reference_ids']}}}
            code,body,_=self.request('/api/intake/email-generations',malformed,h)
            self.assertEqual(code,409,body);self.assertTrue(json.loads(body)['email_not_saved'])
            self.assertEqual(gateway.requests,[])
            code,body,_=self.request('/api/intake/email-generations',command,h)
            self.assertEqual(code,200,body);self.assertEqual(json.loads(body)['status'],'completed')
        with patch.object(self.server.workspace.models,'_legacy_gateway',side_effect=AssertionError('Completed requests never activate a provider')):
            for path,payload in (('/api/intake/email-generations/generated',None),('/api/intake/email-generations',command),('/api/intake/email-generations/resume',{'request_id':'generated'})):
                code,body,_=self.request(path,payload,h);self.assertEqual(code,200,body)
            code,body,_=self.request('/api/intake/emails/requests/generated');self.assertEqual(code,200,body);view=json.loads(body)
            self.assertFalse(view['approval_valid']);self.assertEqual(view['batch']['content']['model_calls'],2)
            decision={'request_id':'approve','preparation_request_id':'generated','subject_id':view['subject']['id'],
                'decision':'approve','reason':'Reviewed every generated email and exact fact.','ttl_seconds':3600}
            code,body,_=self.request('/api/intake/emails/decision',decision,h);self.assertEqual(code,200,body)
            approval=json.loads(body)['value']['id']
            export={'request_id':'export','preparation_request_id':'generated','subject_id':view['subject']['id'],'approval_id':approval}
            code,body,_=self.request('/api/intake/emails/export',export,h);self.assertEqual(code,200,body)
            code,body,_=self.request('/api/intake/emails/exports/export?subject_id='+view['subject']['id'])
            self.assertEqual(code,200,body);self.assertEqual(json.loads(body)['emails'],view['batch']['content']['rows'])
        self.assertEqual(len(gateway.requests),2)
