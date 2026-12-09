"""Offline generation binds exact native intake, paid-call receipts and review authority."""
from dataclasses import asdict, replace
import json
import os,subprocess,sys
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor
import unittest
import test_intake_email as foundation
from acquisition.bootstrap import build_intake
from acquisition.application.workspace import WorkspaceIntake
from acquisition.adapters.sqlite.reviews import SqliteReviews
from acquisition.contracts import canonical,digest,Conflict,NotFound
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
        result=restored.email_generation.resume('one','operator','generated')
        self.assertEqual(result['status'],'completed');self.assertEqual(len(self.gateway.requests),2)
        self.assertEqual(result['model_config'],self.config.payload())
        with self.assertRaises(Conflict):restored.email_generation.generate('one','operator','generated',command)
        from acquisition.contracts import NotFound
        with self.assertRaises(NotFound):restored.email_generation.request('foreign','operator','generated')
    def test_source_edit_between_calls_blocks_screen_and_publication(self):
        def change(n):
            if n==1:self.app.save_company('one','operator','changed',replace(self.company_draft,product_name='Changed'),company_id=self.company['id'],expected_revision=1)
        self.gateway.after=change
        result=self.generate();self.assertEqual(result['status'],'failed');self.assertEqual(len(self.gateway.requests),1)
        self.assertTrue(self.app.emails.not_committed('one','generated'))
        self.assertEqual(self.app.email_generation.resume('one','operator','generated'),result)
    def test_source_expiry_and_operator_revocation_prevent_first_call(self):
        for failure in ('expiry','revocation'):
            with self.subTest(failure=failure):
                if failure=='revocation':self.setUp()
                self.admit()
                if failure=='expiry':self.now+=86400*8
                else:
                    with self.app.store.database.transaction() as db:db.execute("UPDATE review_actors SET enabled=0 WHERE organization='one' AND id='operator'")
                result=self.app.email_generation.resume('one','operator','generated')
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
                self.app.email_generation.resume('one','operator','generated')
                self.assertEqual(len(self.gateway.requests),number)
                with self.assertRaises(Conflict):self.generate('new-key')
    def test_stop_queued_or_inflight_has_no_publication_or_repeated_calls(self):
        for inflight in (False,True):
            with self.subTest(inflight=inflight):
                if inflight:self.setUp()
                self.admit()
                if inflight:self.gateway.after=lambda n:self.app.email_generation.stop('one','operator','generated')
                else:self.app.email_generation.stop('one','operator','generated')
                result=self.app.email_generation.resume('one','operator','generated')
                self.assertEqual(result['status'],'cancelled');self.assertLessEqual(len(self.gateway.requests),1)
                self.assertTrue(self.app.emails.not_committed('one','generated'))
    def test_settled_response_loss_publishes_after_restart_without_provider(self):
        with patch.object(self.app.email_generation.store,'publish',side_effect=OSError('Lost process before publication')):
            with self.assertRaises(OSError):self.generate()
        self.assertEqual(self.app.email_generation.request('one','operator','generated')['status'],'ready_to_publish')
        restored=build_intake(self.path,clock=lambda:self.now)
        result=restored.email_generation.resume('one','operator','generated')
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
app.email_generation.resume('one','operator','generated')
"""
        child=subprocess.run([sys.executable,'-c',code,str(self.path),str(self.now)],env=os.environ|{'PYTHONPATH':'src:tests'},capture_output=True,text=True)
        self.assertEqual(child.returncode,42,child.stderr)
        self.now+=181
        restored=build_intake(self.path,clock=lambda:self.now,gateway=self.gateway)
        result=restored.email_generation.resume('one','operator','generated')
        self.assertEqual(result['status'],'completed');self.assertEqual(len(self.gateway.requests),1)
        self.assertEqual([c['status'] for c in result['calls']],['recorded','recorded'])
    def test_concurrent_admission_and_native_plan_substitution(self):
        with ThreadPoolExecutor(2) as pool:
            stages=list(pool.map(lambda _:self.admit(),range(2)))
        self.assertEqual(stages[0],stages[1]);self.assertEqual(self.counts()['runs'],1)
        with self.app.store.database.transaction() as db:
            db.execute("UPDATE tasks SET inputs=json_set(inputs,'$.request_id','substitute') WHERE run_id=?",(stages[0]['run_id'],))
        with self.assertRaises(Conflict):self.app.email_generation.resume('one','operator','generated')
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
        self.assertEqual(self.app.email_generation.stop('one','operator','generated')['status'],'cancelled')
        self.assertEqual(self.app.email_generation.resume('one','operator','generated')['status'],'cancelled')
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
        self.assertEqual(self.app.email_generation.request('one','operator','generated')['status'],'ready_to_publish')

    def test_stop_before_initial_admission_blocks_delayed_post(self):
        result=self.app.email_generation.stop('one','operator','generated')
        self.assertEqual(result['status'],'cancelled_before_admission')
        with self.assertRaises(Conflict):self.generate()
        self.assertEqual(self.gateway.requests,[]);self.assertEqual(self.counts()['runs'],0)

    def test_workspace_generation_recovery_and_stop_bind_the_original_operator(self):
        def workspace(actor, app=None):
            return WorkspaceIntake(app or self.app, organization='one', actor=actor)

        roles = SqliteReviews(self.app.store.database, lambda: self.now, None)
        roles.initialize_actor('one', 'another-operator', ('operator',))
        owner, peer, reviewer = (workspace(actor) for actor in ('operator', 'another-operator', 'reviewer'))
        key = 'generated'
        self.assertEqual(peer.stop_generation(key)['status'], 'cancelled_before_admission')
        admission = self.admit()

        def unexpected_model(*args, **kwargs):
            self.fail('An unauthorized resume must not resolve its model connection')

        for caller in (peer, reviewer):
            with self.subTest(actor=caller.actor):
                with self.assertRaises(Conflict):
                    caller.generation_request(key)
                with self.assertRaises(Conflict):
                    caller.generate_email({'request_id': key}, resume=True, model_intake=unexpected_model)
                with self.assertRaises(ValueError):
                    caller.stop_generation(key)
        with self.assertRaises(ValueError):
            reviewer.stop_generation('never-admitted')
        self.assertEqual(owner.generation_request(key)['run_id'], admission['run_id'])
        self.assertEqual(owner.generation_request(key)['status'], 'queued')
        self.assertEqual(self.gateway.requests, [])

        def resumed_model(config, *, needs_gateway):
            self.assertTrue(needs_gateway)
            self.assertEqual(config.payload(), self.config.payload())
            return build_intake(self.path, clock=lambda: self.now, gateway=self.gateway, model_config=config)

        restored = workspace('operator', build_intake(self.path, clock=lambda: self.now))
        replacement = build_intake(self.path.with_name('replacement.sqlite'), clock=lambda: self.now,
            gateway=self.gateway, model_config=self.config)
        with self.assertRaisesRegex(Conflict, 'original workspace store'):
            restored.generate_email({'request_id': key}, resume=True, model_intake=lambda *a, **kw: replacement)
        self.assertEqual(owner.generation_request(key)['status'], 'queued')
        self.assertEqual(self.gateway.requests, [])
        status = restored.generate_email({'request_id': key}, resume=True, model_intake=resumed_model)
        self.assertEqual(status['status'], 'completed')
        self.assertEqual(restored.generate_email({'request_id': key}, resume=True, model_intake=unexpected_model), status)
        self.assertEqual(len(self.gateway.requests), 2)
        with self.assertRaises(Conflict):
            peer.generate_email({'request_id': key}, resume=True, model_intake=unexpected_model)

    def test_scoped_workspace_prepares_reviews_and_exports_two_organizations(self):
        app = self.app
        roles = SqliteReviews(app.store.database, lambda: self.now, None)
        subjects = []
        for index, (org, name) in enumerate((('east', 'East Company'), ('west', 'West Company'))):
            operator, reviewer = org + '-operator', org + '-reviewer'
            roles.initialize_actor(org, operator, ('operator',))
            roles.initialize_actor(org, reviewer, ('reviewer',))
            write = WorkspaceIntake(app, organization=org, actor=operator)
            review = WorkspaceIntake(app, organization=org, actor=reviewer)
            company = write.save('companies', {'request_id': 'company', 'id': None, 'expected_revision': 0,
                'draft': json.loads(canonical(asdict(replace(self.company_draft, company_name=name,
                    claims=(replace(self.company_draft.claims[0], statement=name + ' offers advice.'),)))))})['snapshot']
            brief = write.save('briefs', {'request_id': 'brief', 'id': None, 'expected_revision': 0,
                'draft': json.loads(canonical(asdict(replace(self.brief_draft, company_id=company['id'],
                    channels=('email',), max_candidates=2))))})['snapshot']
            self.assertEqual(write.readiness(brief['id'], 1)['company_id'], company['id'])
            preview = write.preparation_preview(brief['id'], 1)
            confirmation = {'request_id': 'context', 'brief_id': brief['id'], 'brief_revision': 1,
                'preview_id': preview['id'], 'expected_context_revision': preview['context_revision'],
                'selected_claim_ids': [preview['claims'][0]['id']], 'include_description': False,
                'include_cta': True, 'review_days': 7, 'review_note': 'Reviewed source language.',
                'issues': [], 'confirmed': True}
            self.assertEqual(write.confirm_preparation(confirmation)['context']['reviewer'], operator)
            eligible = write.email_eligibility('context')
            source = json.loads(canonical(asdict(self.command(eligible)))) | {
                'context_request_id': 'context', 'request_id': 'proposal'}
            if index == 0:
                write.email_command('prepare', source)
            else:
                source.pop('confirmed_synthetic_preparation')
                source['allow_model_generation'] = True
                def configured(config, *, needs_gateway):
                    self.assertIsNone(config)
                    self.assertTrue(needs_gateway)
                    return app
                self.assertEqual(write.generate_email(source, resume=False, model_intake=configured)['status'], 'completed')
            view = review.email_view('proposal')
            subject = view['subject']['id']
            self.assertIn(name + ' offers advice.', canonical(view['batch']))
            if index:
                self.assertNotIn('East Company', canonical(view['batch']))
            self.assertFalse(view['approval_valid'])
            decision = {'request_id': 'decision', 'preparation_request_id': 'proposal', 'subject_id': subject,
                'decision': 'approve', 'reason': 'Verified the complete synthetic batch.', 'ttl_seconds': 300}
            with self.assertRaises(ValueError):
                write.email_command('decision', decision)
            approval = review.email_command('decision', decision)['value']
            self.assertEqual(approval['actor'], reviewer)
            self.assertEqual(review.email_receipt('decision', 'decision')['value']['id'], approval['id'])
            with self.assertRaises(NotFound):
                write.email_receipt('decision', 'decision')
            export = {'request_id': 'export', 'preparation_request_id': 'proposal',
                'subject_id': subject, 'approval_id': approval['id']}
            with self.assertRaises(ValueError):
                review.email_command('export', export)
            write.email_command('export', export)
            restored = WorkspaceIntake(build_intake(self.path, clock=lambda: self.now), organization=org, actor=operator)
            self.assertEqual(json.loads(restored.email_download('export', subject))['emails'], view['batch']['content']['rows'])
            subjects.append(subject)
            foreign = WorkspaceIntake(app, organization='local-conversations', actor='local-operator')
            with self.assertRaises(NotFound):
                foreign.preparation_preview(brief['id'], 1)
            if index:
                with self.assertRaises(Conflict):
                    write.email_download('export', subjects[0])
        self.assertEqual(len(set(subjects)), 2)
        self.assertEqual(len(self.gateway.requests), 2)
        with app.store.database.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM review_actors WHERE id IN ('local-operator','local-reviewer')").fetchone()[0], 0)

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
            result=self.app.email_generation.resume('one','operator','generated')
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
        models = self.server.workspace.models
        models.default_model = 'openai/gpt-oss-120b'
        offer = {'model': models.default_model, 'max_prompt_usd_per_million': 1,
                 'max_completion_usd_per_million': 2}
        h={'X-Intake-Store':p['store_id'], 'X-Operator-Model-Offer':json.dumps(offer)};gateway=OfflineGateway()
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
            models.default_model = 'openai/gpt-6.1-terra'
            for header in ({'X-Intake-Store':p['store_id']}, h):
                code,body,_=self.request('/api/intake/email-generations',command,header)
                self.assertEqual(code,409,body)
                self.assertTrue(json.loads(body)['email_not_saved'])
                self.assertEqual(self.request('/api/intake/email-generations/generated')[0],404)
            self.assertEqual(gateway.requests,[])
            models.default_model = offer['model']
            from acquisition.workflows.intake_generation import IntakeEmailGeneration
            with patch.object(IntakeEmailGeneration,'resume',autospec=True,
                              side_effect=lambda app,organization,actor,key:app.request(organization,actor,key)):
                code,body,_=self.request('/api/intake/email-generations',command,h)
            self.assertEqual(code,200,body);self.assertEqual(json.loads(body)['status'],'queued')
            self.assertEqual(gateway.requests,[])
            models.default_model = 'openai/gpt-6.1-terra'
            code,body,_=self.request('/api/intake/email-generations/resume',{'request_id':'generated'},h)
            self.assertEqual(code,200,body);self.assertEqual(json.loads(body)['status'],'completed')
            self.assertEqual(json.loads(body)['model_config']['max_completion_usd_per_million'],2)
            for request in gateway.requests:
                self.assertEqual(request['model'],offer['model'])
                self.assertEqual(request['provider']['max_price']['completion'],2)
        models.default_model = 'openai/gpt-6.1-terra'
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
