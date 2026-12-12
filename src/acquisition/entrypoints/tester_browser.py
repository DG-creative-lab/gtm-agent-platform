"""Explicit installed local/test browser startup. No provisioning or native roles."""
import argparse
import json


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', required=True)
    parser.add_argument('--check', action='store_true', help='Validate configuration, installed versions and native binding; does not attest current human access')
    args = parser.parse_args()
    try:
        from acquisition.tester_configuration import load_configuration
        from acquisition.bootstrap import build_installed_tester_browser
        settings, secrets = load_configuration(args.config)
        app = build_installed_tester_browser(settings, secrets)
        if args.check:
            from acquisition.tester_server import installed_identity
            print(json.dumps({'profile':'acquisition-installed-browser.v1','environment':settings['environment'],
                'native_binding':'verified','current_human_access':'not_checked', **installed_identity()}))
            return
        from acquisition.tester_server import serve
        serve(app, settings['listen'])
    except Exception:
        parser.exit(2, 'Tester startup unavailable: verify the explicit configuration, provisioned binding and pinned private packages.\n')


if __name__ == '__main__': main()
