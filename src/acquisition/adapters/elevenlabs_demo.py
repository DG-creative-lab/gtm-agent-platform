"""Opt-in ElevenLabs rehearsal adapter. One POST, bounded replies, local receipt recovery."""
import base64
import hashlib
import json
import os
from pathlib import Path
from re import fullmatch
from secrets import token_hex
import urllib.error
import urllib.request

from acquisition.contracts import canonical, digest
from acquisition.youtube import (DEMO_ADMISSION, YouTubeError, demo_provider, demo_input_bytes,
                                 measurement_check, measurement_time)
from .demo_task_fixture import WavDemoVerifier


BASE = 'https://api.elevenlabs.io'
MAX_AUDIO = 1_000_000


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class ElevenLabsHTTP:
    def __init__(self, timeout=20):
        if type(timeout) not in (int, float) or not 0 < timeout <= 20:
            raise ValueError('Use a bounded provider timeout')
        self.timeout = timeout
        self.opener = urllib.request.build_opener(NoRedirect())

    def request(self, method, path, key, body, limit):
        message = urllib.request.Request(BASE + path, data=body, method=method,
            headers={'xi-api-key': key, 'Content-Type': 'application/json', 'Accept': 'audio/wav' if method == 'POST' else 'application/json'})
        try:
            with self.opener.open(message, timeout=self.timeout) as response:
                headers = {k: response.headers.get(k) for k in ('request-id', 'character-cost', 'content-type')}
                data = response.read(limit + 1)
                return response.status, headers, data if len(data) <= limit else None
        except urllib.error.HTTPError as error:
            status = error.code
            headers = {k: error.headers.get(k) for k in ('request-id', 'character-cost', 'content-type')}
            error.close()
            return status, headers, b''
        except (urllib.error.URLError, OSError, TimeoutError):
            # Neither provider echoes, URLs nor credential-bearing exceptions are retained.
            return None, {}, None


class ElevenLabsDemoProvider:
    def __init__(self, *, account, connection_id, connection_generation, voice_id, receipt_directory,
                 api_key=None, clock, transport=None):
        self._descriptor = demo_provider({'mode': 'external_rehearsal', 'provider': 'elevenlabs-tts/v1',
            'account': account, 'connection_id': connection_id, 'connection_generation': connection_generation,
            'model_id': 'eleven_flash_v2_5', 'voice_id': voice_id, 'output_format': 'wav_16000'})
        if api_key is not None and (type(api_key) is not str or not 1 <= len(api_key) <= 4096
                                    or not all(33 <= ord(c) <= 126 for c in api_key)):
            raise YouTubeError('demo_connection_unavailable', 'Demo connection unavailable')
        self._key, self.clock = api_key, clock
        self.directory = Path(receipt_directory).resolve()
        self.transport = transport or ElevenLabsHTTP()
        self._prepared_key = None

    def descriptor(self):
        return dict(self._descriptor)

    def wire(self, text):
        demo_input_bytes(text)
        return canonical({'text': text, 'model_id': self._descriptor['model_id'],
                          'voice_settings': {'stability': 0.5, 'similarity_boost': 0.75,
                                             'style': 0, 'use_speaker_boost': True, 'speed': 1}}).encode('utf-8')

    def request_hash(self, text):
        return digest({'method': 'POST', 'url': BASE + self.path(),
                       'body_sha256': hashlib.sha256(self.wire(text)).hexdigest()})

    def path(self):
        return '/v1/text-to-speech/' + self._descriptor['voice_id'] + '?output_format=wav_16000&enable_logging=true'

    def prepare(self):
        measurement_check(self._key is not None, 'demo_connection_unavailable')
        try:
            status, _, data = self.transport.request('GET', '/v1/user', self._key, None, 64000)
        except Exception:
            raise YouTubeError('demo_connection_unavailable', 'Demo connection unavailable') from None
        measurement_check(status == 200 and type(data) is bytes, 'demo_connection_unavailable')
        try:
            account = json.loads(data)['workspace_id']
        except (ValueError, KeyError, TypeError):
            raise YouTubeError('demo_connection_unavailable', 'Demo connection unavailable') from None
        measurement_check(account == self._descriptor['account'], 'demo_provider_account_mismatch')
        self._prepared_key = hashlib.sha256(self._key.encode()).hexdigest()

    def paths(self, job):
        measurement_check(job.get('funding_version') == DEMO_ADMISSION and job['provider'] == self.descriptor(),
                          'demo_provider_binding_mismatch')
        measurement_check(type(job['id']) is str and fullmatch(r'ytmj_[0-9a-f]{32}', job['id']), 'invalid_demo_job')
        key = digest({'organization': job['binding']['organization'], 'profile_id': job['binding']['profile_id'],
                      'account': self._descriptor['account'], 'job_id': job['id']})
        return self.directory / (key + '.claim'), self.directory / (key + '.receipt')

    @staticmethod
    def unknown(job, diagnostic='provider_request_failed'):
        return {'job_id': job['id'], 'receipt_id': 'uncertain-' + job['id'], 'status': 'unknown',
                'occurred_at_ms': job['requested_at_ms'], 'content': None,
                'provider_metadata': {'request_sha256': job['request_sha256'], 'request_id': None,
                    'http_status': None, 'reported_credits': None, 'diagnostic_code': diagnostic}}

    @staticmethod
    def read_file(path):
        with path.open('rb') as source:
            raw = source.read(1_500_001)
        if len(raw) > 1_500_000:
            raise ValueError('Receipt exceeds its bound')
        return json.loads(raw)

    @staticmethod
    def claim_payload(job):
        return {'schema': 'elevenlabs-demo-intent/v1', 'job_sha256': digest(job),
                'request_sha256': job['request_sha256']}

    def submit(self, job, text):
        claim_path, receipt_path = self.paths(job)
        if claim_path.exists() or receipt_path.exists():
            return self.observe(job)
        measurement_check(self._key is not None and self._prepared_key == hashlib.sha256(self._key.encode()).hexdigest(),
                          'demo_connection_unavailable')
        body = self.wire(text)
        measurement_check(self.request_hash(text) == job['request_sha256']
                          and digest({'task_version': job['task_version'], 'text': text}) == job['input_sha256']
                          and demo_input_bytes(text) == job['reserved_input_bytes'], 'demo_wire_request_mismatch')
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            fd = os.open(claim_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            return self.observe(job)
        with os.fdopen(fd, 'wb') as target:
            target.write(canonical(self.claim_payload(job)).encode())
            target.flush()
            os.fsync(target.fileno())
        try:
            status, headers, content = self.transport.request('POST', self.path(), self._key, body, MAX_AUDIO)
            response = self.response(job, status, headers, content)
        except Exception:
            response = self.unknown(job)
        payload = self.claim_payload(job) | {'response': response | {
            'content': base64.b64encode(response['content']).decode() if response['content'] is not None else None}}
        envelope = {'payload': payload, 'sha256': digest(payload)}
        temporary = receipt_path.with_suffix('.pending-' + token_hex(8))
        try:
            with os.fdopen(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'wb') as target:
                target.write(canonical(envelope).encode())
                target.flush()
                os.fsync(target.fileno())
            os.link(temporary, receipt_path)
        finally:
            temporary.unlink(missing_ok=True)
        return response

    def response(self, job, status, headers, content):
        value = self.unknown(job)
        metadata = value['provider_metadata']
        metadata['http_status'] = status if type(status) is int and 100 <= status <= 599 else None
        request_id = headers.get('request-id')
        if type(request_id) is str and fullmatch(r'[A-Za-z0-9_-]{1,128}', request_id):
            value['receipt_id'] = metadata['request_id'] = request_id
        credits = headers.get('character-cost')
        if type(credits) is str and len(credits) <= 16 and fullmatch(r'[0-9]{1,9}(?:\.[0-9]{1,6})?', credits):
            metadata['reported_credits'] = credits
        if status is None:
            metadata['diagnostic_code'] = 'provider_request_failed'
        elif status != 200:
            metadata['diagnostic_code'] = 'provider_http_' + str(status)
        elif content is None or type(content) is bytes and len(content) > MAX_AUDIO:
            metadata['diagnostic_code'] = 'provider_response_too_large'
        elif metadata['request_id'] is None:
            metadata['diagnostic_code'] = 'provider_receipt_missing'
        elif type(content) is not bytes:
            metadata['diagnostic_code'] = 'provider_invalid_response'
        else:
            try:
                WavDemoVerifier().verify(content, output_format=job['provider']['output_format'])
            except (ValueError, TypeError):
                # An error body must not become a retained audio payload, even on HTTP 200.
                metadata['diagnostic_code'] = 'provider_output_unverified'
                return value
            metadata['diagnostic_code'] = 'response_received'
            value.update(status='succeeded', content=content,
                         occurred_at_ms=measurement_time(int(self.clock() * 1000)))
        return value

    def observe(self, job):
        claim_path, receipt_path = self.paths(job)
        if not claim_path.exists():
            return self.unknown(job, 'provider_receipt_missing')
        try:
            expected = self.claim_payload(job)
            measurement_check(self.read_file(claim_path) == expected, 'demo_receipt_binding_mismatch')
            if not receipt_path.exists():
                return self.unknown(job, 'provider_receipt_missing')
            envelope = self.read_file(receipt_path)
            payload = envelope['payload']
            measurement_check(digest(payload) == envelope['sha256']
                              and all(payload[k] == v for k, v in expected.items()), 'demo_receipt_binding_mismatch')
            result = payload['response']
            return result | {'content': base64.b64decode(result['content'], validate=True)
                             if result['content'] is not None else None}
        except (OSError, ValueError, KeyError, TypeError):
            raise YouTubeError('demo_receipt_unavailable', 'Saved demo receipt unavailable') from None
