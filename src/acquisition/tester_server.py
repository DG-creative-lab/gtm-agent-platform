"""Technical server lifecycle; accepts an already composed application."""


def serve(app, listener):
    import uvicorn
    uvicorn.run(app, host=listener['host'], port=listener['port'],
        ssl_certfile=listener['certfile'], ssl_keyfile=listener['keyfile'],
        access_log=False, log_level='error', proxy_headers=False, lifespan='on')
