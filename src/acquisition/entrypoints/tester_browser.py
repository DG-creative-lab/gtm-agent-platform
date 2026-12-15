"""Explicit installed local/test browser startup. No provisioning or native roles."""
import argparse
import json


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', required=True)
    parser.add_argument('--check', action='store_true', help='Validate configuration, TLS/server, package provenance and native binding; remote store opening requires connectivity; excludes current human access and issuer/access/session-service health')
    args = parser.parse_args()
    try:
        from acquisition.tester_configuration import load_configuration
        from acquisition.bootstrap import build_installed_tester_browser
        settings, secrets = load_configuration(args.config)
        from acquisition.tester_server import validate_listener
        validate_listener(settings['listen'])
        app = build_installed_tester_browser(settings, secrets)
        if args.check:
            from acquisition.tester_server import installed_identity
            print(json.dumps({'profile':'acquisition-installed-browser.v1','environment':settings['environment'],
                'native_binding':'verified','tls_listener':'validated','server_dependency':'uvicorn==0.37.0',
                'current_human_access':'not_checked',
                'storage_kind':'libsql-hrana-v3' if settings['schema_version']==2 else 'sqlite',
                'network_availability':'native_store_checked' if settings['schema_version']==2 else 'not_checked',
                **installed_identity(gateplane_packages=app.identity_app.package_provenance)}))
            return
        from acquisition.tester_server import serve
        serve(app, settings['listen'])
    except Exception:
        parser.exit(2, 'Tester startup unavailable: verify the explicit configuration, provisioned binding and pinned private packages.\n')


if __name__ == '__main__': main()
