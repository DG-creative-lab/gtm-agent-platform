"""Explicit bounded generation and original-request continuation. Reads never dispatch."""
from dataclasses import replace
from acquisition.campaigns import GENERATION_CAPABILITY,IntakeEmailGenerationRequest,IntakeEmailGenerationStore
from acquisition.creative import proposed_content,frozen_intake_screen,generated_batch
from acquisition.contracts import Conflict
from acquisition.reasoning import Inference,CallScope,ModelConfig
from acquisition.runtime import Outcome,Worker

class IntakeEmailGeneration:
    def __init__(self,store: IntakeEmailGenerationStore,tasks,calls,gateway,config,clock):
        self.store,self.tasks,self.calls,self.gateway,self.config,self.clock=store,tasks,calls,gateway,config,clock
    def not_admitted(self,organization,key):return self.store.not_admitted(organization,key)
    def request(self,organization,actor,key):return self.store.status(organization,actor,key)
    def stop(self,organization,actor,key):
        return self.store.stop(organization,actor,key)
    def generate(self,organization,actor,key,request):
        if type(request) is not IntakeEmailGenerationRequest:raise ValueError('Use explicit generation consent')
        if self.config is None or self.gateway is None:raise Conflict('Connect an explicitly selected model before generation')
        config=replace(self.config,max_calls=2,force_tool_choice=True)
        self.store.admit(organization,actor,key,request,config)
        return self.resume(organization,actor,key)
    def resume(self,organization,actor,key):
        status=self.request(organization,actor,key)
        if status['status'] in {'completed','failed','cancelled'}:return status
        stage=self.store.original(organization,key)
        if status['status']!='ready_to_publish':
            if self.gateway is None:raise Conflict('Restore the original model connection before continuing')
            config=ModelConfig(**stage['inputs']['model_config'])
            inference=Inference(self.gateway,self.calls,config,self.clock)
            def execute(claim):
                source=self.store.source(claim);base=source['base']
                scope=CallScope(claim.organization,claim.run_id,claim.task_id,claim.token)
                contract=source['prompt_contract']
                proposal=inference.call(scope,stage['id']+':proposal',contract['proposal']['messages'],contract['proposal']['tools'])
                content=proposed_content(base,proposal)
                screen=inference.call(scope,stage['id']+':screen',frozen_intake_screen(content,contract),[contract['screen_tool']])
                batch=generated_batch(base,proposal,screen,config.payload(),contract)
                self.store.source(claim)
                return Outcome('succeeded',{'batch_id':batch['id']})
            Worker(self.tasks,{GENERATION_CAPABILITY:execute},self.clock,lease_seconds=180,
                eligible=lambda cap,inputs:cap==GENERATION_CAPABILITY).tick(organization,run_id=stage['run_id'])
        if self.request(organization,actor,key)['status']=='ready_to_publish':self.store.publish(organization,key)
        return self.request(organization,actor,key)
