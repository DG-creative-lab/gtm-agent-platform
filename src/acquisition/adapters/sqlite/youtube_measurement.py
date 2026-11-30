"""Local rehearsal records in the existing immutable native YouTube journal."""
import json
from secrets import token_hex

from acquisition.contracts import NotFound, canonical, digest
from acquisition.youtube import (identity, fields, measurement_check, measurement_time,
    measurement_hash, measurement_binding, measurement_cohort, measurement_result,
    measurement_summary, WINDOW_MS, GRACE_MS, DAY_MS, DEMO_ADMISSION, EXTERNAL_MEASUREMENT,
    demo_provider, demo_limits, demo_receipt_key, demo_provider_metadata, demo_funding_binding, DemoFundingAuthority)

RECORD_ACTOR = '__youtube_measurement_v1__'
RECORD_OP = 'youtube.measurement.record.v1'
RECORD_LIMITS = {'link': 1000, 'assignment': 10000, 'job': 10000,
                 'result': 10000, 'snapshot': 10000, 'allowance': 1000}


class SqliteYouTubeMeasurement:
    def __init__(self, campaigns, source, *, external_rehearsal=False, provider_binding=None,
                 funding_authority: DemoFundingAuthority | None = None):
        self.native, self.source = campaigns.store, source
        self.database = self.native.database
        self.external_rehearsal = external_rehearsal
        self.provider_binding = demo_provider(provider_binding) if external_rehearsal else None
        self.funding_authority = funding_authority

    def now(self):
        value = self.native.clock()
        measurement_check(type(value) in (float, int) and 0 <= value < 2**43,
                          'measurement_clock_unavailable')
        return measurement_time(int(value * 1000))

    def guard(self, db, scope, actor, *, write=False, draft=False, at_ms=None):
        generation = self.native._guard(db, scope, actor, 'draft' if draft else 'read', mutation=write)
        if write:
            latest = db.execute("SELECT inputs,receipt, CASE json_extract(receipt,'$.kind') "
                                "WHEN 'clock' THEN json_extract(receipt,'$.payload.at_ms') "
                                "ELSE json_extract(receipt,'$.payload.cutoff_ms') END AS saved_at_ms "
                                "FROM youtube_requests WHERE organization=? AND actor=? AND operation=? "
                                "AND json_extract(receipt,'$.profile_id')=? "
                                "AND json_extract(receipt,'$.kind') IN ('clock','snapshot') "
                                "ORDER BY saved_at_ms DESC,rowid DESC LIMIT 1",
                                (scope.organization, RECORD_ACTOR, RECORD_OP, scope.profile_id)).fetchone()
            if latest:
                saved = json.loads(latest['receipt'])
                measurement_check(digest(saved) == latest['inputs'], 'measurement_record_changed')
                checked_at = self.now() if at_ms is None else measurement_time(at_ms)
                measurement_check(checked_at >= measurement_time(latest['saved_at_ms']), 'measurement_clock_regressed')
        return generation

    @staticmethod
    def key(kind, profile, value):
        return kind + ':' + digest({'profile': profile, 'value': value})

    def get(self, db, scope, kind, value, *, global_key=False):
        key = self.key(kind, None if global_key else scope.profile_id, value)
        row = db.execute('SELECT inputs,receipt FROM youtube_requests WHERE organization=? AND actor=? AND operation=? AND request=?',
                         (scope.organization, RECORD_ACTOR, RECORD_OP, key)).fetchone()
        if row is None:
            return None
        record = json.loads(row['receipt'])
        measurement_check(record['key'] == key and record['organization'] == scope.organization
                          and row['inputs'] == digest(record), 'measurement_record_changed')
        return record['payload']

    def put(self, db, scope, kind, value, payload, *, global_key=False):
        if kind in RECORD_LIMITS:
            count = db.execute("SELECT COUNT(*) FROM youtube_requests WHERE organization=? AND actor=? AND operation=? "
                               "AND json_extract(receipt,'$.profile_id')=? AND json_extract(receipt,'$.kind')=?",
                               (scope.organization, RECORD_ACTOR, RECORD_OP, scope.profile_id, kind)).fetchone()[0]
            measurement_check(count < RECORD_LIMITS[kind], 'measurement_capacity_exhausted')
        key = self.key(kind, None if global_key else scope.profile_id, value)
        record = {'schema': 'youtube-measurement-record/v1', 'organization': scope.organization,
                  'profile_id': scope.profile_id, 'kind': kind, 'key': key, 'payload': payload}
        db.execute('INSERT INTO youtube_requests VALUES(?,?,?,?,?,?)',
                   (scope.organization, RECORD_ACTOR, RECORD_OP, key, digest(record), canonical(record)))
        return payload

    def require_provider_receipt(self, db, scope, native_key, owner):
        """Account-wide uniqueness under the writer lock, without reading another tenant's payload."""
        key = self.key('provider-receipt', None, native_key)
        foreign = db.execute('SELECT 1 FROM youtube_requests WHERE actor=? AND operation=? AND request=? '
                             'AND organization<>? LIMIT 1',
                             (RECORD_ACTOR, RECORD_OP, key, scope.organization)).fetchone()
        measurement_check(foreign is None, 'measurement_provider_receipt_conflict')
        occupied = self.get(db, scope, 'provider-receipt', native_key, global_key=True)
        measurement_check(occupied is None or occupied == owner, 'measurement_provider_receipt_conflict')
        return occupied is not None

    def rows(self, db, scope, kind):
        measurement_check(kind in RECORD_LIMITS, 'measurement_kind_unavailable')
        limit = RECORD_LIMITS[kind]
        rows = db.execute("SELECT request,inputs,receipt FROM youtube_requests WHERE organization=? AND actor=? AND operation=? "
                          "AND json_extract(receipt,'$.profile_id')=? AND json_extract(receipt,'$.kind')=? ORDER BY rowid LIMIT ?",
                          (scope.organization, RECORD_ACTOR, RECORD_OP, scope.profile_id, kind, limit + 1)).fetchall()
        measurement_check(len(rows) <= limit, 'measurement_capacity_exhausted')
        result = []
        for row in rows:
            value = json.loads(row['receipt'])
            measurement_check(digest(value) == row['inputs'] and value['key'] == row['request']
                              and value['organization'] == scope.organization, 'measurement_record_changed')
            result.append(value['payload'])
        return result

    def load(self, db, scope, kind, value):
        identity(value)
        result = self.get(db, scope, kind, value)
        if result is None:
            raise NotFound('YouTube measurement object unavailable in this scope')
        return result

    def require_result_capacity(self, db, scope, *, new_job=False, observation=None, results=None):
        """Saved jobs reserve initial and resolving observations under the same writer lock."""
        results = self.rows(db, scope, 'result') if results is None else results
        seen = {r['job_id'] for r in results}
        terminal = {r['job_id'] for r in results if r['status'] != 'unknown'}
        pending = {j['id']: 1 if j['id'] in seen else 2 for j in self.rows(db, scope, 'job')
                   if j['id'] not in terminal}
        used = len(results) + sum(pending.values())
        required, ceiling = used + (2 if new_job else 0), RECORD_LIMITS['result']
        if observation is not None:
            required = used + 1 - pending[observation['job_id']] + (1 if observation['status'] == 'unknown' else 0)
            # Older writers may have overbooked work. Resolving it can reduce that
            # deficit, but extra unknowns cannot grow it. put() still enforces the
            # physical row limit; no history or limit is rewritten.
            ceiling = max(ceiling, used)
        measurement_check(required <= ceiling, 'measurement_capacity_exhausted')

    def command(self, db, scope, actor, op, command, result=None):
        identity(actor), identity(command['request_id'])
        operation = 'youtube.measurement.command.' + op + '.v1'
        inputs = canonical({'profile_id': scope.profile_id, 'command': command})
        row = db.execute('SELECT inputs,receipt FROM youtube_requests WHERE organization=? AND actor=? AND operation=? AND request=?',
                         (scope.organization, actor, operation, command['request_id'])).fetchone()
        if row:
            measurement_check(row['inputs'] == inputs, 'measurement_request_conflict')
            return json.loads(row['receipt'])
        if result is not None:
            db.execute('INSERT INTO youtube_requests VALUES(?,?,?,?,?,?)',
                       (scope.organization, actor, operation, command['request_id'], inputs, canonical(result)))
        return result

    def binding(self, db, scope, actor, command):
        campaign = self.native._campaign(db, scope, command['campaign_id'])
        view = {'campaign': campaign, 'review': self.native._review(db, scope, actor, campaign),
                'mode': 'OFFLINE_AUTHORED', 'context': self.native.fixture, 'catalogue': self.native.fixture['catalogue']}
        value = measurement_binding(scope, view, self.source.load(scope), command['expected_revision'],
                                    command['placement_id'], command['creative_version'])
        if self.external_rehearsal:
            value.pop('decision_id')
            value['measurement_version'] = EXTERNAL_MEASUREMENT
            value['task_config_sha256'] = digest({k: self.provider_binding[k]
                for k in ('provider', 'model_id', 'voice_id', 'output_format')})
            value['decision_id'] = 'rehearsal_decision_' + digest(value)
        return value

    def finish(self, db, scope, actor, generation, floor, *, draft=False, allowance_job=None):
        checked_at = self.now()
        measurement_check(self.guard(db, scope, actor, write=True, draft=draft, at_ms=checked_at) == generation,
                          'measurement_authority_changed')
        measurement_check(checked_at >= floor, 'measurement_clock_regressed')
        if allowance_job is not None:
            self.require_allowance(db, scope, actor, generation,
                self.load(db, scope, 'assignment', allowance_job['assignment_id']),
                {'allowance_id': allowance_job['allowance_id'], 'input_bytes': allowance_job['reserved_input_bytes']},
                allowance_job['provider'], existing=allowance_job['id'], at_ms=checked_at)
        self.put(db, scope, 'clock', token_hex(16), {'at_ms': checked_at})

    def active(self, db, scope, actor, link, now):
        measurement_check(now < link['expires_at_ms'] and now >= link['created_at_ms']
                          and self.get(db, scope, 'revocation', link['id']) is None, 'measurement_link_unavailable')
        b = link['binding']
        current = self.binding(db, scope, actor, {'campaign_id': b['campaign_id'], 'expected_revision': b['brief_revision'],
                                                'placement_id': b['placement_id'], 'creative_version': b['creative_version']})
        measurement_check(current == b, 'measurement_sources_changed')

    @staticmethod
    def sample_fields(command, external, *, prepared=True):
        required = {'request_id', 'assignment_id', 'input_sha256'}
        if external:
            required |= {'allowance_id', 'input_bytes'}
            if prepared:
                required.add('request_sha256')
        fields(command, required)
        measurement_hash(command['input_sha256'])
        if external:
            identity(command['allowance_id'])
            if prepared:
                measurement_hash(command['request_sha256'])
            measurement_check(type(command['input_bytes']) is int and 0 < command['input_bytes'] <= 200,
                              'demo_input_limit_exceeded')

    @staticmethod
    def same_demo_job(job, command, provider):
        measurement_check(job['provider'] == provider and job['assignment_id'] == command['assignment_id']
                          and job['input_sha256'] == command['input_sha256']
                          and job.get('allowance_id') == command['allowance_id']
                          and job.get('reserved_input_bytes') == command['input_bytes']
                          and job.get('request_sha256') == command['request_sha256'], 'measurement_job_conflict')

    def funding_binding(self, scope, actor, provider):
        measurement_check(self.funding_authority is not None, 'demo_funding_unavailable')
        return demo_funding_binding(self.funding_authority.require(scope, actor, provider))

    def create_allowance(self, scope, actor, command, provider):
        fields(command, {'request_id', 'link_id', 'max_jobs', 'max_input_bytes', 'max_total_input_bytes',
                         'expires_at_ms', 'provider_data_use'})
        measurement_check(self.external_rehearsal, 'live_measurement_provider_not_installed')
        demo_provider(provider)
        measurement_check(provider == self.provider_binding, 'measurement_provider_changed')
        with self.database.transaction() as db:
            generation = self.guard(db, scope, actor, write=True, draft=True)
            receipt_command = command | {'provider': provider}
            old = self.command(db, scope, actor, 'allowance', receipt_command)
            if old is not None:
                return old
            now = self.now()
            limits = demo_limits(command, now)
            funding = self.funding_binding(scope, actor, provider)
            link = self.load(db, scope, 'link', command['link_id'])
            self.active(db, scope, actor, link, now)
            measurement_check(link['binding']['measurement_version'] == EXTERNAL_MEASUREMENT, 'demo_external_link_required')
            value = {'schema': DEMO_ADMISSION, 'id': 'ytmg_' + token_hex(16), 'actor': actor,
                     'actor_generation': generation, 'binding': link['binding'], 'provider': provider, 'funding': funding,
                     'limits': limits, 'created_at_ms': now, 'expires_at_ms': command['expires_at_ms'],
                     'provider_data_use': command['provider_data_use'], 'source': 'rehearsal',
                     'funding_basis': 'owner_approved_request_and_input_volume_not_monetary_billing_cap'}
            self.put(db, scope, 'allowance', value['id'], value)
            self.command(db, scope, actor, 'allowance', receipt_command, value)
            self.active(db, scope, actor, link, self.now())
            self.finish(db, scope, actor, generation, now, draft=True)
            return value

    def revoke_allowance(self, scope, actor, command):
        fields(command, {'request_id', 'allowance_id'})
        with self.database.transaction() as db:
            generation = self.guard(db, scope, actor, write=True, draft=True)
            allowance = self.load(db, scope, 'allowance', command['allowance_id'])
            measurement_check(allowance['actor'] == actor, 'demo_allowance_unavailable')
            old = self.command(db, scope, actor, 'revoke-allowance', command)
            if old is not None:
                return old
            now = self.now()
            value = self.get(db, scope, 'allowance-revocation', allowance['id'])
            if value is None:
                value = self.put(db, scope, 'allowance-revocation', allowance['id'], {'id': allowance['id'], 'at_ms': now})
            self.command(db, scope, actor, 'revoke-allowance', command, value)
            self.finish(db, scope, actor, generation, now, draft=True)
            return value

    def require_allowance(self, db, scope, actor, generation, assignment, command, provider, *, existing=None, at_ms=None):
        measurement_check(self.external_rehearsal, 'live_measurement_provider_not_installed')
        demo_provider(provider)
        measurement_check(provider == self.provider_binding, 'measurement_provider_changed')
        allowance = self.load(db, scope, 'allowance', command['allowance_id'])
        now = self.now() if at_ms is None else measurement_time(at_ms)
        funding = self.funding_binding(scope, actor, provider)
        measurement_check(allowance['actor'] == actor and allowance['actor_generation'] == generation
                          and allowance.get('funding') == funding
                          and allowance['provider'] == provider and allowance['expires_at_ms'] > now
                          and allowance['binding']['input_id'] == assignment['binding']['input_id']
                          and self.get(db, scope, 'allowance-revocation', allowance['id']) is None,
                          'demo_allowance_unavailable')
        measurement_check(assignment['assigned_at_ms'] <= now <= assignment['assigned_at_ms'] + WINDOW_MS,
                          'measurement_request_window_closed')
        self.active(db, scope, actor, self.load(db, scope, 'link', assignment['link_id']), now)
        jobs = [j for j in self.rows(db, scope, 'job') if j.get('allowance_id') == allowance['id'] and j['id'] != existing]
        limits = allowance['limits']
        measurement_check(command['input_bytes'] <= limits['max_input_bytes']
                          and len(jobs) + 1 <= limits['max_jobs']
                          and sum(j['reserved_input_bytes'] for j in jobs) + command['input_bytes'] <= limits['max_total_input_bytes'],
                          'demo_allowance_exhausted')
        return allowance

    def check_sample(self, scope, actor, command, provider):
        """Authorize an account-only preflight. reserve() repeats every effect admission check."""
        self.sample_fields(command, True, prepared=False)
        with self.database.transaction() as db:
            generation = self.guard(db, scope, actor, write=True, draft=True)
            assignment = self.load(db, scope, 'assignment', command['assignment_id'])
            operation = 'youtube.measurement.command.request.v1'
            receipt = db.execute('SELECT receipt FROM youtube_requests WHERE organization=? AND actor=? AND operation=? AND request=?',
                                 (scope.organization, actor, operation, command['request_id'])).fetchone()
            old = None
            if receipt is not None:
                original = json.loads(receipt['receipt'])
                wire = measurement_hash(original.get('request_sha256'))
                old = self.command(db, scope, actor, 'request', command | {'request_sha256': wire})
            job = old if old is not None else self.get(db, scope, 'assignment-job', assignment['id'])
            if job is not None:
                self.same_demo_job(job, command | {'request_sha256': job['request_sha256']}, provider)
                return job
            measurement_check(self.now() <= assignment['assigned_at_ms'] + WINDOW_MS, 'measurement_request_window_closed')
            self.require_allowance(db, scope, actor, generation, assignment, command, provider)
            self.require_result_capacity(db, scope, new_job=True)
            return None

    def create_link(self, scope, actor, command):
        fields(command, {'request_id', 'campaign_id', 'expected_revision', 'placement_id', 'creative_version'})
        for key in ('campaign_id', 'placement_id', 'creative_version'):
            identity(command[key])
        with self.database.transaction() as db:
            generation = self.guard(db, scope, actor, write=True, draft=True)
            old = self.command(db, scope, actor, 'link', command)
            if old is not None:
                return old
            now = self.now()
            measurement_check(len(self.rows(db, scope, 'link')) < RECORD_LIMITS['link'], 'measurement_capacity_exhausted')
            binding = self.binding(db, scope, actor, command)
            result = {'id': 'ytml_' + token_hex(16), 'binding': binding, 'created_at_ms': now,
                      'expires_at_ms': now + DAY_MS, 'mode': ('LOCAL_EXTERNAL_PROVIDER_REHEARSAL' if self.external_rehearsal
                                                            else 'LOCAL_FAKE_PROVIDER_REHEARSAL'),
                      'public_url': None, 'participant_collection': False}
            self.put(db, scope, 'link', result['id'], result)
            self.command(db, scope, actor, 'link', command, result)
            self.active(db, scope, actor, result, self.now())
            self.finish(db, scope, actor, generation, now, draft=True)
            return result

    def revoke_link(self, scope, actor, command):
        fields(command, {'request_id', 'link_id'})
        with self.database.transaction() as db:
            generation = self.guard(db, scope, actor, write=True, draft=True)
            link = self.load(db, scope, 'link', command['link_id'])
            old = self.command(db, scope, actor, 'revoke', command)
            if old is not None:
                return old
            now = self.now()
            result = self.get(db, scope, 'revocation', link['id'])
            if result is None:
                result = self.put(db, scope, 'revocation', link['id'], {'link_id': link['id'], 'at_ms': now})
            self.command(db, scope, actor, 'revoke', command, result)
            self.finish(db, scope, actor, generation, now, draft=True)
            return result

    def arrive(self, scope, actor, command):
        fields(command, {'request_id', 'link_id', 'visit_id'})
        identity(command['visit_id'])
        with self.database.transaction() as db:
            generation = self.guard(db, scope, actor, write=True, draft=True)
            link = self.load(db, scope, 'link', command['link_id'])
            old = self.command(db, scope, actor, 'arrive', command)
            if old is not None:
                return old
            now = self.now()
            visit = [link['id'], command['visit_id']]
            result = self.get(db, scope, 'visit', visit)
            if result is None:
                self.active(db, scope, actor, link, now)
                measurement_check(len(self.rows(db, scope, 'assignment')) < RECORD_LIMITS['assignment'], 'measurement_capacity_exhausted')
                result = {'id': 'ytma_' + token_hex(16), 'binding': link['binding'], 'link_id': link['id'],
                          'assigned_at_ms': now, 'source': 'rehearsal'}
                self.put(db, scope, 'assignment', result['id'], result)
                self.put(db, scope, 'visit', visit, result)
                self.active(db, scope, actor, link, self.now())
            self.command(db, scope, actor, 'arrive', command, result)
            self.finish(db, scope, actor, generation, now, draft=True)
            return result

    def reserve(self, scope, actor, command, provider):
        external = provider.get('mode') == 'external_rehearsal'
        self.sample_fields(command, external)
        measurement_hash(command['input_sha256'])
        with self.database.transaction() as db:
            generation = self.guard(db, scope, actor, write=True, draft=True)
            assignment = self.load(db, scope, 'assignment', command['assignment_id'])
            old = self.command(db, scope, actor, 'request', command)
            if old is not None:
                measurement_check(old['provider'] == provider, 'measurement_provider_changed')
                return old, False
            job = self.get(db, scope, 'assignment-job', assignment['id'])
            now = self.now()
            if job is None:
                link = self.load(db, scope, 'link', assignment['link_id'])
                self.active(db, scope, actor, link, now)
                measurement_check(assignment['assigned_at_ms'] <= now <= assignment['assigned_at_ms'] + WINDOW_MS,
                                  'measurement_request_window_closed')
                self.require_result_capacity(db, scope, new_job=True)
                if external:
                    self.require_allowance(db, scope, actor, generation, assignment, command, provider)
                job = {'id': 'ytmj_' + token_hex(16), 'assignment_id': assignment['id'],
                       'link_id': link['id'], 'binding': assignment['binding'], 'task_version': assignment['binding']['task_version'],
                       'input_sha256': command['input_sha256'], 'provider': provider, 'requested_at_ms': now}
                if external:
                    job.update(allowance_id=command['allowance_id'], reserved_input_bytes=command['input_bytes'],
                               request_sha256=command['request_sha256'], funding_version=DEMO_ADMISSION)
                self.put(db, scope, 'job', job['id'], job)
                self.put(db, scope, 'assignment-job', assignment['id'], job)
                dispatch = True
            else:
                measurement_check(job['input_sha256'] == command['input_sha256']
                                  and job['provider'] == provider, 'measurement_job_conflict')
                if external:
                    self.same_demo_job(job, command, provider)
                dispatch = False
            self.command(db, scope, actor, 'request', command, job)
            if dispatch:
                self.active(db, scope, actor, link, self.now())
            self.finish(db, scope, actor, generation, now, draft=True,
                        **({'allowance_job': job} if external and dispatch else {}))
            return job, dispatch

    def before_dispatch(self, scope, actor, job_id):
        with self.database.transaction() as db:
            generation = self.guard(db, scope, actor, write=True, draft=True)
            job = self.load(db, scope, 'job', job_id)
            now = self.now()
            link = self.load(db, scope, 'link', job['link_id'])
            self.active(db, scope, actor, link, now)
            assignment = self.load(db, scope, 'assignment', job['assignment_id'])
            measurement_check(now <= assignment['assigned_at_ms'] + WINDOW_MS, 'measurement_request_window_closed')
            measurement_check(self.get(db, scope, 'dispatch', job_id) is None, 'measurement_dispatch_uncertain')
            self.require_result_capacity(db, scope)
            if 'allowance_id' in job:
                self.require_allowance(db, scope, actor, generation, assignment,
                    {'allowance_id': job['allowance_id'], 'input_bytes': job['reserved_input_bytes']},
                    job['provider'], existing=job['id'])
            self.put(db, scope, 'dispatch', job_id, {'job_id': job_id, 'at_ms': now})
            self.active(db, scope, actor, link, self.now())
            self.finish(db, scope, actor, generation, now, draft=True,
                        **({'allowance_job': job} if 'allowance_id' in job else {}))
            return job

    def read(self, scope, actor, kind, object_id):
        measurement_check(kind in {'link', 'assignment', 'job', 'snapshot', 'allowance'}, 'measurement_kind_unavailable')
        with self.database.connect() as db:
            self.guard(db, scope, actor)
            result = self.load(db, scope, kind, object_id)
            if kind == 'job':
                result = result | {'observations': [r for r in self.rows(db, scope, 'result') if r['job_id'] == object_id],
                                   'dispatch_recorded': self.get(db, scope, 'dispatch', object_id) is not None}
                result['execution_status'] = (result['observations'][-1]['status'] if result['observations']
                                              else 'unknown' if result['dispatch_recorded'] else 'reserved')
                result['can_resubmit'] = False
            if kind == 'allowance':
                jobs = [j for j in self.rows(db, scope, 'job') if j.get('allowance_id') == object_id]
                result = result | {'reserved_jobs': len(jobs),
                    'reserved_input_bytes': sum(j['reserved_input_bytes'] for j in jobs),
                    'revoked': self.get(db, scope, 'allowance-revocation', object_id) is not None,
                    'provider_billing_verified': False}
            return result

    def observe(self, scope, actor, job_id, result, output):
        with self.database.transaction() as db:
            generation = self.guard(db, scope, actor, write=True)
            job = self.load(db, scope, 'job', job_id)
            dispatch = self.get(db, scope, 'dispatch', job_id)
            measurement_check(dispatch is not None, 'measurement_dispatch_unrecorded')
            now = self.now()
            metadata = None
            if 'allowance_id' in job:
                fields(result, {'job_id', 'receipt_id', 'status', 'occurred_at_ms', 'content', 'provider_metadata'})
                metadata = demo_provider_metadata(job, result['provider_metadata'])
                measurement_check(result['status'] != 'succeeded' or metadata['request_id'] == result['receipt_id'],
                                  'demo_provider_receipt_mismatch')
                result = {k: v for k, v in result.items() if k != 'provider_metadata'}
            value = measurement_result(job, result, output, now)
            if metadata is not None:
                value['provider_metadata'] = metadata
            measurement_check(value['status'] == 'unknown' or value['occurred_at_ms'] >= dispatch['at_ms'],
                              'provider_time_mismatch')
            stable = {k: v for k, v in value.items() if k != 'observed_at_ms'}
            native_key = demo_receipt_key(job['provider'], value['provider_receipt_id'])
            owner = {'job_id': job_id, 'assignment_id': job['assignment_id'], 'profile_id': scope.profile_id}
            occupied = self.require_provider_receipt(db, scope, native_key, owner)
            results = self.rows(db, scope, 'result')
            prior = [r for r in results if r['job_id'] == job_id]
            for saved in prior:
                original = {k: v for k, v in saved.items() if k not in {'observed_at_ms', 'id'}}
                if original == stable:
                    measurement_check(occupied, 'measurement_provider_receipt_conflict')
                    return saved
                measurement_check(saved['status'] == 'unknown', 'measurement_result_conflict')
            self.require_result_capacity(db, scope, observation=value, results=results)
            if not occupied:
                self.put(db, scope, 'provider-receipt', native_key, owner, global_key=True)
            value['id'] = 'ytmr_' + digest(stable)
            self.put(db, scope, 'result', value['id'], value)
            self.finish(db, scope, actor, generation, now)
            return value

    def observation_job(self, scope, actor, job_id):
        with self.database.connect() as db:
            self.guard(db, scope, actor, write=True)
            return self.load(db, scope, 'job', job_id)

    def output_job(self, scope, actor, job_id):
        """Private cached-byte inspection requires read authority, never mutation authority."""
        with self.database.connect() as db:
            self.guard(db, scope, actor)
            return self.load(db, scope, 'job', job_id)

    def snapshot(self, scope, actor, command):
        fields(command, {'request_id', 'link_id', 'day_start_ms', 'supersedes'})
        with self.database.transaction() as db:
            generation = self.guard(db, scope, actor, write=True)
            link = self.load(db, scope, 'link', command['link_id'])
            old = self.command(db, scope, actor, 'snapshot', command)
            if old is not None:
                return old
            now, day, binding = self.now(), command['day_start_ms'], link['binding']
            cohort = measurement_cohort(binding, day)
            previous = [s for s in self.rows(db, scope, 'snapshot') if s['cohort_id'] == cohort]
            head = previous[-1] if previous else None
            measurement_check(command['supersedes'] == (head['id'] if head else None),
                              'measurement_snapshot_correction_required')
            assignments = [a for a in self.rows(db, scope, 'assignment') if measurement_cohort(a['binding'], day) == cohort
                           and day <= a['assigned_at_ms'] < day + DAY_MS]
            jobs = {j['assignment_id']: j for j in self.rows(db, scope, 'job')}
            observations = self.rows(db, scope, 'result')
            cohort_jobs = {jobs[a['id']]['id']: jobs[a['id']] for a in assignments if a['id'] in jobs}
            for result in observations:
                if result['job_id'] in cohort_jobs:
                    job = cohort_jobs[result['job_id']]
                    owner = {'job_id': job['id'], 'assignment_id': job['assignment_id'], 'profile_id': scope.profile_id}
                    measurement_check(self.require_provider_receipt(
                        db, scope, demo_receipt_key(job['provider'], result['provider_receipt_id']), owner),
                        'measurement_provider_receipt_conflict')
            value = measurement_summary(binding, day, assignments, jobs, observations, now, correction=head is not None)
            if head:
                measurement_check(now >= head['cutoff_ms'] and value['evidence'] != head['evidence'],
                                  'measurement_correction_has_no_new_evidence')
            value.update(supersedes=command['supersedes'])
            value['id'] = 'ytms_' + digest(value)
            self.put(db, scope, 'snapshot', value['id'], value)
            self.command(db, scope, actor, 'snapshot', command, value)
            self.finish(db, scope, actor, generation, now)
            return value
