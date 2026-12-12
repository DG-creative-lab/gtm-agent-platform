"""Technical server lifecycle; accepts an already composed application."""


def serve(app, listener):
    import uvicorn
    uvicorn.run(app, host=listener['host'], port=listener['port'],
        ssl_certfile=listener['certfile'], ssl_keyfile=listener['keyfile'],
        access_log=False, log_level='error', proxy_headers=False, lifespan='on',
        timeout_graceful_shutdown=5)


def installed_identity():
    import json
    from pathlib import Path
    import sys
    source = json.loads((Path(__file__).resolve().parent / '_assets/source_manifest.json').read_text())
    return {'source_commit':source['source_commit'],
        'native_gateplane_modules_loaded':any(n.split('.')[0] in {'apps','packages','sqlalchemy','boto3'} for n in sys.modules)}
