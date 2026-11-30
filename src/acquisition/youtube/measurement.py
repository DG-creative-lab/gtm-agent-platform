"""Qualified demo measurement rules, separate from instruction and postal learning."""
from re import fullmatch

from acquisition.contracts import digest
from .domain import YouTubeError, fields, identity
from .decisioning import freeze_decision, DECISION_CONTRACT, REWARD


MEASUREMENT = 'youtube-generated-sample/v1'
EXTERNAL_MEASUREMENT = 'youtube-generated-sample/external-rehearsal-v1'
TASK = 'generated-voice-sample/v1'
WINDOW_MS = 30 * 60 * 1000
GRACE_MS = 5 * 60 * 1000
DAY_MS = 24 * 60 * 60 * 1000


def measurement_check(condition, code):
    if not condition:
        raise YouTubeError(code, code.replace('_', ' '))


def measurement_time(value):
    measurement_check(type(value) is int and 0 <= value < 2**53, 'invalid_measurement_time')
    return value


def measurement_hash(value):
    measurement_check(type(value) is str and fullmatch('[0-9a-f]{64}', value), 'invalid_measurement_digest')
    return value


def measurement_binding(scope, view, source, campaign_revision, placement_id, creative_version):
    measurement_check(type(campaign_revision) is int and campaign_revision == view['campaign']['revision'],
                      'campaign_changed')
    measurement_check(not view['review']['blockers'], 'measurement_assets_unavailable')
    frozen = freeze_decision(scope, view, source['manifest'], source['contract'])
    matches = [c for c in frozen['candidates'] if c['placement_id'] == placement_id
               and c['creative_version'] == creative_version]
    measurement_check(len(matches) == 1, 'measurement_cell_unavailable')
    cell = matches[0]
    binding = {key: frozen[key] for key in ('organization', 'profile_id', 'campaign_id',
               'brief_revision', 'reviewed_context_id', 'context_fingerprint', 'input_id') if key in frozen}
    binding.update(input_id=frozen['id'], cell_id=cell['id'], context_id=cell['context_id'],
                   placement_id=cell['placement_id'], creative_version=cell['creative_version'],
                   asset_digest=cell['asset_digest'], candidate_snapshot_id=frozen['candidate_snapshot_id'],
                   review_subject=view['review']['subject'], contract_sha256=DECISION_CONTRACT,
                   reward_version=REWARD, policy_version='contextual-rules/v2',
                   measurement_version=MEASUREMENT, task_version=TASK,
                   decision_provenance='server_bound_rehearsal_selection_not_allocation',
                   source='rehearsal')
    binding['decision_id'] = 'rehearsal_decision_' + digest(binding)
    return binding


def measurement_partition(binding):
    value = {key: binding[key] for key in ('organization', 'profile_id', 'input_id', 'cell_id',
            'reward_version', 'policy_version', 'measurement_version', 'task_version', 'source')}
    if 'task_config_sha256' in binding:
        value['task_config_sha256'] = measurement_hash(binding['task_config_sha256'])
    return value


def measurement_cohort(binding, day):
    measurement_time(day)
    measurement_check(day % DAY_MS == 0, 'invalid_measurement_day')
    return 'ytmc_' + digest({'partition': measurement_partition(binding), 'day_start_ms': day})


def pinned_output_matches(job, output):
    return (type(output) is dict and output.get('format') == 'wav'
            and output.get('verifier') == 'bounded-wav-parser/v2'
            and type(output.get('sample_rate_hz')) is int and 8000 <= output['sample_rate_hz'] <= 48000
            and job['provider']['output_format'] == 'wav_' + str(output['sample_rate_hz']))


def measurement_result(job, result, output, now):
    fields(result, {'job_id', 'receipt_id', 'status', 'occurred_at_ms', 'content'})
    identity(result['receipt_id'])
    measurement_time(result['occurred_at_ms'])
    measurement_check(result['job_id'] == job['id'], 'provider_job_mismatch')
    measurement_check(job['requested_at_ms'] <= result['occurred_at_ms'] <= now, 'provider_time_mismatch')
    measurement_check(result['status'] in {'succeeded', 'failed', 'unknown'}, 'invalid_provider_status')
    status = result['status']
    reason = {'succeeded': 'output_verified', 'failed': 'provider_reported_failure',
              'unknown': 'provider_outcome_unknown'}[status]
    if status == 'succeeded' and output is None:
        status, reason = 'unknown', 'output_unverified'
    if output is not None:
        external = 'allowance_id' in job
        fields(output, {'sha256', 'format', 'duration_ms', 'verifier'} | ({'sample_rate_hz'} if external else set()))
        measurement_hash(output['sha256'])
        measurement_check((pinned_output_matches(job, output) if external else
                           output['format'] == 'wav' and output['verifier'] == 'bounded-wav-parser/v1')
                          and type(output['duration_ms']) is int and 0 < output['duration_ms'] <= 30000,
                          'invalid_verified_output')
    return {'job_id': job['id'], 'provider_receipt_id': result['receipt_id'], 'status': status,
            'reason_code': reason,
            'occurred_at_ms': result['occurred_at_ms'], 'observed_at_ms': now,
            'output': output if status == 'succeeded' else None}


def measurement_summary(binding, day, assignments, jobs, observations, cutoff, *, correction=False):
    """A full closed cell/day manifest; no observed-only denominator or participant support."""
    measurement_time(cutoff)
    cohort = measurement_cohort(binding, day)
    measurement_check(cutoff >= day + DAY_MS + WINDOW_MS + GRACE_MS, 'measurement_day_not_mature')
    counts = {'S': 0, 'F': 0, 'U': 0, 'N': len(assignments)}
    fake = binding['measurement_version'] == MEASUREMENT
    evidence = []
    for assignment in assignments:
        measurement_check(measurement_partition(assignment['binding']) == measurement_partition(binding)
                          and day <= assignment['assigned_at_ms'] < day + DAY_MS,
                          'measurement_cohort_mismatch')
        job = jobs.get(assignment['id'])
        deadline = assignment['assigned_at_ms'] + WINDOW_MS + GRACE_MS
        observed = sorted([r for r in observations if job and r['job_id'] == job['id']
                           and r['observed_at_ms'] <= cutoff
                           and (correction or r['observed_at_ms'] <= deadline)], key=lambda r: r['observed_at_ms'])
        result = observed[-1] if observed else None
        # Only the original closed fake-provider protocol certifies absence as no request.
        # External admission may have failed before a job could be recorded.
        outcome = 'F' if job is None and fake else 'U'
        if result and result['status'] != 'unknown':
            outcome = ('S' if result['status'] == 'succeeded'
                       and result['occurred_at_ms'] <= assignment['assigned_at_ms'] + WINDOW_MS else 'F')
            # Old external attestations did not establish the pinned sample rate.
            # Preserve their journal bytes, but do not certify them in a new snapshot.
            if not fake and result['status'] == 'succeeded' and not pinned_output_matches(job, result['output']):
                outcome = 'U'
        counts[outcome] += 1
        evidence.append({'assignment_id': assignment['id'], 'binding': assignment['binding'], 'outcome': outcome,
                         'observation_deadline_ms': deadline,
                         'job_id': job['id'] if job else None, 'result': result})
    complete = counts['U'] == 0
    n, s, u = counts['N'], counts['S'], counts['U']
    return {'schema': 'youtube-measurement-snapshot/v1', 'cohort_id': cohort, 'partition': measurement_partition(binding),
            'binding': binding,
            'day_start_ms': day, 'cutoff_ms': cutoff, 'source': 'rehearsal',
            'manifest_complete': True, 'coverage_basis': ('closed_local_fake_provider_journal' if fake
                                                        else 'closed_local_external_provider_rehearsal'),
            'coverage_complete': complete, 'counts': counts, 'immature': 0,
            'rehearsal_rate': s / n if n and complete else None,
            'missing_outcome_bounds': [s / n, (s + u) / n] if n else None,
            'participant_support': 0, 'participant_rate': None, 'posterior_update': None,
            'acquisition_efficiency': None, 'evidence': evidence,
            'limitations': [('Fake provider rehearsal; not participant or independent-person evidence.' if fake
                             else 'External provider rehearsal; missing jobs remain unknown, not no-request failures.'),
                            'No exposure, auction selection, spend or causal lift is measured.']}
