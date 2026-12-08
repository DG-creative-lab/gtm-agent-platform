"""Native intake admission plus the existing runtime and inference journals. No new schema."""
from dataclasses import asdict
from datetime import datetime,timezone
import json
from acquisition.campaigns import GENERATION_CAPABILITY,generation_request_from,intake_identity
from acquisition.contracts import canonical,digest,Conflict,NotFound
from acquisition.creative import generated_batch,generation_messages,proposed_content,screen_messages,frozen_intake_screen,INTAKE_GENERATE,INTAKE_GENERATION_SCREEN
from acquisition.reasoning import Inference,ModelConfig
from acquisition.runtime import TaskSpec
from .actors import require_actor
from .tasks import insert_run,scoped_run,event
from .intake_email import email_key

KIND='intake_email_generation/v3'
def generation_key(org,key):return 'intake-generation:'+digest({'organization':org,'request':key})
def generation_slot(fingerprint):return 'intake-generation-context:'+fingerprint

def pending_stop_key(org, actor, key):
    return generation_key(org,key)+':stop:'+digest(actor)

def require_request_actor(stage, actor):
    if stage['inputs']['actor'] != actor:
        raise Conflict('Use the original generation operator')


def original_generation(db,org,key):
    row=db.execute('SELECT inputs,receipt FROM intake_requests WHERE organization=? AND request_id=?',(org,generation_key(org,key))).fetchone()
    if row is None:raise NotFound('Original email generation not found in this organization')
    stage=json.loads(row['receipt'])
    if (stage['organization']!=org or stage['request_id']!=key or stage['kind']!=KIND
        or stage['id']!='intake_generation_'+digest({k:v for k,v in stage.items() if k!='id'})
        or canonical(stage['inputs'])!=row['inputs'] or stage['source_id']!=digest({'inputs':stage['inputs'],'base':stage['base'],'prompt_contract':stage['prompt_contract']})):raise Conflict('Generation admission integrity failed')
    slot=db.execute('SELECT inputs,receipt FROM intake_requests WHERE organization=? AND request_id=?',
        (org,generation_slot(stage['base']['binding']['context_fingerprint']))).fetchone()
    if slot is None or tuple(slot)!=tuple(row):raise Conflict('Original generation context reservation differs')
    run=scoped_run(db,org,stage['run_id'])
    specs=[TaskSpec(GENERATION_CAPABILITY,{'workflow_version':KIND,'request_id':key,'admission_id':stage['source_id']},2)]
    tasks=db.execute('SELECT capability,inputs,max_attempts FROM tasks WHERE run_id=? ORDER BY position',(run['id'],)).fetchall()
    if (run['request_id']!=generation_key(org,key) or run['request_hash']!=digest([asdict(s) for s in specs])
        or len(tasks)!=1 or tuple(tasks[0])!=(specs[0].capability,canonical(specs[0].inputs),2)):
        raise Conflict('Generation differs from its admitted native task plan')
    return stage

def require_generation(db,org,run_id,inputs,now):
    # Shared by worker admission, both paid reservations and publication.
    from .intake_email import SqliteIntakeEmails
    stage=original_generation(db,org,inputs['request_id'])
    if stage['run_id']!=run_id or inputs.get('admission_id')!=stage['source_id']:
        raise Conflict('Generation task does not own this source')
    if db.execute('SELECT 1 FROM intake_requests WHERE organization=? AND request_id=?',
        (org,generation_key(org,inputs['request_id'])+':stop')).fetchone():raise Conflict('Original generation was stopped')
    actor=require_actor(db,org,stage['inputs']['actor'],'operator')
    if actor['generation']!=stage['actor_generation']:raise Conflict('Generation operator authority changed')
    base=stage['base'];binding=base['binding']
    p=SqliteIntakeEmails.eligibility(db,org,binding['context_request_id'],now)
    if (p['blockers'] or p['context_fingerprint']!=binding['context_fingerprint']
        or not binding['prepared_at']<=now<binding['expires_at']):
        raise Conflict('Generation source review changed, expired or is unavailable')
    pack=base['content']['context']['product_facts']
    today=datetime.fromtimestamp(now,timezone.utc).date().isoformat()
    if not pack['checked_on']<=today<=pack['review_by']:raise Conflict('Generation evidence review expired')
    return stage

def require_generation_call(db,org,run_id,inputs,key,request_hash,now):
    stage=require_generation(db,org,run_id,inputs,now)
    config=ModelConfig(**stage['inputs']['model_config'])
    inference=Inference(None,None,config,lambda:now)
    if key==stage['id']+':proposal':
        envelope=stage['prompt_contract']['proposal']
        messages=envelope['messages'];tool=envelope['tools'][0]
    elif key==stage['id']+':screen':
        row=db.execute("SELECT status,response FROM model_calls WHERE organization=? AND run_id=? AND call_key=?",
            (org,run_id,stage['id']+':proposal')).fetchone()
        if row is None or row['status']!='recorded':raise Conflict('Screen requires the recorded original proposal')
        messages=frozen_intake_screen(proposed_content(stage['base'],json.loads(row['response'])),stage['prompt_contract']);tool=stage['prompt_contract']['screen_tool']
    else:raise Conflict('Generation permits only its original proposal and screen requests')
    if request_hash!=digest(inference.prepare_request(messages,[tool])):
        raise Conflict('Inference differs from the frozen generation prompt, model or limits')
    return stage

class SqliteIntakeGeneration:
    def __init__(self,emails,clock):self.emails,self.database,self.clock=emails,emails.database,clock
    def not_admitted(self,org,key):
        intake_identity(key)
        if self.emails.read_only or self.database.inspection_only:return False
        with self.database.connect() as db:
            try:self.emails.writable(db)
            except Conflict:return False
            return db.execute('SELECT 1 FROM intake_requests WHERE organization=? AND request_id=?',
                (org,generation_key(org,key))).fetchone() is None
    def original(self,org,key):
        with self.database.connect() as db:return original_generation(db,org,key)
    def admit(self,org,actor,key,request,config):
        for v in (org,actor,key):intake_identity(v)
        if config.max_calls!=2 or not config.force_tool_choice:raise ValueError('Generation requires the bounded two-call tool contract')
        inputs={'actor':actor,'request':asdict(request),'model_config':config.payload()}
        with self.database.transaction() as db:
            self.emails.writable(db)
            old=db.execute('SELECT 1 FROM intake_requests WHERE organization=? AND request_id=?',(org,generation_key(org,key))).fetchone()
            if old:
                stage=original_generation(db,org,key)
                if canonical(stage['inputs'])!=canonical(inputs):raise Conflict('Generation request binds different exact inputs or model settings')
                return stage
            # Historical pre-admission markers retain their original scope.
            if db.execute('SELECT 1 FROM intake_requests WHERE organization=? AND request_id IN (?,?)',
                (org,generation_key(org,key)+':stop',pending_stop_key(org,actor,key))).fetchone():
                raise Conflict('This generation request was stopped before admission')
            authority=require_actor(db,org,actor,'operator');now=self.clock()
            p=self.emails.eligibility(db,org,request.context_request_id,now)
            if db.execute('SELECT 1 FROM intake_requests WHERE organization=? AND request_id=?',
                (org,generation_slot(p['context_fingerprint']))).fetchone():
                raise Conflict('This reviewed context has an original generation. Resume that request; a new key cannot repeat it')
            if db.execute('SELECT 1 FROM intake_requests WHERE organization=? AND request_id=?',(org,email_key(org,key))).fetchone():
                raise Conflict('This request identity already owns an email preparation')
            base=self.emails.build(org,actor,key,request,p,now)
            envelope=Inference(None,None,config,self.clock).prepare_request(generation_messages(base),[INTAKE_GENERATE])
            contract={'schema':'intake-email-generation-prompts/v3','proposal':envelope,
                'screen_system':screen_messages(base['content'])[0],'screen_tool':INTAKE_GENERATION_SCREEN}
            source_id=digest({'inputs':inputs,'base':base,'prompt_contract':contract})
            task_inputs={'workflow_version':KIND,'request_id':key,'admission_id':source_id}
            run_id=insert_run(db,org,generation_key(org,key),[TaskSpec(GENERATION_CAPABILITY,task_inputs,2)],now)
            stage={'kind':KIND,'organization':org,'request_id':key,'source_id':source_id,'inputs':inputs,
                'base':base,'run_id':run_id,'actor_generation':authority['generation'],'prompt_contract':contract}
            stage|={'id':'intake_generation_'+digest(stage)}
            for identity in (generation_key(org,key),generation_slot(p['context_fingerprint'])):
                db.execute('INSERT INTO intake_requests VALUES(?,?,?,?)',(org,identity,canonical(inputs),canonical(stage)))
            self.emails.writable(db);require_generation(db,org,run_id,task_inputs,self.clock())
            return json.loads(canonical(stage))
    def source(self,claim):
        with self.database.connect() as db:
            self.emails.writable(db)
            stage=require_generation(db,claim.organization,claim.run_id,claim.inputs,self.clock())
            self.validate_base(db,claim.organization,stage)
            return stage
    def validate_base(self,db,org,stage):
        key=stage['request_id'];base=stage['base'];request=generation_request_from(stage['inputs']['request'])
        p=self.emails.eligibility(db,org,request.context_request_id,base['binding']['prepared_at'],historical=True)
        expected=self.emails.build(org,stage['inputs']['actor'],key,request,p,base['binding']['prepared_at'])
        if canonical(expected)!=canonical(base):raise Conflict('Generation frozen source differs from native intake')
        return base
    def reconstructed(self,db,org,key):
        stage=original_generation(db,org,key);base=self.validate_base(db,org,stage)
        config=ModelConfig(**stage['inputs']['model_config']);inference=Inference(None,None,config,self.clock)
        receipts=[]
        messages=stage['prompt_contract']['proposal']['messages']
        for suffix,tool in (('proposal',stage['prompt_contract']['proposal']['tools'][0]),('screen',stage['prompt_contract']['screen_tool'])):
            row=db.execute('SELECT * FROM model_calls WHERE organization=? AND run_id=? AND call_key=?',
                (org,stage['run_id'],stage['id']+':'+suffix)).fetchone()
            if row is None or row['status']!='recorded' or row['request_hash']!=digest(inference.prepare_request(messages,[tool])):
                raise Conflict('Generation requires exact recorded inference receipts')
            receipts.append(json.loads(row['response']))
            if suffix=='proposal':messages=frozen_intake_screen(proposed_content(base,receipts[0]),stage['prompt_contract'])
        batch=generated_batch(base,*receipts,config.payload(),stage['prompt_contract'])
        task=db.execute('SELECT status,output FROM tasks WHERE run_id=?',(stage['run_id'],)).fetchone()
        if task['status']!='succeeded' or json.loads(task['output'])!={'batch_id':batch['id']}:
            raise Conflict('Generation has no matching successfully settled task result')
        return batch
    def publish(self,org,key):
        with self.database.transaction() as db:
            self.emails.writable(db);stage=original_generation(db,org,key)
            inputs={'request_id':key,'admission_id':stage['source_id']}
            require_generation(db,org,stage['run_id'],inputs,self.clock())
            batch=self.reconstructed(db,org,key)
            identity=email_key(org,key)
            old=db.execute('SELECT inputs,receipt FROM intake_requests WHERE organization=? AND request_id=?',(org,identity)).fetchone()
            command=canonical({'kind':KIND,'actor':stage['inputs']['actor'],'generation_id':stage['id']})
            if old:
                if tuple(old)!=(command,canonical(batch)):raise Conflict('Generated email publication differs')
            else:db.execute('INSERT INTO intake_requests VALUES(?,?,?,?)',(org,identity,command,canonical(batch)))
            self.emails.writable(db);require_generation(db,org,stage['run_id'],inputs,self.clock())
            return batch
    def stop(self,org,actor,key):
        for v in (org,actor,key):intake_identity(v)
        with self.database.transaction() as db:
            self.emails.writable(db)
            require_actor(db,org,actor,'operator')
            try:stage=original_generation(db,org,key)
            except NotFound:
                # A stop racing the initial POST must also fence its later admission.
                value=canonical({'request_id':key,'status':'cancelled_before_admission','authority':'none'})
                db.execute('INSERT OR IGNORE INTO intake_requests VALUES(?,?,?,?)',(org,pending_stop_key(org,actor,key),value,value))
                identity=db.execute('SELECT id FROM application_store_identity WHERE singleton=1').fetchone()
                if identity is None:raise Conflict('Original application store identity is unavailable')
                return json.loads(value)|{'store_id':identity[0]}
            require_request_actor(stage,actor)
            published=db.execute('SELECT 1 FROM intake_requests WHERE organization=? AND request_id=?',(org,email_key(org,key))).fetchone()
            if not published:
                identity=generation_key(org,key)+':stop';value=canonical({'generation_id':stage['id'],'request_id':key,'authority':'none'})
                db.execute('INSERT OR IGNORE INTO intake_requests VALUES(?,?,?,?)',(org,identity,value,value))
                run=scoped_run(db,org,stage['run_id'])
                if run['status'] not in {'succeeded','failed','cancelled'}:
                    db.execute("UPDATE runs SET status='cancelled' WHERE id=?",(stage['run_id'],))
                    db.execute("UPDATE tasks SET status='cancelled',token=NULL,lease_until=NULL WHERE run_id=? AND status IN ('queued','running','waiting')",(stage['run_id'],))
                    event(db,stage['run_id'],None,'run_cancelled',{},self.clock())
        return self.status(org,actor,key)
    def status(self,org,actor,key):
        for value in (org,actor,key):intake_identity(value)
        with self.database.connect() as db:
            stage=original_generation(db,org,key)
            require_request_actor(stage,actor)
            run=scoped_run(db,org,stage['run_id'])
            published=db.execute('SELECT 1 FROM intake_requests WHERE organization=? AND request_id=?',(org,email_key(org,key))).fetchone()
            stopped=db.execute('SELECT 1 FROM intake_requests WHERE organization=? AND request_id=?',(org,generation_key(org,key)+':stop')).fetchone()
            calls=[{'status':r['status'],'error':r['error']} for r in db.execute(
                'SELECT status,error FROM model_calls WHERE organization=? AND run_id=? ORDER BY call_key',(org,stage['run_id']))]
            return {'request_id':key,'store_id':stage['base']['binding']['store_id'],'context_fingerprint':stage['base']['binding']['context_fingerprint'],
                'request':stage['inputs']['request'],'model_config':stage['inputs']['model_config'],'run_id':stage['run_id'],
                'status':'completed' if published else 'cancelled' if stopped else 'ready_to_publish' if run['status']=='succeeded' else run['status'],
                'calls':calls,'authority':'none','approval':'not_granted'}
