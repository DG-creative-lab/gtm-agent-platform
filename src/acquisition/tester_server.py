"""Technical server lifecycle; accepts an already composed application."""


def validate_listener(listener):
    import ssl
    import uvicorn
    if uvicorn.__version__ != '0.37.0' or not callable(uvicorn.run):
        raise ValueError('Install the pinned tester server dependency')
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    def no_interactive_password():
        raise ValueError('Use an unencrypted operator-owned server key')
    context.load_cert_chain(listener['certfile'], listener['keyfile'], password=no_interactive_password)


def serve(app, listener):
    import uvicorn
    validate_listener(listener)
    uvicorn.run(app, host=listener['host'], port=listener['port'],
        ssl_certfile=listener['certfile'], ssl_keyfile=listener['keyfile'],
        access_log=False, log_level='error', proxy_headers=False, lifespan='on',
        timeout_graceful_shutdown=5)


def installed_identity(*, gateplane_packages):
    import json
    from pathlib import Path
    import sys
    source = json.loads((Path(__file__).resolve().parent / '_assets/source_manifest.json').read_text())
    return {'source_commit':source['source_commit'], 'gateplane_packages':gateplane_packages,
        'native_gateplane_modules_loaded':any(n.split('.')[0] in {'apps','packages','sqlalchemy','boto3'} for n in sys.modules)}
