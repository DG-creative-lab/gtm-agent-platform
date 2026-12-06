"""New-work defaults and old-subject recovery use different, durable contracts."""
import json
import os
import subprocess
import sys
import sqlite3
import tempfile
import unittest
from contextlib import closing
from unittest.mock import patch
from pathlib import Path

from acquisition.bootstrap import build_workspace, build, build_intake, build_profile_preparation
from acquisition.adapters.sqlite.database import Database
from acquisition.campaigns import CampaignBriefDraft
from acquisition.creative import CompanyDraft
from acquisition.contracts import Conflict, canonical
from acquisition.conversations import CAPABILITY, FIXTURE_MESSAGE
from acquisition.reasoning import ModelConfig, ModelError
from test_conversations import PlannerModel
from test_intake_planning import IntakeModel
from acquisition.conversations import (
    COMPANY_CONTEXT_CONTRACT, LEGACY_COMPANY_CONTRACT, CompanyContextRequired,
)


NOW = 1794528000.0


class CompanyContextMigrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def workspace(self, **options):
        return build_workspace(self.root, real_clock=lambda: NOW, **options)

    def test_retired_advertising_journal_reopens_read_only_and_never_becomes_outreach(self):
        from acquisition.contracts import canonical
        workspace = self.workspace()
        cid = workspace.create_conversation('old-advertising', 'Saved advertising')['id']
        native = workspace._conversation_app()
        self.assertFalse(workspace.conversation(cid)['retired_advertising'])
        native.conversations.store.append('local-conversations', cid, 'old-message', 0,
            'Prepare YouTube placements.', NOW)
        self.assertTrue(workspace.conversation(cid)['retired_advertising'])
        with self.assertRaisesRegex(Conflict, 'read-only'):
            workspace.route_followup(cid,'legacy-followup',1,'Prepare it.',False)
        frozen = canonical({'schema': 'youtube-manual-export/v1', 'historical': True})
        with native.conversations.store.database.transaction() as db:
            db.execute('INSERT INTO youtube_interactions VALUES(?,?,?,?,?,?)',
                ('local-conversations','voice-comparison-demo-v1',cid,1,'original-operation',frozen))
            db.execute('INSERT INTO youtube_revisions VALUES(?,?,?,?,?)',
                ('local-conversations','voice-comparison-demo-v1','original-campaign',1,frozen))
            db.execute('INSERT INTO youtube_requests VALUES(?,?,?,?,?,?)',
                ('local-conversations','local-operator','export','original-request',frozen,frozen))
        self.assertTrue(workspace.conversation(cid)['retired_advertising'])
        reopened = self.workspace()
        self.assertTrue(reopened.conversation(cid)['retired_advertising'])
        self.assertTrue(any(row['id'] == cid for row in reopened.conversations()['conversations']))
        operations = [
            lambda: reopened.message_conversation(cid,'switch',1,'Prepare Fielddesk emails for GBP 600.'),
            lambda: reopened.route_followup(cid,'followup',1,'Prepare a postal campaign.',False),
            lambda: reopened.plan_conversation_fixture(cid,'plan',1),
            lambda: reopened.start_preparation(cid,'prepare',1,True,False),
            lambda: reopened.reply_budget_conversation(cid,'budget',1,'plan','GBP 600'),
        ]
        for operation in operations:
            with self.assertRaisesRegex(Conflict, 'read-only'):
                operation()
        with native.conversations.store.database.connect() as db:
            for table in ('runs','model_calls','drafts','youtube_preparations'):
                self.assertEqual(db.execute('SELECT count(*) FROM '+table).fetchone()[0],0)
            self.assertEqual(db.execute('SELECT payload FROM youtube_revisions').fetchone()[0],frozen)
            self.assertEqual(db.execute('SELECT receipt FROM youtube_requests').fetchone()[0],frozen)
            self.assertEqual(db.execute('SELECT revision FROM conversations WHERE id=?',(cid,)).fetchone()[0],1)
        self.assertEqual(reopened.listing()['sessions'],[])
        stopped = reopened.stop_execution(cid,'stop-existing-work',1)
        self.assertTrue(stopped['execution']['stopped'])
        fresh = reopened.create_conversation('fresh-outreach','Fresh outreach')['id']
        self.assertFalse(reopened.conversation(fresh)['retired_advertising'])
        reopened.message_conversation(fresh,'email',0,'Prepare Fielddesk email and human calls for GBP 600.')
        self.assertTrue(reopened.conversation(fresh)['sequence_journeys'])

    def test_saved_legacy_advertising_cannot_use_the_postal_model_planner(self):
        model=PlannerModel()
        app=build(self.root/'legacy.sqlite', clock=lambda:NOW, gateway=model,
            model_config=ModelConfig('test/model',max_calls=2,force_tool_choice=True))
        cid=app.conversations.create('one','legacy','Saved legacy request')['id']
        app.conversations.message('one',cid,'message',0,'Prepare YouTube placements for GBP 600.')
        with self.assertRaisesRegex(ValueError, 'Advertising is unsupported'):
            app.conversations.plan('one',cid,'plan',1)
        self.assertEqual(model.requests,[])
        self.assertEqual(app.conversations.view('one',cid)['plans'],[])

    def test_reopened_ordinary_worker_leaves_retained_advertising_tasks_unclaimed(self):
        from acquisition.runtime import TaskSpec
        path=self.root/'retained-tasks.sqlite'
        app=build(path,clock=lambda:NOW)
        runs=[app.tasks.create('one','old-'+str(i),[TaskSpec(capability,{})],NOW)
              for i,capability in enumerate(('youtube.prepare.v1','youtube.contextual_ranking.v1'))]
        reopened=build(path,clock=lambda:NOW)
        for run in runs:
            before=reopened.tasks.inspect('one',run)
            self.assertFalse(reopened.worker.tick('one',run_id=run))
            self.assertEqual(reopened.tasks.inspect('one',run),before)
            self.assertEqual(before['run']['status'],'queued')

    def test_retired_history_does_not_leak_across_organizations(self):
        workspace = self.workspace()
        cid = workspace.create_conversation('direct','Direct work')['id']
        native = workspace._conversation_app()
        # The same public identity in another organization must not fence this chat.
        with native.conversations.store.database.transaction() as db:
            db.execute("INSERT INTO conversations(organization,id,request_id,title,revision,created_at,product_contract) VALUES(?,?,?,?,?,?,?)",
                ('foreign',cid,'foreign','Private',0,NOW,COMPANY_CONTEXT_CONTRACT))
            db.execute('INSERT INTO youtube_interactions VALUES(?,?,?,?,?,?)',
                ('foreign','private-profile',cid,1,'private-operation','{}'))
        self.assertFalse(workspace.conversation(cid)['retired_advertising'])

    def test_explicit_advertising_exclusions_preserve_direct_planning_and_reopen(self):
        from acquisition.conversations import advertising_request
        exclusions = ["Do not run advertising.", "Don't launch YouTube campaigns.",
            "Never buy Google ads.", "Exclude paid media.",
            "Do not run advertising or YouTube campaigns.",
            "Do not run paid advertising.", "without using advertising",
            "not using paid advertising", "avoid running paid advertising",
            "without using paid advertising or YouTube campaigns"]
        for exclusion in exclusions:
            with self.subTest(exclusion=exclusion):
                self.assertFalse(advertising_request(exclusion))
        for affirmative in ("Do not cancel advertising.",
                            "Do not run advertising, but launch YouTube campaigns.",
                            "Do not run email. Run Google ads.",
                            "Do not run paid advertising, but run YouTube campaigns.",
                            "Continue using paid advertising.", "not cancelling paid advertising"):
            with self.subTest(affirmative=affirmative):
                self.assertTrue(advertising_request(affirmative))
        model = PlannerModel()
        w = self.workspace(new_work_contract=LEGACY_COMPANY_CONTRACT, gateway_factory=lambda:model)
        cid = w.create_conversation('excluded-advertising','Direct work')['id']
        message = 'Prepare a UK contractor direct-mail response experiment for £600. Do not run paid advertising.'
        w.message_conversation(cid,'message',0,message)
        plan = w.plan_conversation(cid,'plan',1)['current_plan']
        self.assertEqual(plan['status'],'succeeded')
        self.assertEqual(plan['result']['outcome'],'brief_proposal')
        self.assertEqual(len(model.requests),1)
        reopened = self.workspace(new_work_contract=LEGACY_COMPANY_CONTRACT)
        self.assertFalse(reopened.conversation(cid)['retired_advertising'])
        reopened.message_conversation(cid,'followup',1,'Keep the same postal scope.')
        self.assertEqual(reopened.conversation(cid)['revision'],2)
        retained=reopened.create_conversation('retained-exclusion','Retained direct work')['id']
        reopened._conversation_app().conversations.store.append('local-conversations',retained,'historical',0,
            'Prepare UK contractor direct mail for £600 without using advertising.',NOW)
        restarted=self.workspace(new_work_contract=LEGACY_COMPANY_CONTRACT)
        self.assertFalse(restarted.conversation(retained)['retired_advertising'])
        restarted.message_conversation(retained,'continue',1,'Keep the same direct scope.')

    def test_retired_generic_action_recovery_and_worker_claim_remain_fenced(self):
        from test_conversation_actions import ActionGateway
        model = ActionGateway(); model.action = 'clarify'
        w = self.workspace(new_work_contract=LEGACY_COMPANY_CONTRACT, gateway_factory=lambda:model)
        cid = w.create_conversation('retired-routing','Old advertising')['id']
        native = w._conversation_app()
        # Reconstruct an admitted legacy request through the original module ports.
        native.conversations.store.append('local-conversations',cid,'message',0,'Prepare YouTube placements.',NOW)
        configured = w._conversation_app(with_model=True,model_config=w.models.selected(1))
        row = configured.actions.admit('local-conversations',cid,'old-followup',1,
            'Which placements should we use?',False,w.action_context(cid,1))
        run = configured.actions.reconcile('local-conversations',row)
        before = configured.tasks.inspect('local-conversations',run)
        reopened = self.workspace(new_work_contract=LEGACY_COMPANY_CONTRACT,gateway_factory=lambda:model)
        self.assertTrue(reopened.conversation(cid)['retired_advertising'])
        reopened.recover_actions()
        reopened.advance_preparations()
        self.assertEqual(model.routing_requests,[])
        self.assertEqual(configured.tasks.inspect('local-conversations',run),before)
        worker = reopened._conversation_app(with_model=True,model_config=ModelConfig(**row['model_config'])).worker
        self.assertFalse(worker.tick('local-conversations',run_id=run))
        self.assertEqual(configured.tasks.inspect('local-conversations',run),before)
        code = """
import json,sys
from acquisition.bootstrap import build_workspace
from test_conversation_actions import ActionGateway
model=ActionGateway()
w=build_workspace(sys.argv[1],real_clock=lambda:1794528000.,new_work_contract='legacy-fixed-product/v1',gateway_factory=lambda:model)
w.recover_actions()
w.advance_preparations()
assert model.routing_requests == []
print(json.dumps(w._conversation_app().tasks.inspect('local-conversations',sys.argv[2])))
"""
        result = subprocess.run([sys.executable,'-c',code,str(self.root),run],
            env={**os.environ,'PYTHONPATH':'src:tests'},capture_output=True,text=True,check=True)
        self.assertEqual(json.loads(result.stdout),before)
        # A normal conversation sharing this store must continue normally.
        direct = reopened.create_conversation('ordinary-routing','Direct work')['id']
        reopened.message_conversation(direct,'direct-message',0,FIXTURE_MESSAGE)
        # A foreign advertising record with the same public ID cannot fence work.
        with native.conversations.store.database.transaction() as db:
            db.execute("INSERT INTO conversations(organization,id,request_id,title,revision,created_at,product_contract) VALUES(?,?,?,?,?,?,?)",
                ('foreign',direct,'foreign-action','Foreign',0,NOW,LEGACY_COMPANY_CONTRACT))
            db.execute('INSERT INTO youtube_interactions VALUES(?,?,?,?,?,?)',
                ('foreign','foreign-profile',direct,1,'foreign-operation','{}'))
        reopened.route_followup(direct,'direct-followup',1,'Could you clarify the next step?',False)
        reopened.advance_actions()
        self.assertEqual(len(model.routing_requests),1)
        self.assertEqual(reopened.conversation(direct)['actions'][0]['status'],'succeeded')

    def test_saved_advertising_action_is_history_even_without_an_advertising_message(self):
        from test_conversation_actions import ActionGateway
        model=ActionGateway()
        w=self.workspace(new_work_contract=LEGACY_COMPANY_CONTRACT,gateway_factory=lambda:model)
        cid=w.create_conversation('legacy-ad-action','Legacy direct conversation')['id']
        w.message_conversation(cid,'message',0,FIXTURE_MESSAGE)
        self.assertFalse(w.conversation(cid)['retired_advertising'])
        app=w._conversation_app(with_model=True,model_config=w.models.selected(1))
        row=app.actions.admit('local-conversations',cid,'old-advertising',1,'Prepare Google ads.',False,w.action_context(cid,1))
        self.assertTrue(w.conversation(cid)['retired_advertising'])
        w.advance_actions()
        self.assertEqual(model.routing_requests,[])
        self.assertIsNone(app.tasks.find_run('local-conversations',row['run_request_id']))

    def test_retirement_after_claim_blocks_inference_reservation_without_a_provider_call(self):
        from test_conversation_actions import ActionGateway
        model=ActionGateway();model.action='clarify'
        w=self.workspace(new_work_contract=LEGACY_COMPANY_CONTRACT,gateway_factory=lambda:model)
        cid=w.create_conversation('late-retirement','Direct before retirement')['id']
        w.message_conversation(cid,'message',0,FIXTURE_MESSAGE)
        app=w._conversation_app(with_model=True,model_config=w.models.selected(1))
        row=app.actions.admit('local-conversations',cid,'queued',1,'Could you clarify this choice?',False,w.action_context(cid,1))
        run=app.actions.reconcile('local-conversations',row)
        claim=app.tasks.claim('local-conversations',NOW,180,run_id=run)
        self.assertIsNotNone(claim)
        with app.tasks.database.transaction() as db:
            db.execute('INSERT INTO youtube_interactions VALUES(?,?,?,?,?,?)',
                ('local-conversations','voice-comparison-demo-v1',cid,1,'late-original-operation','{}'))
        with self.assertRaisesRegex(ModelError,'retired_advertising_conversation'):
            app.worker.capabilities[claim.capability](claim)
        self.assertEqual(model.routing_requests,[])
        with app.tasks.database.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM model_calls').fetchone()[0],0)
            self.assertEqual(db.execute('SELECT sum(attempts) FROM tasks').fetchone()[0],1)

    def test_retired_fixture_owner_survives_execution_index_loss_and_process_restart(self):
        for missing_index in (False, True):
            with self.subTest(missing_index=missing_index):
                path=self.root/('missing.sqlite' if missing_index else 'indexed.sqlite')
                app=build(path,clock=lambda:NOW)
                cid=app.conversations.create('one','retired','Prepared direct work',product_contract=LEGACY_COMPANY_CONTRACT)['id']
                app.conversations.message('one',cid,'message',0,FIXTURE_MESSAGE)
                run=app.conversations.plan_fixture('one',cid,'queued-plan',1)
                with app.tasks.database.transaction() as db:
                    db.execute('INSERT INTO youtube_interactions VALUES(?,?,?,?,?,?)',
                        ('one','historical',cid,1,'old-advertising','{}'))
                    if missing_index:
                        db.execute('DELETE FROM execution_runs WHERE organization=? AND run_id=?',('one',run))
                before=app.tasks.inspect('one',run)
                code="""
import json,sys
from acquisition.bootstrap import build
app=build(sys.argv[1],clock=lambda:1794528000.)
assert not app.worker.tick('one',run_id=sys.argv[2]), 'Retired fixture task was claimed'
print(json.dumps(app.tasks.inspect('one',sys.argv[2])))
"""
                result=subprocess.run([sys.executable,'-c',code,str(path),run],
                    env={**os.environ,'PYTHONPATH':'src:tests'},capture_output=True,text=True)
                self.assertEqual(result.returncode,0,result.stderr)
                self.assertEqual(json.loads(result.stdout),before)
                # The same missing index does not classify ordinary direct work as advertising.
                direct=app.conversations.create('one','direct','Direct work',product_contract=LEGACY_COMPANY_CONTRACT)['id']
                app.conversations.message('one',direct,'message',0,FIXTURE_MESSAGE)
                direct_run=app.conversations.plan_fixture('one',direct,'direct-plan',1)
                with app.tasks.database.transaction() as db:
                    db.execute('DELETE FROM execution_runs WHERE organization=? AND run_id=?',('one',direct_run))
                reopened=build(path,clock=lambda:NOW)
                self.assertTrue(reopened.worker.tick('one',run_id=direct_run))
                self.assertEqual(reopened.tasks.inspect('one',direct_run)['run']['status'],'succeeded')

    def test_retirement_after_fixture_claim_blocks_result_commit(self):
        from acquisition.runtime import LeaseLost
        app=build(self.root/'claimed.sqlite',clock=lambda:NOW)
        cid=app.conversations.create('one','direct','Direct work',product_contract=LEGACY_COMPANY_CONTRACT)['id']
        app.conversations.message('one',cid,'message',0,FIXTURE_MESSAGE)
        run=app.conversations.plan_fixture('one',cid,'plan',1)
        claim=app.tasks.claim('one',NOW,180,run_id=run)
        outcome=app.worker.capabilities[claim.capability](claim)
        with app.tasks.database.transaction() as db:
            db.execute('INSERT INTO youtube_interactions VALUES(?,?,?,?,?,?)',
                ('one','historical',cid,1,'old-advertising','{}'))
            db.execute('DELETE FROM execution_runs WHERE organization=? AND run_id=?',('one',run))
        before=app.tasks.inspect('one',run)
        with self.assertRaisesRegex(LeaseLost,'read-only'):
            app.tasks.settle(claim,outcome,NOW)
        self.assertEqual(app.tasks.inspect('one',run),before)
        self.assertIsNone(app.conversations.view('one',cid)['current_plan']['result'])

    def retirement_session(self, key):
        from test_conversation_actions import ActionGateway
        w=build_workspace(self.root/key,real_clock=lambda:NOW,new_work_contract=LEGACY_COMPANY_CONTRACT,gateway_factory=ActionGateway)
        cid=w.create_conversation('chat','Direct campaign')['id']
        w.message_conversation(cid,'message',0,FIXTURE_MESSAGE)
        plan=w.plan_conversation_fixture(cid,'plan',1)['current_plan']['result']
        state=w.draft_conversation(cid,'draft',1,plan['id'])
        sid=state['session']['id']
        return w,cid,sid,state

    def retire_session(self, w, cid):
        app=w._conversation_app(with_model=True,model_config=w.models.selected(1))
        app.actions.admit('local-conversations',cid,'old-advertising',1,
            'Prepare Google ads.',False,w.action_context(cid,1))
        self.assertTrue(w.conversation(cid)['retired_advertising'])

    def test_retired_session_blocks_new_review_and_handoff_effects(self):
        from test_legacy_action_replay import durable_rows
        for action in ('approve','reject','handoff','refresh'):
            with self.subTest(action=action):
                w,cid,sid,state=self.retirement_session('new-'+action)
                subject=state['review']['subject']['id']
                approved=w.action(sid,'approve',{'request_id':'original-approval','subject_id':subject,'reason':'Reviewed exact fixture.'})
                self.retire_session(w,cid)
                app=w._app(w._session(sid))
                if action=='handoff':
                    with app.tasks.database.transaction() as db:
                        db.execute('DELETE FROM execution_runs WHERE organization=? AND run_id=?',
                            (w._session(sid)['organization'],w._session(sid)['run_id']))
                before=durable_rows(app)
                payload=({'approval_id':approved['review']['approval']['id']} if action=='handoff' else
                         {'subject_id':subject} if action=='refresh' else
                         {'subject_id':subject,'reason':'New decision.'})
                with self.assertRaisesRegex(Conflict,'read-only'):
                    w.action(sid,action,{'request_id':'new-'+action,**payload})
                self.assertEqual(durable_rows(app),before)
                # Calling the module port also cannot bypass the transaction guard.
                with self.assertRaisesRegex(Conflict,'read-only'):
                    app.reviews.store.handoff(w._session(sid)['organization'],w._session(sid)['case_id'],
                        approved['review']['approval']['id'],'local-operator','native-handoff')
                self.assertEqual(durable_rows(app),before)

    def test_retired_session_replays_committed_receipts_after_lost_completion(self):
        from test_legacy_action_replay import durable_rows
        w,cid,sid,state=self.retirement_session('receipt-replay')
        approval={'request_id':'approval','subject_id':state['review']['subject']['id'],'reason':'Reviewed exact fixture.'}
        approved=w.action(sid,'approve',approval)
        handoff={'request_id':'handoff','approval_id':approved['review']['approval']['id']}
        with patch.object(w.control_store,'complete_command',side_effect=OSError('lost completion')):
            with self.assertRaisesRegex(OSError,'lost completion'):
                w.action(sid,'handoff',handoff)
        accepted=w.view(sid)['review']['handoff']
        self.assertIsNotNone(accepted)
        self.retire_session(w,cid)
        app=w._app(w._session(sid));before=durable_rows(app)
        reopened=build_workspace(w.root,real_clock=lambda:NOW,new_work_contract=LEGACY_COMPANY_CONTRACT)
        self.assertTrue(reopened.action(sid,'approve',approval)['command_replayed'])
        replay=reopened.action(sid,'handoff',handoff)
        self.assertEqual(replay['review']['handoff'],accepted)
        self.assertTrue(reopened.action(sid,'handoff',handoff)['command_replayed'])
        self.assertEqual(durable_rows(app),before)
        self.assertEqual(reopened.artifact(sid,'mailing',state['review']['subject']['id']),
                         w.artifact(sid,'mailing',state['review']['subject']['id']))

    def test_new_workspace_has_no_finance_product_default(self):
        workspace = self.workspace()
        self.assertNotIn('iwoca', json.dumps(workspace.knowledge()).lower())
        self.assertEqual(workspace.knowledge()['company_context']['status'], 'source_required')
        conversation = workspace.create_conversation('new', 'New campaign')
        self.assertEqual(conversation['product_contract'], COMPANY_CONTEXT_CONTRACT)
        with self.assertRaises(CompanyContextRequired):
            workspace.create('implicit-fixed-product', 'fixture')
        self.assertEqual(workspace.listing()['sessions'], [])

    def test_new_conversation_cannot_admit_the_fixed_product_planner(self):
        workspace = self.workspace()
        conversation = workspace.create_conversation('new', 'My product')
        workspace.message_conversation(conversation['id'], 'message', 0,
            'Prepare a £600 postal response experiment for my scheduling software.')
        with self.assertRaises(CompanyContextRequired):
            workspace.plan_conversation_fixture(conversation['id'], 'plan', 1)
        with closing(sqlite3.connect(self.root / 'conversations.sqlite')) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM model_calls').fetchone()[0], 0)
            self.assertEqual(db.execute('SELECT count(*) FROM conversation_plans').fetchone()[0], 0)

    def test_saved_legacy_approval_and_create_replay_survive_current_defaults(self):
        legacy = self.workspace(new_work_contract=LEGACY_COMPANY_CONTRACT)
        original = legacy.create('existing', 'fixture')
        session = original['session']['id']
        subject = original['review']['subject']['id']
        approved = legacy.action(session, 'approve', {
            'request_id': 'approval', 'subject_id': subject,
            'reason': 'Reviewed the exact historical synthetic package.',
        })
        current = self.workspace()
        recovered = current.view(session)
        self.assertEqual(recovered['review']['subject'], approved['review']['subject'])
        self.assertEqual(recovered['review']['approval'], approved['review']['approval'])
        self.assertTrue(recovered['review']['approval_valid'])
        self.assertEqual(current.create('existing', 'fixture')['session']['id'], session)
        with self.assertRaises(CompanyContextRequired):
            current.create('different-new-request', 'fixture')

    def test_creation_replay_does_not_upgrade_a_legacy_conversation(self):
        legacy = self.workspace(new_work_contract=LEGACY_COMPANY_CONTRACT)
        original = legacy.create_conversation('existing', 'Saved conversation')
        current = self.workspace().create_conversation('existing', 'Saved conversation')
        self.assertEqual(current['id'], original['id'])
        self.assertEqual(current['product_contract'], LEGACY_COMPANY_CONTRACT)


    def downgrade_conversations_to_27(self, path):
        # Physical pre-migration layout, not a schema number on a current table.
        with closing(sqlite3.connect(path)) as db, db:
            db.execute('DROP TRIGGER conversation_company_contract_immutable')
            db.execute('DROP TRIGGER conversation_company_contract_no_replace')
            db.execute('ALTER TABLE conversations DROP COLUMN product_contract')
            db.execute('PRAGMA user_version=27')

    def test_schema27_migration_is_atomic_and_preserves_original_rows(self):
        path=self.root/'conversations.sqlite'
        app=build(path,clock=lambda:NOW)
        old=app.conversations.create('one','old','Historical')
        self.downgrade_conversations_to_27(path)
        with closing(sqlite3.connect(path)) as db:
            original=db.execute('SELECT * FROM conversations').fetchall()
        apply=Database._apply_migration
        def fail(db, script):
            apply(db,script)
            if 'user_version=28' in script:raise OSError('interrupted migration')
        with patch.object(Database,'_apply_migration',side_effect=fail):
            with self.assertRaises(OSError):Database(path)
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0],27)
            self.assertEqual(db.execute('SELECT * FROM conversations').fetchall(),original)
        Database(path)
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0],29)
            self.assertEqual(db.execute('SELECT organization,id,request_id,title,revision,created_at FROM conversations').fetchall(),original)
            self.assertEqual(db.execute('SELECT product_contract FROM conversations').fetchone()[0],LEGACY_COMPANY_CONTRACT)
        self.assertEqual(build(path).conversations.view('one',old['id'])['id'],old['id'])

    def test_contract_cannot_be_downgraded_by_update_or_replace(self):
        c=self.workspace().create_conversation('new','New company')
        path=self.root/'conversations.sqlite'
        with closing(sqlite3.connect(path)) as db:
            for replacement in (LEGACY_COMPANY_CONTRACT,None,'unsupported/v3'):
                with self.subTest(replacement=replacement):
                    # NULL must be rejected before OR REPLACE can apply the v1 default.
                    with self.assertRaises(sqlite3.IntegrityError):
                        db.execute('UPDATE OR REPLACE conversations SET product_contract=? WHERE id=?',(replacement,c['id']))
                    with self.assertRaises(sqlite3.IntegrityError):
                        db.execute("INSERT OR REPLACE INTO conversations SELECT organization,id,request_id,title,revision,created_at,? FROM conversations WHERE id=?",(replacement,c['id']))
        self.assertEqual(self.workspace().conversation(c['id'])['product_contract'],COMPANY_CONTEXT_CONTRACT)

    def test_native_planning_cannot_bypass_new_workspace_policy(self):
        w=self.workspace();c=w.create_conversation('new','New company')['id']
        w.message_conversation(c,'message',0,FIXTURE_MESSAGE)
        native=w._conversation_app()
        with self.assertRaises(CompanyContextRequired):
            native.conversations.plan_fixture('local-conversations',c,'bypass',1)
        with self.assertRaises(Conflict):
            w.route_followup(c,'route',1,'Prepare the campaign',False)
        self.assertIsNone(native.conversations.view('local-conversations',c)['current_plan'])

    def test_saved_provider_receipt_recovers_after_schema_upgrade_without_another_call(self):
        now=[NOW];model=PlannerModel();config=ModelConfig('test/model',max_calls=2,force_tool_choice=True)
        path=self.root/'conversations.sqlite'
        old=build(path,clock=lambda:now[0],gateway=model,model_config=config)
        c=old.conversations.create('local-conversations','old','Pinned old campaign')['id']
        old.conversations.message('local-conversations',c,'message',0,FIXTURE_MESSAGE)
        run=old.conversations.plan('local-conversations',c,'plan',1)
        claim=old.tasks.claim('local-conversations',now[0],60)
        output=old.worker.capabilities[CAPABILITY](claim)
        request=canonical(model.requests[0])
        with old.tasks.database.connect() as db:
            ledger=[tuple(r) for r in db.execute('SELECT request_hash,status,response FROM model_calls')]
            plan=db.execute('SELECT payload FROM conversation_plans').fetchone()[0]
        self.downgrade_conversations_to_27(path)
        now[0]+=61
        current=build_workspace(self.root,real_clock=lambda:now[0],gateway_factory=lambda:model)
        app=current._conversation_app(with_model=True,model_config=config)
        self.assertEqual(app.conversations.plan('local-conversations',c,'plan',1),run)
        app.worker.drain('local-conversations')
        self.assertEqual(app.tasks.inspect('local-conversations',run)['tasks'][0]['output'],output.data)
        self.assertEqual(len(model.requests),1)
        self.assertEqual(canonical(model.requests[0]),request)
        with app.tasks.database.connect() as db:
            self.assertEqual([tuple(r) for r in db.execute('SELECT request_hash,status,response FROM model_calls')],ledger)
            self.assertEqual(db.execute('SELECT payload FROM conversation_plans').fetchone()[0],plan)

    def test_current_company_intake_plans_with_its_own_sources(self):
        model=IntakeModel();w=self.workspace(gateway_factory=lambda:model)
        intake=build_intake(self.root/'conversations.sqlite',clock=lambda:NOW)
        company=intake.save_company('local-conversations','local-operator','company',CompanyDraft(
            company_name='Aster Consultancy',description='Operations advice supplied by the user.'))['snapshot']
        brief=intake.save_brief('local-conversations','local-operator','brief',CampaignBriefDraft(
            company['id'],1,objective='Find operations consulting clients',audience='UK retailers',
            country='UK',currency='GBP',budget_minor=5000,channels=('email',)))['snapshot']
        result=w.request_intake_plan('plan',brief['id'],1,True)
        self.assertEqual(result['plan']['status'],'succeeded',result)
        self.assertEqual(result['source']['company'],company)
        # The pinned intake/v1 system prompt retains its original negative example.
        self.assertNotIn('iwoca',model.requests[0]['messages'][1]['content'].lower())
        with intake.store.database.connect() as db:
            self.assertEqual(db.execute('SELECT product_contract FROM conversations').fetchone()[0],COMPANY_CONTEXT_CONTRACT)
            self.assertEqual(db.execute('SELECT count(*) FROM review_decisions').fetchone()[0],0)

    def test_fictional_profile_v2_is_a_distinct_unapproved_proposal(self):
        from datetime import datetime,timezone
        current=datetime(2026,11,27,12,tzinfo=timezone.utc).timestamp()
        app=build_profile_preparation(self.root/'fictional.sqlite','one','fielddesk',clock=lambda:current,profile_version='v2')
        proposal=app.prepare('one','proposal','fielddesk','v2',objective='response_experiment',budget_pence=5000,
            segments=('maintenance','installations'),country='UK',currency='GBP',channel='direct_mail',size=20,seed=42)
        self.assertNotIn('iwoca',canonical(proposal).lower())
        self.assertEqual(proposal['plan']['profile']['version'],'v2')
        with app.proposals.database.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM review_decisions').fetchone()[0],0)


    def test_new_sequence_prepares_current_fielddesk_and_recovers_its_version(self):
        from datetime import datetime,timezone
        current=datetime(2026,11,27,12,tzinfo=timezone.utc).timestamp()
        w=build_workspace(self.root,real_clock=lambda:current)
        c=w.create_conversation('demo','Fictional sequence')['id']
        view=w.message_conversation(c,'message',0,
            'Prepare a £60 Fielddesk email, human call and followup sequence using the primary CRM.')
        journey=w.sequence_journeys.store.get('local-conversations',view['sequence_journeys'][0]['id'])
        self.assertEqual(journey['inputs']['interpretation']['outcome'],'sequence',journey)
        self.assertEqual([p['key'] for p in journey['inputs']['catalogue']['profiles']],['fielddesk'])
        self.assertEqual(journey['inputs']['catalogue']['profiles'][0]['profile_version'],'v2')
        for _ in range(15):
            w.sequence_journeys.advance('local-conversations',journey['id'])
            row=w.sequence_journeys.store.get('local-conversations',journey['id'])
            if row['status'] in {'ready','blocked'}:break
        self.assertEqual(row['status'],'ready',row)
        reopened=build_workspace(self.root,real_clock=lambda:current)
        saved=reopened.sequence_journeys.view('local-conversations',journey['id'])
        self.assertEqual(saved['status'],'ready',saved)
        self.assertEqual(reopened.sequence_journeys.store.get('local-conversations',journey['id'])['inputs'],journey['inputs'])


    def test_legacy_catalogue_substitution_rolls_back_the_new_message(self):
        from acquisition.bootstrap import build_sequence_journeys
        w=self.workspace();c=w.create_conversation('new','New campaign')['id']
        legacy=build_sequence_journeys(self.root/'conversations.sqlite',lambda:NOW)
        with self.assertRaisesRegex(Conflict,'current fictional catalogue'):
            legacy.send('local-conversations',c,'bypass',0,
                'Prepare a £60 iwoca email and human call sequence using primary CRM.')
        self.assertEqual(w.conversation(c)['revision'],0)
        with legacy.store.database.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM sequence_journeys').fetchone()[0],0)
            self.assertEqual(db.execute('SELECT count(*) FROM model_calls').fetchone()[0],0)

    def test_unknown_provider_result_is_not_repeated_after_upgrade(self):
        now=[NOW];model=PlannerModel();config=ModelConfig('test/model',max_calls=2,force_tool_choice=True)
        calls=[]
        def uncertain(request):
            calls.append(request)
            raise ModelError('provider_outcome_unknown')
        model.complete=uncertain
        path=self.root/'conversations.sqlite'
        app=build(path,clock=lambda:now[0],gateway=model,model_config=config)
        c=app.conversations.create('local-conversations','old','Old uncertain request')['id']
        app.conversations.message('local-conversations',c,'message',0,FIXTURE_MESSAGE)
        run=app.conversations.plan('local-conversations',c,'plan',1)
        app.worker.drain('local-conversations',run_id=run)
        self.assertEqual(len(calls),1)
        self.downgrade_conversations_to_27(path)
        now[0]+=1000
        current=build_workspace(self.root,real_clock=lambda:now[0],gateway_factory=lambda:model)
        recovered=current._conversation_app(with_model=True,model_config=config)
        self.assertEqual(recovered.conversations.plan('local-conversations',c,'plan',1),run)
        recovered.worker.drain('local-conversations',run_id=run)
        self.assertEqual(len(calls),1)
        self.assertIsNone(recovered.conversations.view('local-conversations',c)['current_plan']['result'])


    def test_cli_defaults_to_fictional_proposal_and_requires_legacy_creation_opt_in(self):
        path=self.root/'cli.sqlite'
        program="""
import acquisition.bootstrap as b
from acquisition.entrypoints.cli import main
from unittest.mock import patch
original=b.build_profile_preparation
with patch.object(b,'build_profile_preparation',side_effect=lambda *a,**kw:original(*a,clock=lambda:1795780800.,**kw)):
 main()
"""
        env=dict(os.environ,PYTHONPATH=str(Path('src').resolve()),OPENROUTER_API_KEY='offline-must-not-call')
        def cli(*args):
            return subprocess.run([sys.executable,'-c',program,'--db',str(path),*args],
                capture_output=True,text=True,env=env,timeout=30)
        rejected=cli('create')
        self.assertEqual(rejected.returncode,2,rejected.stderr)
        self.assertIn('legacy-product-contract',rejected.stderr)
        self.assertFalse(path.exists())
        first=cli('demo','--size','20')
        self.assertEqual(first.returncode,0,first.stderr)
        result=json.loads(first.stdout)
        self.assertEqual(result['contract'],COMPANY_CONTEXT_CONTRACT)
        self.assertEqual(result['proposal']['approval'],'not_granted')
        again=cli('demo','--size','20')
        self.assertEqual(again.returncode,0,again.stderr)
        self.assertEqual(json.loads(again.stdout)['proposal']['draft_id'],result['proposal']['draft_id'])
        with closing(sqlite3.connect(path)) as db:
            for table in ('runs','model_calls','review_decisions','simulated_agency_jobs'):
                self.assertEqual(db.execute('SELECT count(*) FROM '+table).fetchone()[0],0)


    def test_crm_mapping_change_cannot_renew_legacy_recipient_evidence(self):
        from dataclasses import asdict
        from acquisition.audiences import contact_snapshot_from
        from acquisition.bootstrap import build_contact_directory
        from acquisition.adapters.recipient_fixtures import synthetic_recipient_evidence
        directory=build_contact_directory(self.root/'old.sqlite','one','fielddesk',lambda:NOW)
        original=directory.source.read('one','fielddesk-crm-a',1)
        remapped=contact_snapshot_from(json.loads(canonical(asdict(original)).replace('mapping-v1','mapping-v2')))
        # The mapping label is not an authored product/context version selector.
        first=next(synthetic_recipient_evidence(original))
        second=next(synthetic_recipient_evidence(remapped))
        self.assertEqual((first.observed_at,first.expires_at),(second.observed_at,second.expires_at))


if __name__ == '__main__':
    unittest.main()
