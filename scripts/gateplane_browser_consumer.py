"""Owned by check_gateplane_consumer --browser, never an installed auth adapter.

Composes reviewed public interfaces from two explicit source pins only for a
repeatable disposable proof. No deployed identity, data or provider is selected.
"""

import asyncio
from dataclasses import asdict
from contextlib import closing
import sqlite3
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import os
from pathlib import Path
import ssl
import subprocess
import sys
import threading
import time
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]


def source_fingerprints():
    return {
        str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
        for folder in (
            "src",
            "frontend/src",
            "frontend/scripts",
            "scripts",
            "frontend/dist",
        )
        for p in sorted((ROOT / folder).rglob("*"))
        if p.is_file() and "__pycache__" not in p.parts
    }


async def prove_browser(
    gateplane, output, temp, gateplane_commit, *, installed_python=None, remote_intake_fixture=False
):
    source = source_fingerprints()
    sys.path[:0] = [str(gateplane), str(ROOT / "src")]
    from cryptography.fernet import Fernet
    from fastapi import FastAPI
    import httpx
    from redis.asyncio import Redis
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from sqlalchemy.pool import NullPool
    import uvicorn
    from apps.reference_bff.main import create_backend
    from apps.core_api.product_context import (
        register_product_context,
        register_workspace_context,
    )
    from apps.core_api.read_decisions import register_human_decisions
    from contracts.issuer_reference.keycloak import Keycloak
    from contracts.issuer_reference.principal_fixture import (
        principal_database,
        seed_principal,
        seed_workspace_authority,
    )
    from packages.core_adapters.auth.browser_oidc_client import AuthlibBrowserProvider
    from packages.core_adapters.auth.browser_context_client import HTTPBrowserContext
    from packages.core_adapters.auth.redis_browser_sessions import RedisBrowserSessions
    from packages.core_adapters.auth.upstream_credentials import (
        UpstreamProductCallerVerifier,
    )
    from packages.core_adapters.repositories.upstream_principal_repository import (
        UpstreamPrincipalRepository,
    )
    from packages.core_adapters.repositories.native_attester_repository import (
        NativeAttesterRepository,
    )
    from packages.core_domains.entities.application import ApplicationRegistration
    from packages.core_domains.entities.browser_session import (
        BrowserProfile,
        BrowserInvalid,
        BrowserDenied,
        BrowserUnavailable,
    )
    from packages.core_domains.entities.product_principal import ControlBindingSpec
    from packages.core_domains.entities.resource_attestation import NativeAttesterSpec
    from packages.core_domains.entities.read_decision import HumanReadPolicy, ReadRule
    from packages.core_domains.entities.write_decision import (
        HumanWritePolicy,
        WriteRule,
    )
    from packages.core_domains.entities.upstream_credentials import (
        HumanTokenProfile,
        ControlTokenProfile,
    )
    from acquisition.adapters.gateplane import TesterBinding
    from acquisition.application import (
        AccessWindow,
        InvalidCredential,
        AccessDenied,
        AccessUnavailable,
    )
    from acquisition.bootstrap import (
        build_database,
        provision_tester_access,
        build_tester_workspace,
    )

    if not installed_python:
        assert (ROOT / "frontend/dist/tester.html").is_file(), "Build frontend first"
    logging.getLogger("httpx").setLevel(logging.WARNING)
    loop = asyncio.get_running_loop()

    # Only the trusted composition bridges async BFF proof to native sync workers.
    # It holds no identity registry, session cache, token refresh or fallback.
    class ConsumerSessions:
        def __init__(self, proofs):
            self.proofs = proofs

        def call(self, coroutine):
            future = asyncio.run_coroutine_threadsafe(coroutine, loop)
            try:
                return future.result(3)
            except BrowserInvalid:
                raise InvalidCredential() from None
            except BrowserDenied:
                raise AccessDenied() from None
            except (BrowserUnavailable, TimeoutError):
                future.cancel()
                raise AccessUnavailable() from None

        def resolve(self, cookie, csrf):
            return self.call(self.proofs.resolve(cookie, csrf))

        def check(self, proof):
            window = self.call(self.proofs.check(proof))
            return AccessWindow(
                window.expires_at, window.deadline, time.time, time.monotonic
            )

    # The fixture itself generates all client secrets and deletes its issuer.
    with Keycloak() as issuer, principal_database() as url:
        endpoints = issuer.verifier().endpoints
        service_client = issuer.admin("GET", "/clients?clientId=gateplane-control")[0]
        service_subject = issuer.admin(
            "GET", "/clients/" + service_client["id"] + "/service-account-user"
        )["id"]
        human_subject = issuer.admin(
            "GET", "/users?username=reference-human&exact=true"
        )[0]["id"]
        ids = seed_principal(url, issuer.issuer, human_subject)
        seed_workspace_authority(url, ids)
        caps = ["acquisition:intake.read.v1", "acquisition:intake.write.v1"]
        app_profile = ApplicationRegistration(
            "acquisition",
            issuer.issuer,
            "acquisition-bff",
            "acquisition-api",
            ("https://localhost:18768/callback",),
            ("https://localhost:18768/callback",),
            ("https://localhost:18768",),
            tuple(caps),
        )
        profile = BrowserProfile(
            app_profile,
            endpoints["authorization_endpoint"],
            endpoints["token_endpoint"],
            endpoints["jwks_uri"],
            endpoints["end_session_endpoint"],
            app_profile.redirect_uris[0],
            app_profile.logout_uris[0],
            "acquisition-proof-" + uuid4().hex,
        )
        tls = ssl.create_default_context(cafile=str(issuer.certificate))
        engine = create_async_engine(
            url.set(drivername="postgresql+asyncpg"), poolclass=NullPool
        )
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        redis = Redis(
            host="127.0.0.1",
            port=int(os.environ.get("REDIS_PORT", "6379")),
            decode_responses=True,
        )
        key = Fernet.generate_key()
        store = RedisBrowserSessions(redis, profile.digest, key)
        server = None
        bridge = None
        browser = None
        consumer = None
        wire = None
        installed_identity = None
        consumer_starts = []
        try:
            await store.ready()
            async with sessions.begin() as db:
                control_binding = await UpstreamPrincipalRepository(db).bind(
                    ControlBindingSpec(
                        ids.tenant_b,
                        ids.install_b,
                        "acquisition",
                        issuer.issuer,
                        service_subject,
                        "gateplane-control",
                        "local-service-r1",
                        "local-human-r1",
                        "fixture:acquisition-browser",
                    ),
                    ids.human,
                )
                await NativeAttesterRepository(db).bind(
                    NativeAttesterSpec(
                        control_binding.id,
                        "gtm-tester",
                        "gtm-native-db",
                        "acquisition",
                        "fixture:acquisition-browser",
                    ),
                    ids.human,
                )
                for table in (
                    "registered_applications",
                    "application_installations",
                    "application_memberships",
                ):
                    await db.execute(
                        text(f"UPDATE {table} SET capabilities=CAST(:caps AS jsonb)"),
                        {"caps": json.dumps(caps)},
                    )
                await db.execute(
                    text(
                        "UPDATE application_memberships SET direct_capabilities=CAST(:caps AS jsonb)"
                    ),
                    {"caps": json.dumps(caps)},
                )
            human = HumanTokenProfile(
                app_profile,
                endpoints["jwks_uri"],
                endpoints["introspection_endpoint"],
                "gateplane-verifier",
                "local-human-r1",
            )
            control = ControlTokenProfile(
                issuer.issuer,
                endpoints["jwks_uri"],
                endpoints["introspection_endpoint"],
                "gateplane-control",
                service_subject,
                "local-service-r1",
            )
            async with UpstreamProductCallerVerifier(
                human,
                control,
                human_secret=issuer.secrets["gateplane-verifier"],
                control_secret=issuer.secrets["gateplane-control"],
                tls_context=tls,
            ) as verifier:
                gateway = FastAPI()
                register_product_context(gateway, verifier, session_scope=sessions)
                register_workspace_context(gateway, verifier, session_scope=sessions)
                register_human_decisions(
                    gateway,
                    verifier,
                    session_scope=sessions,
                    read_policy=HumanReadPolicy(
                        (
                            ReadRule(
                                "acquisition",
                                caps[0],
                                "acquisition",
                                "workspace",
                                "acquisition-tester-input.v1",
                                "acquisition-workspace-subject.v1",
                            ),
                        )
                    ),
                    write_policy=HumanWritePolicy(
                        (
                            WriteRule(
                                "acquisition",
                                caps[1],
                                "acquisition",
                                "workspace",
                                "acquisition-tester-input.v1",
                                "acquisition-workspace-subject.v1",
                                False,
                            ),
                        )
                    ),
                )

                async def dispatch(path, headers, body):
                    async with httpx.AsyncClient(
                        transport=httpx.ASGITransport(app=gateway),
                        base_url="https://gateplane.test",
                    ) as client:
                        return await client.post(path, headers=headers, content=body)

                class Bridge(BaseHTTPRequestHandler):
                    def log_message(self, *args):
                        pass

                    def do_POST(self):
                        size = int(self.headers.get("Content-Length", "0"))
                        if size > 32768:
                            self.send_error(413)
                            return
                        response = asyncio.run_coroutine_threadsafe(
                            dispatch(
                                self.path, dict(self.headers), self.rfile.read(size)
                            ),
                            loop,
                        ).result(10)
                        self.send_response(response.status_code)
                        self.send_header("Content-Type", "application/json")
                        self.send_header("Content-Length", str(len(response.content)))
                        self.end_headers()
                        self.wfile.write(response.content)

                bridge = ThreadingHTTPServer(("127.0.0.1", 0), Bridge)
                if installed_python:
                    wire_tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                    wire_tls.load_cert_chain(
                        str(issuer.certificate), str(issuer.directory / "tls.key")
                    )
                    bridge.socket = wire_tls.wrap_socket(
                        bridge.socket, server_side=True
                    )
                thread = threading.Thread(target=bridge.serve_forever, daemon=True)
                thread.start()
                provider = AuthlibBrowserProvider(
                    profile,
                    client_secret=issuer.secrets["acquisition-bff"],
                    control_client_id="gateplane-control",
                    control_secret=issuer.secrets["gateplane-control"],
                    tls_context=tls,
                )
                context = HTTPBrowserContext(
                    "https://gateplane.test/api/v2/access/context",
                    provider.control_token,
                    transport=httpx.ASGITransport(app=gateway),
                )
                path = temp / "application.sqlite"
                if remote_intake_fixture:
                    sys.path.insert(0,str(ROOT / 'tests'))
                    from turso_wire import Wire
                    wire = Wire(path)
                    database = wire.database(True)
                else:
                    database = build_database(path)
                with database.connect() as db:
                    store_id = db.execute(
                        "SELECT id FROM application_store_identity"
                    ).fetchone()[0]
                binding = TesterBinding(
                    "acquisition",
                    str(ids.tenant_b),
                    str(ids.install_b),
                    str(ids.workspace_b),
                    "synthetic-browser-org",
                    store_id,
                    issuer.issuer,
                    "gtm-tester",
                    "gtm-native-db",
                )
                if remote_intake_fixture:
                    from unittest.mock import patch
                    with patch('acquisition.adapters.turso.database.Http',return_value=database.send):
                        provision_tester_access(None,binding,remote_storage={'url':'https://example.turso.io','token':'test-only'})
                else:
                    provision_tester_access(path, binding)
                active = {}

                def compose():
                    backend = create_backend(
                        profile,
                        RedisBrowserSessions(redis, profile.digest, key),
                        provider,
                        context,
                        return_to_workspace=True,
                    )
                    active["app"] = build_tester_workspace(
                        path,
                        binding,
                        sessions=ConsumerSessions(backend.sessions),
                        identity_app=backend.app,
                        frontend_dist=ROOT / "frontend/dist",
                        endpoint="http://127.0.0.1:" + str(bridge.server_port),
                        control_credential=lambda: ConsumerSessions(None).call(
                            provider.control_token()
                        ),
                        origin=profile.origin,
                        environment="test",
                    )

                async def stop_consumer():
                    nonlocal consumer
                    if consumer is not None and consumer.returncode is None:
                        consumer.terminate()
                        try:
                            await asyncio.wait_for(consumer.wait(), 15)
                        except TimeoutError:
                            consumer.kill()
                            await consumer.wait()
                            raise AssertionError("Installed consumer exceeded its shutdown deadline") from None
                    consumer = None

                async def start_consumer():
                    nonlocal consumer, installed_identity
                    configuration = {
                        "schema_version": 1,
                        "environment": "test",
                        "binding": asdict(binding),
                        "database": str(path),
                        "gateplane_origin": "https://localhost:"
                        + str(bridge.server_port),
                        "profile": asdict(profile),
                        "control_client_id": "gateplane-control",
                        "ca_file": str(issuer.certificate),
                        "secrets": {
                            "human_client_secret": "ACQ_FIXTURE_HUMAN_SECRET",
                            "control_client_secret": "ACQ_FIXTURE_CONTROL_SECRET",
                            "redis_url": "ACQ_FIXTURE_REDIS",
                            "redis_encryption_key": "ACQ_FIXTURE_REDIS_KEY",
                        },
                        "listen": {
                            "host": "127.0.0.1",
                            "port": 18768,
                            "certfile": str(issuer.certificate),
                            "keyfile": str(issuer.directory / "tls.key"),
                        },
                    }
                    if remote_intake_fixture:
                        configuration['schema_version']=2
                        configuration.pop('database')
                        configuration['storage']={'kind':'libsql-hrana-v3','url':'https://example.turso.io'}
                        configuration['secrets']['database_token']='ACQ_FIXTURE_DATABASE_TOKEN'
                    config_path = temp / "installed-browser.json"
                    config_path.write_text(json.dumps(configuration))
                    environment = {
                        k: v
                        for k, v in os.environ.items()
                        if k not in {"PYTHONPATH", "PYTHONHOME"}
                    }
                    environment.update(
                        ACQ_FIXTURE_HUMAN_SECRET=issuer.secrets["acquisition-bff"],
                        ACQ_FIXTURE_CONTROL_SECRET=issuer.secrets["gateplane-control"],
                        ACQ_FIXTURE_REDIS="redis://127.0.0.1:"
                        + str(os.environ.get("REDIS_PORT", "6379"))
                        + "/0",
                        ACQ_FIXTURE_REDIS_KEY=key.decode(),
                    )
                    command = [
                        str(installed_python),
                        "-I",
                        "-m",
                        "acquisition.entrypoints.tester_browser",
                        "--config",
                        str(config_path),
                    ]
                    if remote_intake_fixture:
                        environment['ACQ_FIXTURE_DATABASE_TOKEN']='test-only'
                        # This wrapper replaces only the provider wire address in
                        # the disposable proof. The installed product keeps its
                        # canonical URL/token validation and normal entrypoint.
                        program=("from unittest.mock import patch\n"
                            "from acquisition.adapters.turso.transport import Http\n"
                            "def authored_wire(*args,**kwargs):\n"
                            "    http=Http(*args,**kwargs)\n"
                            "    http.url="+repr(database.send.url)+"\n"
                            "    return http\n"
                            "with patch('acquisition.adapters.turso.database.Http',side_effect=authored_wire):\n"
                            "    from acquisition.entrypoints.tester_browser import main\n"
                            "    main()\n")
                        command=[str(installed_python),'-I','-c',program,'--config',str(config_path)]
                    # An empty working directory and -I remove both source checkouts.
                    clean = temp / "empty-consumer-cwd"
                    clean.mkdir(exist_ok=True)
                    checked = await asyncio.create_subprocess_exec(
                        *command,
                        "--check",
                        cwd=clean,
                        env=environment,
                        stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.PIPE,
                    )
                    checked_out, _ = await checked.communicate()
                    assert (
                        checked.returncode == 0
                    ), "Installed configuration/native binding check failed"
                    installed_identity = json.loads(checked_out)
                    assert installed_identity['native_gateplane_modules_loaded'] is False
                    assert installed_identity['source_commit'] == subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(), 'Rebuild the consumer wheel at the exact proof source'
                    packages = installed_identity['gateplane_packages']
                    assert set(packages) == {'gateplane-access-client', 'gateplane-browser'}
                    assert all(p['source_commit'] == gateplane_commit for p in packages.values()), 'Rebuild both Gateplane wheels at the reviewed pin'
                    assert installed_identity['tls_listener'] == 'validated'
                    assert installed_identity['server_dependency'] == 'uvicorn==0.37.0'
                    if remote_intake_fixture:
                        assert installed_identity['storage_kind']=='libsql-hrana-v3'
                        assert installed_identity['network_availability']=='native_store_checked'

                    consumer = await asyncio.create_subprocess_exec(
                        *command,
                        cwd=clean,
                        env=environment,
                        stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.PIPE,
                    )
                    consumer_starts.append(consumer.pid)
                    async with httpx.AsyncClient(verify=tls, trust_env=False) as probe:
                        for _ in range(200):
                            if consumer.returncode is not None:
                                raise AssertionError(
                                    "Installed consumer startup failed"
                                )
                            try:
                                if (
                                    await probe.get(profile.origin, timeout=1)
                                ).status_code == 200:
                                    break
                            except (httpx.HTTPError, OSError):
                                pass
                            await asyncio.sleep(0.05)
                        else:
                            raise AssertionError(
                                "Installed consumer did not become ready"
                            )

                if installed_python:
                    await start_consumer()
                else:
                    compose()

                    async def mounted(scope, receive, send):
                        await active["app"](scope, receive, send)

                    server = uvicorn.Server(
                        uvicorn.Config(
                            mounted,
                            host="127.0.0.1",
                            port=18768,
                            ssl_certfile=str(issuer.certificate),
                            ssl_keyfile=str(issuer.directory / "tls.key"),
                            access_log=False,
                            log_level="error",
                        )
                    )
                    task = asyncio.create_task(server.serve())
                    for _ in range(100):
                        if server.started:
                            break
                        if task.done():
                            await task
                            raise RuntimeError(
                                "Disposable product HTTPS server did not start"
                            )
                        await asyncio.sleep(0.05)
                    assert (
                        server.started
                    ), "Disposable product HTTPS server did not start"
                browser = await asyncio.create_subprocess_exec(
                    "node",
                    str(ROOT / "frontend/scripts/check-gateplane-browser.mjs"),
                    cwd=ROOT,
                    stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )

                async def reply(value):
                    browser.stdin.write((json.dumps(value) + "\n").encode())
                    await browser.stdin.drain()

                await reply(
                    {
                        "origin": profile.origin,
                        "intake_only": remote_intake_fixture,
                        "issuer": issuer.origin,
                        "username": "reference-human",
                        "password": issuer.secrets["human"],
                    }
                )
                result = None
                while line := await asyncio.wait_for(
                    browser.stdout.readline(), timeout=120
                ):
                    message = json.loads(line)
                    if message.get("step") == "restart":
                        if installed_python:
                            await stop_consumer()
                            await start_consumer()
                        else:
                            compose()
                        await reply({"reopened": True})
                    elif message.get("step") == "revoke":
                        async with sessions.begin() as db:
                            await db.execute(
                                text(
                                    "UPDATE tenant_memberships SET status='revoked' WHERE tenant_id=:id"
                                ),
                                {"id": ids.tenant_b},
                            )
                        await reply({"revoked": True})
                    elif message.get("step") == "restore":
                        async with sessions.begin() as db:
                            await db.execute(
                                text(
                                    "UPDATE tenant_memberships SET status='active' WHERE tenant_id=:id"
                                ),
                                {"id": ids.tenant_b},
                            )
                        await reply({"restored": True})
                    elif message.get("step") == "result":
                        result = message["checks"]
                    else:
                        raise RuntimeError("Unsupported browser proof message")
                status = await browser.wait()
                errors = (await browser.stderr.read()).decode()
                assert status == 0, "Browser proof failed: " + errors
                assert result, "Browser proof produced no result"
                oracle = closing(sqlite3.connect(path)) if remote_intake_fixture else database.connect()
                with oracle as db:
                    assert (
                        db.execute("SELECT count(*) FROM intake_requests").fetchone()[0]
                        == 2
                    )
                    assert (
                        db.execute(
                            "SELECT count(*) FROM intake_company_revisions"
                        ).fetchone()[0]
                        == 1
                    )
                    assert (
                        db.execute(
                            "SELECT count(*) FROM intake_brief_revisions"
                        ).fetchone()[0]
                        == 1
                    )
                    assert (
                        db.execute("SELECT count(*) FROM model_calls").fetchone()[0]
                        == 0
                    )
                    assert (
                        db.execute("SELECT count(*) FROM review_commands").fetchone()[0]
                        == 0
                    )
                assert (
                    source_fingerprints() == source
                ), "Source/build inputs changed during browser proof"
                output.write_text(
                    json.dumps(
                        {
                            "gateplane_commit": gateplane_commit,
                            "product_commit": subprocess.check_output(
                                ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
                            ).strip(),
                            "product_source_sha256": source,
                            "installed_consumer": installed_identity,
                            "native_storage_evidence": "authored Hrana protocol fixture backed by SQLite" if remote_intake_fixture else "local SQLite",
                            "managed_storage_verified": False,
                            "storage_fixture_sha256": hashlib.sha256((ROOT/'tests/turso_wire.py').read_bytes()).hexdigest() if remote_intake_fixture else None,
                            "fresh_consumer_process": len(set(consumer_starts)) == 2 if installed_python else False,
                            "checks": result
                            | {
                                "migrated_disposable_postgresql": True,
                                "native_sqlite_exactly_two_original_receipts": True,
                                "no_model_or_review_effect": True,
                            },
                            "issuer": "disposable real HTTPS Keycloak; Chromium authorization code/PKCE; encrypted shared Redis",
                            "excluded": [
                                "hosted activation",
                                "managed libSQL",
                                "private registry publication",
                                "hosted restore/operations",
                                *(
                                    []
                                    if installed_python
                                    else [
                                        "full native process restart in this real-issuer proof"
                                    ]
                                ),
                                "live model",
                                "delivery",
                            ],
                        },
                        indent=2,
                    )
                    + "\n"
                )
                if server is not None:
                    server.should_exit = True
                    await task
                if installed_python:
                    await stop_consumer()
        finally:
            if consumer is not None and consumer.returncode is None:
                consumer.terminate()
                await consumer.wait()
            if browser is not None and browser.returncode is None:
                browser.kill()
                await browser.wait()
            if server is not None:
                server.should_exit = True
                if "task" in locals():
                    await task
            if bridge is not None:
                await asyncio.to_thread(bridge.shutdown)
                bridge.server_close()
                thread.join()
            keys = [k async for k in redis.scan_iter(match=store.prefix + "*")]
            if keys:
                await redis.delete(*keys)
            await redis.aclose()
            await engine.dispose()
            if wire is not None:
                await asyncio.to_thread(wire.close)
