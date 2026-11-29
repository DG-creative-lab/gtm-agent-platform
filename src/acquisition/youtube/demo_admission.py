"""Bounded owner-funded demo work. Input allowances are not provider billing guarantees."""
from re import fullmatch

from .domain import fields, identity
from .measurement import measurement_check, measurement_time, DAY_MS, EXTERNAL_MEASUREMENT


DEMO_ADMISSION = 'youtube-demo-allowance/v1'


def demo_provider(value):
    fields(value, {'mode', 'provider', 'account', 'connection_id', 'connection_generation',
                   'model_id', 'voice_id', 'output_format'})
    measurement_check(value['mode'] == 'external_rehearsal' and value['provider'] == 'elevenlabs-tts/v1'
                      and value['model_id'] == 'eleven_flash_v2_5' and value['output_format'] == 'wav_16000',
                      'demo_provider_unsupported')
    for key in ('account', 'connection_id', 'voice_id'):
        measurement_check(type(value[key]) is str and fullmatch(r'[A-Za-z0-9_-]{1,128}', value[key]),
                          'invalid_demo_provider_identity')
    measurement_check(type(value['connection_generation']) is int and 1 <= value['connection_generation'] < 2**31,
                      'invalid_demo_connection_generation')
    return value


def demo_limits(command, now):
    for key, maximum in (('max_jobs', 100), ('max_input_bytes', 200), ('max_total_input_bytes', 20000)):
        measurement_check(type(command[key]) is int and 1 <= command[key] <= maximum, 'invalid_demo_allowance')
    measurement_check(command['max_input_bytes'] <= command['max_total_input_bytes'], 'invalid_demo_allowance')
    measurement_check(now < measurement_time(command['expires_at_ms']) <= now + DAY_MS, 'invalid_demo_allowance_expiry')
    measurement_check(command['provider_data_use'] == 'text-processing-and-provider-history', 'demo_data_use_not_acknowledged')
    return {key: command[key] for key in ('max_jobs', 'max_input_bytes', 'max_total_input_bytes')}


def demo_input_bytes(value):
    try:
        size = len(value.encode('utf-8'))
    except (UnicodeError, AttributeError):
        measurement_check(False, 'invalid_demo_input')
    measurement_check(0 < size <= 200, 'demo_input_limit_exceeded')
    return size


def demo_funding_binding(value):
    fields(value, {'binding_id', 'generation'})
    identity(value['binding_id'])
    measurement_check(type(value['generation']) is int and 1 <= value['generation'] < 2**31,
                      'demo_funding_unavailable')
    return dict(value)


def demo_receipt_key(provider, receipt_id):
    # A connection/key, model or voice change must not create a new receipt namespace.
    if provider.get('mode') == 'external_rehearsal':
        return [{'provider': provider['provider'], 'account': provider['account']}, receipt_id]
    return [provider, receipt_id]


def demo_provider_metadata(job, metadata):
    fields(metadata, {'request_sha256', 'request_id', 'http_status', 'reported_credits', 'diagnostic_code'})
    measurement_check(metadata['request_sha256'] == job.get('request_sha256'), 'demo_wire_request_mismatch')
    if metadata['request_id'] is not None:
        identity(metadata['request_id'])
    measurement_check(metadata['http_status'] is None or
                      type(metadata['http_status']) is int and 100 <= metadata['http_status'] <= 599,
                      'invalid_demo_provider_metadata')
    value = metadata['reported_credits']
    measurement_check(value is None or type(value) is str and fullmatch(r'[0-9]{1,9}(?:\.[0-9]{1,6})?', value),
                      'invalid_demo_provider_metadata')
    measurement_check(type(metadata['diagnostic_code']) is str and (metadata['diagnostic_code'] in {'response_received', 'provider_request_failed',
                      'provider_receipt_missing', 'provider_response_too_large', 'provider_invalid_response',
                      'provider_output_unverified'}
                      or fullmatch(r'provider_http_[1-5][0-9]{2}', metadata['diagnostic_code'])),
                      'invalid_demo_provider_metadata')
    return metadata
