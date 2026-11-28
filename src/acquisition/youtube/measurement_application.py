"""One private command path for the local fake-provider measurement rehearsal."""
from json import loads
from acquisition.contracts import canonical, digest
from .domain import fields, text, identity
from .measurement import measurement_check
from .measurement_ports import DemoTaskProvider, DemoOutputVerifier, YouTubeMeasurementStore


FAKE_DEMO_PROVIDER = {'mode': 'fake', 'provider': 'local-demo-task/v1', 'account': 'local-rehearsal'}


class YouTubeMeasurement:
    def __init__(self, store: YouTubeMeasurementStore, scope, actor,
                 provider: DemoTaskProvider, verifier: DemoOutputVerifier):
        self.store, self.scope, self.actor = store, scope, actor
        self.provider, self.verifier = provider, verifier
        self.provider_identity()

    def provider_identity(self):
        descriptor = self.provider.descriptor()
        measurement_check(descriptor == FAKE_DEMO_PROVIDER, 'live_measurement_provider_not_installed')
        return loads(canonical(descriptor))

    def create_link(self, command):
        return self.store.create_link(self.scope, self.actor, loads(canonical(command)))

    def revoke_link(self, command):
        return self.store.revoke_link(self.scope, self.actor, loads(canonical(command)))

    def arrive(self, command):
        return self.store.arrive(self.scope, self.actor, loads(canonical(command)))

    def read(self, kind, object_id):
        identity(object_id)
        return self.store.read(self.scope, self.actor, kind, object_id)

    def request_sample(self, command):
        fields(command, {'request_id', 'assignment_id', 'text'})
        # Exact input bytes are hashed; private input text is not placed in the journal.
        text(command['text'], 1000)
        descriptor = self.provider_identity()
        job, dispatch = self.store.reserve(self.scope, self.actor,
            {'request_id': command['request_id'], 'assignment_id': command['assignment_id'],
             'input_sha256': digest({'task_version': 'generated-voice-sample/v1', 'text': command['text']})}, descriptor)
        if dispatch:
            frozen = self.store.before_dispatch(self.scope, self.actor, job['id'])
            measurement_check(self.provider_identity() == frozen['provider'], 'measurement_provider_changed')
            try:
                response = self.provider.submit(loads(canonical(frozen)), command['text'])
            except Exception:
                response = self.unknown(frozen)
            self.record(frozen, response)
        return self.read('job', job['id'])

    @staticmethod
    def unknown(job):
        return {'job_id': job['id'], 'receipt_id': 'uncertain-' + job['id'], 'status': 'unknown',
                'occurred_at_ms': job['requested_at_ms'], 'content': None}

    def record(self, job, response):
        # Only this provider-facing application path supplies output attestations.
        fields(response, {'job_id', 'receipt_id', 'status', 'occurred_at_ms', 'content'})
        output = None
        if response['status'] == 'succeeded':
            try:
                output = self.verifier.verify(response['content'])
            except (ValueError, TypeError):
                pass
        return self.store.observe(self.scope, self.actor, job['id'], response, output)

    def reconcile(self, job_id):
        # Read authorization precedes even a provider observation. Never resubmit.
        job = self.read('job', job_id)
        frozen = self.store.observation_job(self.scope, self.actor, job_id)
        measurement_check(job['dispatch_recorded'], 'measurement_dispatch_unrecorded')
        measurement_check(self.provider_identity() == job['provider'], 'measurement_provider_changed')
        try:
            response = self.provider.observe(loads(canonical(frozen)))
        except Exception:
            response = self.unknown(frozen)
        self.record(frozen, response)
        return self.read('job', job_id)

    def snapshot(self, command):
        return self.store.snapshot(self.scope, self.actor, loads(canonical(command)))
