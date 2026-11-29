"""Narrow Gateplane v1 human workspace consumer, over the opt-in v2 HTTP routes.

No JWT decoding, membership cache, login implementation or automatic HTTP retry.
Replace this transport with the private client once its reviewed wheel is ready.
"""
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from http.client import HTTPConnection, HTTPSConnection
import json
import math
import re
import secrets
import time
from urllib.parse import urlsplit
from uuid import UUID

from acquisition.application import (AccessDenied, AccessUnavailable, InvalidCredential,
                                     operation_spec)
from acquisition.contracts import Conflict, canonical, digest


def strict_json(raw):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError('Duplicate JSON field')
            result[key] = value
        return result
    return json.loads(raw, object_pairs_hook=pairs,
                      parse_constant=lambda _: (_ for _ in ()).throw(ValueError('Nonfinite JSON')))


def identifier(value):
    if type(value) is not str or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:-]{0,127}', value):
        raise ValueError('Use a bounded access identifier')
    return value


def utc(value):
    if type(value) is not str or not re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ', value):
        raise ValueError('Use an exact UTC access timestamp')
    return datetime.strptime(value, '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=timezone.utc).timestamp()


def credential(value):
    if type(value) is not str or not 1 <= len(value) <= 16384 or not re.fullmatch(r'[A-Za-z0-9._~+/=-]+', value):
        raise InvalidCredential('A current upstream access credential is required')
    return value


@dataclass(frozen=True)
class TesterBinding:
    application_id: str
    tenant_id: str
    installation_id: str
    workspace_id: str
    organization: str
    store_id: str
    issuer: str
    attester_id: str
    source: str

    def __post_init__(self):
        for name in ('tenant_id', 'installation_id', 'workspace_id'):
            if str(UUID(getattr(self, name))) != getattr(self, name):
                raise ValueError('Use explicit canonical Gateplane scope UUIDs')
        for name in ('application_id', 'organization', 'store_id', 'attester_id', 'source'):
            identifier(getattr(self, name))
        if self.organization in {'local-conversations', 'local-operator'}:
            raise ValueError('Tester access cannot select the seeded local operator scope')
        parsed = urlsplit(self.issuer)
        if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError('Pin the trusted upstream HTTPS issuer')

    def scope(self):
        return {k: getattr(self, k) for k in ('application_id', 'tenant_id', 'installation_id', 'workspace_id')}

    def subject(self):
        # The native resource is the explicitly provisioned workspace data scope.
        # Individual IDs/revisions and user inputs stay in the exact input hash.
        return {'profile': 'acquisition-workspace-subject.v1', **asdict(self)}


class GateplaneHTTP:
    def __init__(self, endpoint, control_credential, *, environment, clock=time.monotonic):
        if environment not in {'local', 'development', 'test'}:
            raise ValueError('Gateplane tester access is restricted to local/test composition')
        parsed = urlsplit(endpoint)
        if (parsed.scheme not in {'https', 'http'} or not parsed.hostname or parsed.username or parsed.password
                or parsed.path not in {'', '/'} or parsed.query or parsed.fragment
                or (parsed.scheme == 'http' and parsed.hostname != '127.0.0.1')):
            raise ValueError('Pin an HTTPS Gateplane origin or explicit loopback test origin')
        self.endpoint, self.control_credential, self.clock = parsed, control_credential, clock

    def post(self, path, payload):
        # Server configuration selects the destination and service proof. The
        # human token cannot select issuer, keys, URL, role or installation.
        connection = None
        try:
            started = self.clock()
            control = credential(self.control_credential())
            body = canonical(payload).encode()
            if len(body) > 32768:
                raise ValueError('Gateplane request exceeds its bounded wire profile')
            cls = HTTPSConnection if self.endpoint.scheme == 'https' else HTTPConnection
            connection = cls(self.endpoint.hostname, self.endpoint.port, timeout=3)
            connection.request('POST', path, body, {'Authorization': 'Bearer ' + control,
                'Content-Type': 'application/json', 'Accept': 'application/json'})
            sock = connection.sock
            remaining = started + 3 - self.clock()
            if remaining <= 0:
                raise TimeoutError()
            sock.settimeout(remaining)
            response = connection.getresponse()
            chunks, size = [], 0
            while True:
                if response.isclosed():
                    break
                remaining = started + 3 - self.clock()
                if remaining <= 0:
                    raise TimeoutError()
                sock.settimeout(remaining)
                chunk = response.read1(min(65536, 1_048_577 - size))
                if not chunk:
                    break
                chunks.append(chunk)
                size += len(chunk)
                if size > 1_048_576:
                    raise ValueError('Oversized authority response')
            if response.status == 401:
                raise InvalidCredential('The upstream credential is no longer valid')
            if response.status == 403:
                raise AccessDenied('Current workspace access is required')
            if response.status == 409:
                raise Conflict('Gateplane request binding or resource revision changed')
            if response.status != 200 or response.getheader('Content-Type', '').split(';')[0] != 'application/json':
                raise ValueError('Unsupported authority response')
            if self.clock() >= started + 3:
                raise TimeoutError()
            return strict_json(b''.join(chunks).decode('utf-8'))
        except (AccessDenied, Conflict):
            raise
        except Exception:
            # Never reflect credentials, native payloads or provider exceptions.
            raise AccessUnavailable('Current access authority is unavailable') from None
        finally:
            if connection is not None:
                connection.close()


class GateplaneAuthority:
    def __init__(self, binding: TesterBinding, http: GateplaneHTTP, *, clock=time.time, monotonic=time.monotonic):
        self.binding, self.http, self.clock, self.monotonic = binding, http, clock, monotonic

    def scope_id(self, principal):
        return digest({'binding': self.binding.subject(), 'actor': principal['actor']})

    def context(self, token, capability):
        token = credential(token)
        started = self.monotonic()
        value = self.http.post('/api/v2/access/workspace-context', {
            'schema_version': 1, 'actor_evidence': {'kind': 'human', 'subject_token': token},
            'capability': capability, 'workspace_id': self.binding.workspace_id})
        try:
            if (type(value) is not dict or set(value) != {'schema_version', 'application_id', 'tenant_id',
                    'installation_id', 'workspace_id', 'actor', 'external_identity', 'session_id', 'credential_expires_at'}
                    or type(value['schema_version']) is not int or value['schema_version'] != 1
                    or any(value[k] != v for k, v in self.binding.scope().items())):
                raise ValueError()
            actor = value['actor']
            if (type(actor) is not dict or set(actor) != {'kind', 'principal_id', 'delegator_id', 'grant_id'}
                    or actor != {'kind': 'human', 'principal_id': identifier(actor['principal_id']),
                                 'delegator_id': None, 'grant_id': None}):
                raise ValueError()
            identity = value['external_identity']
            if (type(identity) is not dict or set(identity) != {'issuer', 'subject'}
                    or identity['issuer'] != self.binding.issuer or type(identity['subject']) is not str
                    or not 1 <= len(identity['subject']) <= 256):
                raise ValueError()
            identifier(value['session_id'])
            if utc(value['credential_expires_at']) <= self.clock() or self.monotonic() >= started + 5:
                raise ValueError()
        except (ValueError, TypeError, KeyError):
            raise AccessUnavailable('Unusable current workspace context') from None
        return value

    def authorize(self, token, principal, operation, arguments, effect):
        capability, expected_effect = operation_spec(operation, arguments)
        if effect != expected_effect:
            raise AccessDenied('Unsupported effect')
        started = self.monotonic()
        token = credential(token)
        if utc(principal['credential_expires_at']) <= self.clock():
            raise InvalidCredential('The upstream credential expired')
        subject_hash = 'sha256:' + digest(self.binding.subject())
        input_hash = 'sha256:' + digest({'profile': 'acquisition-tester-input.v1',
            'actor': principal['actor'], 'operation': operation, 'arguments': arguments})
        payload = arguments.get('payload', {})
        native_key = payload.get('request_id') if type(payload) is dict else None
        # Gateplane binds keys per installation; native outcome journals also
        # distinguish register/import/finalize. Preserve both scope boundaries.
        key = digest({'profile': 'acquisition-tester-key.v2', 'workspace_binding': subject_hash,
                      'actor': principal['actor'], 'operation': operation,
                      'native_operation': arguments['operation'] if operation == 'outcomes.command' else None,
                      'key': native_key if native_key is not None else input_hash})
        reference = 'tester_' + secrets.token_urlsafe(24)
        request = {'schema_version': 1, **self.binding.scope(), 'request_id': reference,
            'correlation_id': reference, 'idempotency_key': key,
            'actor_evidence': {'kind': 'human', 'subject_token': token},
            'capability': capability, 'target': {'namespace': 'acquisition', 'type': 'workspace',
                                                'id': self.binding.workspace_id},
            'facts': {'attester_id': self.binding.attester_id, 'source': self.binding.source,
                'resource_version': subject_hash, 'observed_at': datetime.fromtimestamp(self.clock(), timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
                'owner_tenant_id': self.binding.tenant_id, 'workspace_id': self.binding.workspace_id,
                'attributes': {}},
            'input_hash': input_hash, 'subject_hash': subject_hash, 'effect': effect, 'run_id': None}
        value = self.http.post('/api/v2/access/decisions', request)
        try:
            expected = {'schema_version', 'application_id', 'installation_id', 'tenant_id', 'workspace_id',
                'request_id', 'correlation_id', 'decision_id', 'actor', 'outcome', 'reason', 'target',
                'input_hash', 'subject_hash', 'authority_versions', 'checked_at', 'valid_until', 'valid_for_ms', 'obligations'}
            if type(value) is not dict or set(value) != expected or type(value['schema_version']) is not int or value['schema_version'] != 1:
                raise ValueError()
            for k in (*self.binding.scope(), 'request_id', 'correlation_id', 'target', 'input_hash', 'subject_hash'):
                if value[k] != request[k]:
                    raise ValueError()
            if value['actor'] != principal['actor']:
                raise ValueError()
            identifier(value['decision_id']); identifier(value['reason'])
            if value['outcome'] in {'deny', 'approval_required'}:
                raise AccessDenied('The requested tester operation is not currently permitted')
            if value['outcome'] != 'allow':
                raise ValueError()
            obligations = ['product.verify_current_resource.v1']
            if effect == 'write':
                obligations.append('product.enforce_business_approval.v1')
            if type(value['obligations']) is not list or sorted(value['obligations']) != sorted(obligations):
                raise ValueError()
            versions = value['authority_versions']
            if type(versions) is not dict or set(versions) != {'principal', 'tenant_membership', 'installation',
                    'workspace_membership', 'policy', 'configuration', 'grant', 'parent_grants'}:
                raise ValueError()
            for k in ('principal', 'tenant_membership', 'installation', 'workspace_membership', 'policy', 'configuration'):
                identifier(versions[k])
            if versions['policy'] != 'human-workspace-' + effect + '.v1':
                raise ValueError()
            if versions['grant'] is not None or versions['parent_grants'] != {}:
                raise ValueError()
            checked, expires, now = utc(value['checked_at']), utc(value['valid_until']), self.clock()
            remaining = value['valid_for_ms']
            if (not math.isfinite(now) or not 0 <= now - checked <= 5 or not checked < expires <= checked + 5
                    or type(remaining) is not int or not 1 <= remaining <= 5000
                    or now >= min(expires, utc(principal['credential_expires_at']))
                    or self.monotonic() >= started + min(5, remaining / 1000)):
                raise ValueError()
        except AccessDenied:
            raise
        except (ValueError, TypeError, KeyError):
            raise AccessUnavailable('Unusable current access decision') from None
        deadline = started + min(5, remaining / 1000)
        expiry = min(expires, utc(principal['credential_expires_at']))
        def require_current():
            if self.monotonic() >= deadline or self.clock() >= expiry:
                raise AccessUnavailable('The access decision expired before use')
        return require_current
