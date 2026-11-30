"""Private demo measurement; external rehearsal requires explicit owner admission."""
from json import loads
from acquisition.contracts import canonical, digest
from .domain import fields, text, identity
from .measurement import measurement_check
from .measurement_ports import DemoTaskProvider, ExternalDemoTaskProvider, DemoOutputVerifier, YouTubeMeasurementStore
from .demo_admission import demo_provider, demo_input_bytes


FAKE_DEMO_PROVIDER = {'mode': 'fake', 'provider': 'local-demo-task/v1', 'account': 'local-rehearsal'}


class YouTubeMeasurement:
    def __init__(self, store: YouTubeMeasurementStore, scope, actor,
                 provider: DemoTaskProvider | ExternalDemoTaskProvider, verifier: DemoOutputVerifier, *, external_rehearsal=False):
        self.store, self.scope, self.actor = store, scope, actor
        self.provider, self.verifier = provider, verifier
        self.external_rehearsal = external_rehearsal
        self.provider_identity()

    def provider_identity(self):
        descriptor = self.provider.descriptor()
        measurement_check(not self.external_rehearsal or descriptor != FAKE_DEMO_PROVIDER,
                          'demo_provider_unsupported')
        if descriptor != FAKE_DEMO_PROVIDER:
            measurement_check(self.external_rehearsal is True, 'live_measurement_provider_not_installed')
            demo_provider(descriptor)
        return loads(canonical(descriptor))

    def create_allowance(self, command):
        measurement_check(self.external_rehearsal is True, 'live_measurement_provider_not_installed')
        return self.store.create_allowance(self.scope, self.actor, loads(canonical(command)), self.provider_identity())

    def revoke_allowance(self, command):
        return self.store.revoke_allowance(self.scope, self.actor, loads(canonical(command)))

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
        descriptor = self.provider_identity()
        external = descriptor['mode'] == 'external_rehearsal'
        fields(command, {'request_id', 'assignment_id', 'text'} | ({'allowance_id'} if external else set()))
        # Exact input bytes are hashed; private input text is not placed in the journal.
        text(command['text'], 1000)
        reserved = {'request_id': command['request_id'], 'assignment_id': command['assignment_id'],
                    'input_sha256': digest({'task_version': 'generated-voice-sample/v1', 'text': command['text']})}
        if external:
            reserved.update(allowance_id=command['allowance_id'], input_bytes=demo_input_bytes(command['text']))
            existing = self.store.check_sample(self.scope, self.actor, reserved, descriptor)
            if existing is None:
                reserved['request_sha256'] = self.provider.request_hash(command['text'])
                self.provider.prepare()
            else:
                reserved['request_sha256'] = existing['request_sha256']
        job, dispatch = self.store.reserve(self.scope, self.actor, reserved, descriptor)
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
        value = {'job_id': job['id'], 'receipt_id': 'uncertain-' + job['id'], 'status': 'unknown',
                 'occurred_at_ms': job['requested_at_ms'], 'content': None}
        if 'allowance_id' in job:
            value['provider_metadata'] = {'request_sha256': job['request_sha256'], 'request_id': None,
                'http_status': None, 'reported_credits': None, 'diagnostic_code': 'provider_request_failed'}
        return value

    def record(self, job, response):
        # Only this provider-facing application path supplies output attestations.
        fields(response, {'job_id', 'receipt_id', 'status', 'occurred_at_ms', 'content'}
               | ({'provider_metadata'} if 'allowance_id' in job else set()))
        output = None
        if response['status'] == 'succeeded':
            try:
                output = self.verifier.verify(response['content'],
                    **({'output_format': job['provider']['output_format']} if 'allowance_id' in job else {}))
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

    def read_output(self, job_id):
        """Private rehearsal inspection of already committed, exact verified bytes."""
        job = self.read('job', job_id)
        measurement_check('allowance_id' in job and job['execution_status'] == 'succeeded', 'demo_output_unavailable')
        measurement_check(self.provider_identity() == job['provider'], 'measurement_provider_changed')
        result = self.provider.observe(self.store.output_job(self.scope, self.actor, job_id))
        saved = job['observations'][-1]
        measurement_check(result['status'] == 'succeeded' and result['receipt_id'] == saved['provider_receipt_id'],
                          'demo_output_unavailable')
        try:
            verified = self.verifier.verify(result['content'], output_format=job['provider']['output_format'])
        except (TypeError, ValueError):
            measurement_check(False, 'demo_output_unavailable')
        measurement_check(verified == saved['output'] and self.read('job', job_id) == job, 'demo_output_changed')
        return result['content']
