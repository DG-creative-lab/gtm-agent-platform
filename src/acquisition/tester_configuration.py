"""Trusted operator configuration, never browser input or an identity authority."""
import json
import os
from pathlib import Path
import re
from urllib.parse import urlsplit


def load_configuration(path):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result: raise ValueError('Duplicate configuration field')
            result[key] = value
        return result
    with Path(path).open('rb') as stream:
        raw = stream.read(65537)
    if len(raw) > 65536: raise ValueError('Configuration is too large')
    value = json.loads(raw, object_pairs_hook=unique,
        parse_constant=lambda _: (_ for _ in ()).throw(ValueError('Nonfinite configuration')))
    if type(value) is not dict or type(value.get('schema_version')) is not int or value['schema_version'] not in {1,2}:
        raise ValueError('Unsupported tester configuration version')
    remote=value['schema_version']==2
    required = {'schema_version','environment','binding','gateplane_origin','profile','control_client_id','secrets','listen'} | ({'storage'} if remote else {'database'})
    if set(value) - (required | {'ca_file'}) or not required <= value.keys():
        raise ValueError('Use the exact tester configuration profile')
    if value['environment'] not in {'local','development','test'} or os.environ.get('APP_ENV') != value['environment']:
        raise ValueError('Select the same explicit local/test APP_ENV and configuration environment')
    if remote:
        storage=value['storage']
        if type(storage) is not dict or set(storage) != {'kind','url'} or storage['kind'] != 'libsql-hrana-v3' or type(storage['url']) is not str or not 1 <= len(storage['url']) <= 2048:
            raise ValueError('Select the explicit remote intake storage profile')
        target=urlsplit(storage['url'])
        if target.scheme not in {'https','libsql'} or not target.hostname or target.username or target.password or target.port is not None or target.path not in {'','/'} or target.query or target.fragment:
            raise ValueError('Select an explicit remote database origin without embedded credentials')
    elif not Path(value['database']).is_absolute() or not Path(value['database']).is_file():
        raise ValueError('Select an existing explicitly provisioned absolute database path')
    if 'ca_file' in value and (not Path(value['ca_file']).is_absolute() or not Path(value['ca_file']).is_file()):
        raise ValueError('Use an existing absolute trusted CA path')
    origin = urlsplit(value['gateplane_origin'])
    if origin.scheme != 'https' or not origin.hostname or origin.username or origin.password or origin.path not in {'','/'} or origin.query or origin.fragment:
        raise ValueError('Pin an HTTPS Gateplane origin')
    listen = value['listen']
    if type(listen) is not dict or set(listen) != {'host','port','certfile','keyfile'} or listen['host'] != '127.0.0.1' or type(listen['port']) is not int or not 1024 <= listen['port'] <= 65535:
        raise ValueError('Select the explicit loopback HTTPS listener')
    for name in ('certfile','keyfile'):
        if not Path(listen[name]).is_absolute() or not Path(listen[name]).is_file():
            raise ValueError('Existing absolute HTTPS certificate/key paths required')
    names = {'human_client_secret','control_client_secret','redis_url','redis_encryption_key'} | ({'database_token'} if remote else set())
    if type(value['secrets']) is not dict or set(value['secrets']) != names:
        raise ValueError('Use explicit secret environment references')
    secrets = {}
    for name, variable in value['secrets'].items():
        if type(variable) is not str or not re.fullmatch(r'[A-Z][A-Z0-9_]{0,127}', variable):
            raise ValueError('Use bounded secret environment variable names')
        secret = os.environ.get(variable)
        if not secret or len(secret) > 8192: raise ValueError('A required secret is unavailable')
        secrets[name] = secret
    redis = urlsplit(secrets['redis_url'])
    if (redis.scheme not in {'redis','rediss'} or not redis.hostname or redis.query or redis.fragment
        or redis.scheme == 'redis' and redis.hostname not in {'127.0.0.1','localhost'}):
        raise ValueError('Use TLS Redis or a disposable loopback session store')
    return value, secrets
