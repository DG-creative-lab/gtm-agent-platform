"""Intake commands bound to one server-resolved organization and actor."""

from acquisition.campaigns import (
    CampaignBriefDraft, CampaignIntake, PreparationReview, generation_request_from,
    grounding_request_from, intake_identity,
)
from acquisition.conversations import intake_readiness
from acquisition.contracts import Conflict, NotFound, canonical
from acquisition.creative import CompanyDraft, CompanyClaimDraft
from acquisition.reasoning import ModelConfig


def fields(value, allowed):
    if type(value) is not dict or set(value) - allowed:
        raise ValueError('Use only the declared intake fields')
    return value


def array(value):
    if type(value) is not list:
        raise ValueError('Use a JSON array for intake collections')
    return tuple(value)


class WorkspaceIntake:
    def __init__(self, intake: CampaignIntake, *, organization, actor, initialize_email_roles=None):
        intake_identity(organization)
        intake_identity(actor)
        self.intake = intake
        self.organization, self.actor = organization, actor
        self._initialize_email_roles = initialize_email_roles

    def _prepare_roles(self):
        if self._initialize_email_roles is not None:
            self._initialize_email_roles()

    def store_identity(self):
        return self.intake.store_identity()

    def preparation_preview(self, identity, revision):
        return self.intake.preparation.preview(self.organization, identity, revision)

    def preparation_history(self, identity):
        return {'items':self.intake.preparation.history(self.organization, identity)}

    def preparation_request(self, request_id):
        return self.intake.preparation.request(self.organization, request_id)

    def preparation_not_committed(self, request_id):
        return self.intake.preparation.not_committed(self.organization, request_id)

    def confirm_preparation(self, payload):
        expected = {'request_id','brief_id','brief_revision','preview_id','expected_context_revision',
                    'selected_claim_ids','include_description','include_cta','review_days','review_note','issues','confirmed'}
        if type(payload) is not dict or set(payload) != expected:
            raise ValueError('Use exact preparation review fields')
        value = {k:v for k,v in payload.items() if k != 'request_id'}
        value['selected_claim_ids'] = array(value['selected_claim_ids'])
        value['issues'] = array(value['issues'])
        return self.intake.preparation.confirm(self.organization,self.actor,payload['request_id'],
                                               PreparationReview(**value))

    def preparation_eligibility(self, request_id):
        return self.intake.grounded.preview(self.organization, request_id)

    def grounded_request(self, request_id):
        return self.intake.grounded.request(self.organization, request_id)

    def grounded_not_committed(self, request_id):
        return self.intake.grounded.not_committed(self.organization, request_id)

    def prepare_grounded(self, payload):
        expected = {'request_id', 'context_request_id', 'preview_id', 'evidence', 'confirmed_synthetic_preparation'}
        if type(payload) is not dict or set(payload) != expected:
            raise ValueError('Use exact grounded preparation fields')
        evidence = payload['evidence']
        if (type(evidence) is not dict or set(evidence) != {'reference_ids', 'checked_on', 'review_days', 'note',
                'confirmed_official_sources', 'confirmed_exact_wording'} or type(evidence['reference_ids']) is not list):
            raise ValueError('Use an exact source evidence review')
        request = grounding_request_from({k:v for k,v in payload.items() if k != 'request_id'})
        return self.intake.grounded.prepare(self.organization, self.actor, payload['request_id'], request)

    def generate_email(self, payload, *, resume, model_intake):
        if type(payload) is not dict or 'request_id' not in payload:
            raise ValueError('Use an exact original generation request')
        key = payload['request_id']
        intake_identity(key)
        if resume:
            if set(payload) != {'request_id'}:
                raise ValueError('Resume the original request identity only')
            status = self.generation_request(key)
        else:
            inputs = {k: v for k, v in payload.items() if k != 'request_id'}
            request = generation_request_from(inputs)
            try:
                status = self.generation_request(key)
            except NotFound:
                status = None
            if status and canonical(status['request']) != canonical(inputs):
                raise Conflict('Original generation binds different exact source inputs')

        if status and status['status'] in {'completed', 'failed', 'cancelled'}:
            return status
        config = ModelConfig(**status['model_config']) if status else None
        can_publish = status is not None and status['status'] == 'ready_to_publish'
        store_id = status['store_id'] if status else self.store_identity()
        connected = model_intake(config, needs_gateway=not can_publish)
        if connected.store_identity() != store_id:
            raise Conflict('Restore the original workspace store before continuing generation')
        generation = connected.email_generation
        if status:
            return generation.resume(self.organization, self.actor, key)
        self._prepare_roles()
        return generation.generate(self.organization, self.actor, key, request)

    def generation_request(self,key):
        return self.intake.email_generation.request(self.organization,self.actor,key)

    def stop_generation(self,key):
        intake_identity(key)
        self._prepare_roles()
        return self.intake.email_generation.stop(self.organization,self.actor,key)

    def generation_not_admitted(self,key):
        return self.intake.email_generation.not_admitted(self.organization,key)

    def email_eligibility(self, context_request):
        return self.intake.emails.preview(self.organization,context_request)

    def email_view(self, key):
        return self.intake.email_reviews.view(self.organization,key)

    def email_receipt(self, operation, key):
        return self.intake.email_reviews.receipt(self.organization,self.actor,operation,key)

    def email_download(self, key, subject_id):
        return self.intake.email_reviews.download(self.organization,self.actor,key,subject_id)

    def email_command(self, operation, payload):
        if type(payload) is not dict:raise ValueError('Use an exact email command')
        expected = {
            'prepare':{'request_id','context_request_id','preview_id','evidence','confirmed_synthetic_preparation'},
            'decision':{'request_id','preparation_request_id','subject_id','decision','reason','ttl_seconds'},
            'revoke':{'request_id','preparation_request_id','approval_id','reason'},
            'export':{'request_id','preparation_request_id','subject_id','approval_id'}}
        if operation not in expected or set(payload)!=expected[operation]:raise ValueError('Use exact email operation fields')
        if operation=='prepare':
            evidence=payload['evidence']
            if (type(evidence) is not dict or set(evidence)!={'reference_ids','checked_on','review_days','note','confirmed_official_sources','confirmed_exact_wording'}
                    or type(evidence['reference_ids']) is not list):raise ValueError('Use an exact email source review')
            request=grounding_request_from({k:v for k,v in payload.items() if k!='request_id'})
            self._prepare_roles()
            return self.intake.emails.prepare(self.organization,self.actor,payload['request_id'],request)
        data={k:v for k,v in payload.items() if k not in {'request_id','preparation_request_id'}}
        key,request_id=payload['request_id'],payload['preparation_request_id']
        if operation=='decision':return self.intake.email_reviews.decide(self.organization,self.actor,key,request_id,**data)
        if operation=='revoke':return self.intake.email_reviews.revoke(self.organization,self.actor,key,request_id,**data)
        return self.intake.email_reviews.export(self.organization,self.actor,key,request_id,**data)

    def email_not_committed(self, operation, key):
        if operation=='prepare':return self.intake.emails.not_committed(self.organization,key)
        mapped={'decision':'decision','revoke':'revocation','export':'export'}
        if operation not in mapped:return False
        return self.intake.email_reviews.not_committed(self.organization,self.actor,mapped[operation],key)

    def readiness(self, identity, revision):
        brief = self.intake.brief(self.organization, identity, revision)
        company = self.intake.company(self.organization, brief['draft']['company_id'], brief['draft']['company_revision'])
        return {'brief_id': identity, 'brief_revision': brief['revision'],
                'company_id': company['id'], 'company_revision': company['revision'],
                **intake_readiness({'company': company, 'brief': brief})}

    def listing(self, kind, after_id='', limit=50):
        listing = {'companies': self.intake.companies, 'briefs': self.intake.briefs}[kind]
        return {'items': listing(self.organization, after_id=after_id, limit=limit),
                'mode': 'LOCAL_OPERATOR_INTAKE' if self.organization == 'local-conversations' else 'GATEPLANE_TESTER_INTAKE',
                'hosted_authentication': False}

    def get(self, kind, identity, revision=None):
        get = {'companies': self.intake.company, 'briefs': self.intake.brief}[kind]
        return get(self.organization, identity, revision)

    def save(self, kind, payload):
        if (type(payload) is not dict
                or set(payload) != {'request_id', 'id', 'expected_revision', 'draft'}):
            raise ValueError('Use the exact intake save fields')
        value = payload['draft']
        if kind == 'companies':
            fields(value, {'company_name', 'website', 'product_name', 'description', 'claims',
                           'official_cta', 'cta_url', 'source_urls'})
            claims = []
            for claim in array(value.get('claims', [])):
                fields(claim, {'statement', 'qualification', 'source_urls'})
                if 'statement' not in claim:
                    raise ValueError('A claim needs a statement')
                claims.append(CompanyClaimDraft(**(claim | {'source_urls': array(claim.get('source_urls', []))})))
            draft = CompanyDraft(**(value | {'claims': tuple(claims),
                                            'source_urls': array(value.get('source_urls', []))}))
            return self.intake.save_company(self.organization, self.actor, payload['request_id'], draft,
                                            company_id=payload['id'], expected_revision=payload['expected_revision'])
        if kind != 'briefs':
            raise ValueError('Use a supported intake kind')
        fields(value, {'company_id', 'company_revision', 'objective', 'audience', 'country', 'currency',
                       'channels', 'budget_minor', 'max_candidates', 'constraints', 'contact_source'})
        if not {'company_id', 'company_revision'} <= set(value):
            raise ValueError('Select an exact saved company revision')
        if type(value.get('contact_source', 'unspecified')) is not str:
            raise ValueError('Select an intake contact source')
        draft = CampaignBriefDraft(**(value | {'channels': array(value.get('channels', [])),
                                              'constraints': array(value.get('constraints', []))}))
        return self.intake.save_brief(self.organization, self.actor, payload['request_id'], draft,
                                      brief_id=payload['id'], expected_revision=payload['expected_revision'])
