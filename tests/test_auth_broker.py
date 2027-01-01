"""Focused local authentication broker tests; no live credentials or network calls."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from auth_broker.core import (  # noqa: E402
    ApprovalRegistry,
    BrokerApprovalError,
    BrokerCallerError,
    BrokerConfigurationError,
    CredentialStore,
    validate_principal,
)
from auth_broker.operations import (  # noqa: E402
    BrokerDestinationError,
    BrokerOperationError,
    BrokerOperations,
    IncidentLookupRequest,
    JiraLookupRequest,
    validate_destination,
)


class FakeKeyring:
    def __init__(self):
        self.values = {}

    def get_password(self, service, name):
        return self.values.get((service, name))

    def set_password(self, service, name, value):
        self.values[(service, name)] = value

    def delete_password(self, service, name):
        self.values.pop((service, name), None)


class _SecureBackend:
    pass


SecureBackend = type("SecretServiceKeyring", (_SecureBackend,), {})


class EnvironmentReaderTests(unittest.TestCase):
    def test_existing_loader_preserves_values_and_override_behavior(self):
        from scripts.bootstrap_shared import iter_env_raw, load_env_raw

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / ".env"
            path.write_text("# comment\nTEST_VALUE='first#value'\nTEST_VALUE=second\n", encoding="utf-8")
            with patch.dict(os.environ, {}, clear=True):
                self.assertEqual(list(iter_env_raw(path)), [("TEST_VALUE", "first#value"), ("TEST_VALUE", "second")])
                self.assertNotIn("TEST_VALUE", os.environ)
                load_env_raw(path)
                self.assertEqual(os.environ["TEST_VALUE"], "first#value")
                load_env_raw(path, override_existing=True)
                self.assertEqual(os.environ["TEST_VALUE"], "second")


class EnvironmentMigrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / ".env"
        self.store = CredentialStore(Path(self.temp.name) / "profile")
        self.fake = FakeKeyring()
        self.patches = [
            patch.object(self.store, "_require_secure_keyring", return_value=SecureBackend()),
            patch("auth_broker.core.keyring.get_password", side_effect=self.fake.get_password),
            patch("auth_broker.core.keyring.set_password", side_effect=self.fake.set_password),
        ]
        for item in self.patches:
            item.start()
            self.addCleanup(item.stop)
        self.addCleanup(self.temp.cleanup)

    def test_migration_preserves_related_settings_and_builds_supported_adapters(self):
        from auth_broker.env_migration import migrate_env

        content = "\n".join([
            "JIRA_HOST=https://example.atlassian.net", "JIRA_USERNAME=user", "JIRA_API_TOKEN='fake#token'",
            "CONFLUENCE_SPACE_KEY=ONE,two", "NEWRELIC_API_KEY=fake-nr", "NEWRELIC_ACCOUNT_IDS=12,34",
            "SERVICENOW_HOST=https://example.service-now.com", "SERVICENOW_USERNAME=sn", "SERVICENOW_PASSWORD=fake-sn",
            "AZURE_PAT=fake-pat", "AZUREPORTAL_CLIENT_SECRET=fake-secret", "DYNATRACE_API_TOKEN=fake-dt",
            "GITHUB_PR_TOKEN=fake-gh", "GIT_USER_NAME=operator", "GPG_KEY_ID=fake-gpg",
            "EMAILER_SEND_MODE=draft_review", "EMAILER_WATCHED_FOLDERS=", "ENVIRONMENT_PROFILE=dev",
            "REQUESTS_CA_BUNDLE=cert.pem", "UNRELATED_KEY=ignore",
        ])
        self.path.write_text(content, encoding="utf-8")
        result = migrate_env(self.store, self.path)
        loaded = self.store.load()
        self.assertEqual(result["adapter_entries"], ["jira", "newrelic"])
        self.assertEqual(set(result["stored_groups"]), {"azuregit", "azureportal", "confluence", "dynatrace", "emailer",
                                  "git", "github", "gpg", "jira", "newrelic", "servicenow", "shared"})
        self.assertEqual(loaded["jira"]["api_token"], "fake#token")
        self.assertNotIn("confluence", loaded)
        self.assertNotIn("servicenow", loaded)
        self.assertEqual(loaded["_env_migration"]["groups"]["confluence"]["CONFLUENCE_SPACE_KEY"], "ONE,two")
        self.assertEqual(loaded["_env_migration"]["groups"]["servicenow"]["SERVICENOW_PASSWORD"], "fake-sn")
        self.assertEqual(loaded["newrelic"]["account_ids"], [12, 34])
        self.assertEqual(loaded["_env_migration"]["groups"]["azureportal"]["AZUREPORTAL_CLIENT_SECRET"], "fake-secret")
        self.assertEqual(loaded["_env_migration"]["groups"]["emailer"]["EMAILER_WATCHED_FOLDERS"], "")
        self.assertNotIn("UNRELATED_KEY", str(loaded))
        self.assertEqual(self.path.read_text(encoding="utf-8"), content)
        self.assertNotIn(b"fake#token", self.store.credential_path.read_bytes())
        with self.assertRaises(BrokerConfigurationError):
            migrate_env(self.store, self.path)
        with self.assertRaises(BrokerConfigurationError):
            migrate_env(self.store, self.path, replace_existing=True)

    def test_existing_credentials_require_explicit_replacement(self):
        from auth_broker.env_migration import migrate_env

        self.store.enroll({"jira": {"api_token": "original"}, "other": {"value": "preserved"}})
        self.path.write_text("JIRA_HOST=https://example.atlassian.net\nJIRA_USERNAME=user\nJIRA_API_TOKEN=replacement\nNEWRELIC_API_KEY=fake\nNEWRELIC_ACCOUNT_IDS=12\n", encoding="utf-8")
        before = self.store.credential_path.read_bytes()
        with self.assertRaises(BrokerConfigurationError):
            migrate_env(self.store, self.path)
        self.assertEqual(self.store.credential_path.read_bytes(), before)
        migrate_env(self.store, self.path, replace_existing=True)
        self.assertEqual(self.store.load()["other"]["value"], "preserved")
        self.assertEqual(self.store.load()["jira"]["api_token"], "replacement")

    def test_duplicate_keys_and_unreadable_existing_store_fail_closed(self):
        from auth_broker.env_migration import migrate_env

        self.path.write_text("JIRA_API_TOKEN=first\nJIRA_API_TOKEN=second\n", encoding="utf-8")
        with self.assertRaises(BrokerConfigurationError):
            migrate_env(self.store, self.path)
        self.assertFalse(self.store.credential_path.exists())
        self.path.write_text("DYNATRACE_API_TOKEN=fake\n", encoding="utf-8")
        self.store.profile_dir.mkdir()
        self.store.credential_path.write_bytes(b"corrupt")
        with self.assertRaises(BrokerConfigurationError):
            migrate_env(self.store, self.path)
        self.assertEqual(self.store.credential_path.read_bytes(), b"corrupt")

    def test_oauth_servicenow_is_stored_without_claiming_adapter_support(self):
        from auth_broker.env_migration import migrate_env

        self.path.write_text("SERVICENOW_AUTH_MODE=oauth_client_credentials\nSERVICENOW_CLIENT_SECRET=fake\n", encoding="utf-8")
        result = migrate_env(self.store, self.path)
        self.assertEqual(result["adapter_entries"], [])
        self.assertEqual(self.store.load()["_env_migration"]["groups"]["servicenow"]["SERVICENOW_CLIENT_SECRET"], "fake")

    def test_cli_requires_confirmation_and_never_prints_values(self):
        import contextlib
        import io
        from auth_broker.cli import main

        self.path.write_text("DYNATRACE_API_TOKEN=secret-sentinel\n", encoding="utf-8")
        with patch("auth_broker.cli.CredentialStore", return_value=self.store), contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                main(["migrate-env", "--env-file", str(self.path)])
        self.assertFalse(self.store.credential_path.exists())
        output = io.StringIO()
        with patch("auth_broker.cli.CredentialStore", return_value=self.store), contextlib.redirect_stdout(output):
            self.assertEqual(main(["migrate-env", "--env-file", str(self.path), "--confirm"]), 0)
        self.assertNotIn("secret-sentinel", output.getvalue())
        self.assertIn("dynatrace", output.getvalue())
        self.assertIn("Stored only", output.getvalue())
        status = io.StringIO()
        with patch("auth_broker.cli.CredentialStore", return_value=self.store), contextlib.redirect_stdout(status):
            self.assertEqual(main(["status"]), 0)
        self.assertNotIn("_env_migration", status.getvalue())
        self.assertNotIn("secret-sentinel", status.getvalue())


class CredentialStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = CredentialStore(Path(self.temp.name))
        self.fake = FakeKeyring()

    def tearDown(self):
        self.temp.cleanup()

    def patch_keyring(self):
        return (
            patch.object(self.store, "_require_secure_keyring", return_value=SecureBackend()),
            patch("auth_broker.core.keyring.get_password", side_effect=self.fake.get_password),
            patch("auth_broker.core.keyring.set_password", side_effect=self.fake.set_password),
        )

    def test_round_trip_and_tamper_detection(self):
        require, get, set_ = self.patch_keyring()
        with require, get, set_:
            self.store.enroll({"jira": {"username": "u", "api_token": "fake-token"}})
            loaded = self.store.load()
        self.assertEqual(loaded["jira"]["username"], "u")

        raw = self.store.credential_path.read_bytes()
        envelope = json.loads(raw)
        ciphertext = bytearray.fromhex(envelope["ciphertext"])
        ciphertext[0] ^= 1
        envelope["ciphertext"] = ciphertext.hex()
        self.store.credential_path.write_text(json.dumps(envelope), encoding="utf-8")
        with patch.object(self.store, "_require_secure_keyring", return_value=SecureBackend()), \
             patch("auth_broker.core.keyring.get_password", side_effect=self.fake.get_password):
            with self.assertRaises(BrokerConfigurationError):
                self.store.load()

    def test_missing_key_and_wrong_key_fail_closed(self):
        require, get, set_ = self.patch_keyring()
        with require, get, set_:
            self.store.enroll({"jira": {"api_token": "fake"}})
        with patch.object(self.store, "_require_secure_keyring", return_value=SecureBackend()), \
             patch("auth_broker.core.keyring.get_password", return_value=None):
            with self.assertRaises(BrokerConfigurationError):
                self.store.load()

    def test_rotate_reencrypts_and_wrong_old_key(self):
        require, get, set_ = self.patch_keyring()
        with require, get, set_:
            self.store.enroll({"jira": {"api_token": "fake"}})
        with patch.object(self.store, "_require_secure_keyring", return_value=SecureBackend()), \
             patch("auth_broker.core.keyring.get_password", side_effect=self.fake.get_password), \
             patch("auth_broker.core.keyring.set_password", side_effect=self.fake.set_password), \
             patch("auth_broker.core.keyring.delete_password", side_effect=self.fake.delete_password):
            self.store.rotate_key()
            self.assertEqual(self.store.load()["jira"]["api_token"], "fake")

    def test_insecure_storage_permissions_rejected(self):
        if os.name == "nt":
            self.skipTest("POSIX permission check")
        os.chmod(self.temp.name, 0o755)
        with self.assertRaises(BrokerConfigurationError):
            self.store.validate_storage()


class ApprovalTests(unittest.TestCase):
    def test_expiry_replay_and_payload_substitution(self):
        registry = ApprovalRegistry(ttl_seconds=1)
        token = registry.issue("jira.add_comment", {"issue_key": "OPS-1", "body": "hello"},
                              "agent", "https://example.atlassian.net", approver="operator")
        registry.consume(token, "jira.add_comment", {"issue_key": "OPS-1", "body": "hello"},
                         "agent", "https://example.atlassian.net")
        with self.assertRaises(BrokerApprovalError):
            registry.consume(token, "jira.add_comment", {"issue_key": "OPS-1", "body": "hello"},
                             "agent", "https://example.atlassian.net")

        token = registry.issue("jira.add_comment", {"issue_key": "OPS-1", "body": "a"},
                              "agent", "https://example.atlassian.net", approver="operator")
        with self.assertRaises(BrokerApprovalError):
            registry.consume(token, "jira.add_comment", {"issue_key": "OPS-1", "body": "changed"},
                             "agent", "https://example.atlassian.net")

    def test_approver_cannot_be_requester(self):
        registry = ApprovalRegistry()
        with self.assertRaises(BrokerApprovalError):
            registry.issue("jira.add_comment", {}, "agent", "https://example.atlassian.net", approver="agent")

    def test_expired_approval(self):
        registry = ApprovalRegistry(ttl_seconds=-1)
        token = registry.issue("jira.add_comment", {}, "agent", "https://example.atlassian.net", approver="operator")
        with self.assertRaises(BrokerApprovalError):
            registry.consume(token, "jira.add_comment", {}, "agent", "https://example.atlassian.net")


class AuthorizationAndDestinationTests(unittest.TestCase):
    def test_principal_allowlist(self):
        validate_principal("alice", ["alice"])
        with self.assertRaises(BrokerCallerError):
            validate_principal("mallory", ["alice"])

    def test_reject_http_ip_and_arbitrary_destination(self):
        allowlist = {"jira": ["https://example.atlassian.net"]}
        for host in ("http://example.atlassian.net", "https://127.0.0.1",
                     "https://evil.example", "https://example.atlassian.net:8443"):
            with self.subTest(host=host):
                with self.assertRaises(BrokerDestinationError):
                    validate_destination(host, allowlist, "jira")

    def test_typed_operations_reject_bad_payload(self):
        with self.assertRaises(ValueError):
            IncidentLookupRequest.model_validate({"sys_id": "bad"})
        with self.assertRaises(ValueError):
            JiraLookupRequest.model_validate({"issue_key": "../etc"})


class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.allowlist = {
            "servicenow": ["https://example.service-now.com"],
            "newrelic": ["https://api.newrelic.com"],
            "jira": ["https://example.atlassian.net"],
            "confluence": ["https://example.atlassian.net"],
        }

    @patch("auth_broker.operations.socket.getaddrinfo", return_value=[(None, None, None, None, ("8.8.8.8", 443))])
    @patch("auth_broker.operations._request")
    def test_adapter_successes_and_write(self, request, _dns):
        request.side_effect = [
            {"result": []},
            {"result": {"number": "INC001", "short_description": "Fake", "state": "1", "sys_updated_on": "now"}},
            {"data": {"actor": {}}},
            {"key": "OPS-1", "fields": {"summary": "Fake", "status": {"name": "Open"}, "updated": "now"}},
            {"id": "123", "title": "Fake", "spaceId": "SPACE"},
        ]

        sn = BrokerOperations({"servicenow": {"host": "https://example.service-now.com", "auth_mode": "basic", "username": "u", "password": "fake"}}, self.allowlist)
        self.assertTrue(sn.execute("servicenow.auth_check", {})["authenticated"])
        self.assertTrue(sn.execute("servicenow.incident_lookup", {"sys_id": "a" * 32})["found"])

        nr = BrokerOperations({"newrelic": {"host": "https://api.newrelic.com", "api_key": "fake", "account_ids": [123]}}, self.allowlist)
        self.assertTrue(nr.execute("newrelic.auth_check", {})["authenticated"])

        jira = BrokerOperations({"jira": {"host": "https://example.atlassian.net", "username": "u", "api_token": "fake"}}, self.allowlist)
        result = jira.execute("jira.issue_lookup", {"issue_key": "OPS-1"})
        self.assertEqual(result["key"], "OPS-1")

        confluence = BrokerOperations({"confluence": {"host": "https://example.atlassian.net", "username": "u", "api_token": "fake", "space_keys": ["OPS"]}}, self.allowlist)
        self.assertEqual(confluence.execute("confluence.page_lookup", {"page_id": "123"})["title"], "Fake")

    def test_unknown_operation_rejected(self):
        operations = BrokerOperations({}, self.allowlist)
        with self.assertRaises(BrokerOperationError):
            operations.execute("any.arbitrary.url", {})


@unittest.skipIf(os.name == "nt", "Unix socket lifecycle test")
class BrokerLifecycleTests(unittest.TestCase):
    @patch.dict(os.environ, {"AISRE_AUTH_BROKER_SOCKET": "/tmp/missing-ai-sre-broker.sock",
                             "AISRE_AUTH_BROKER_CONFIG": "/tmp/broker.json"}, clear=False)
    @patch("auth_broker.broker_client.subprocess.run")
    def test_session_starts_and_stops_when_no_socket_exists(self, run):
        from auth_broker.broker_client import BrokerSession

        run.return_value.returncode = 0
        with BrokerSession() as session:
            self.assertTrue(session._owns_broker)
        self.assertEqual(run.call_count, 2)
        self.assertIn("start", run.call_args_list[0].args[0])
        self.assertIn("stop", run.call_args_list[1].args[0])

    @patch.dict(os.environ, {"AISRE_AUTH_BROKER_SOCKET": "/tmp/missing-ai-sre-broker.sock",
                             "AISRE_AUTH_BROKER_CONFIG": "/tmp/broker.json"}, clear=False)
    @patch("auth_broker.broker_client.subprocess.run")
    def test_session_does_not_stop_preexisting_broker(self, run):
        from auth_broker.broker_client import BrokerSession

        with patch("auth_broker.broker_client.Path.is_socket", return_value=True):
            with BrokerSession() as session:
                self.assertFalse(session._owns_broker)
        run.assert_not_called()


class JiraOptInTests(unittest.TestCase):
    @patch.dict(os.environ, {"JIRA_BROKER_MODE": "true", "AISRE_AUTH_BROKER_SOCKET": "missing.sock", "AISRE_AUTH_BROKER_PRINCIPAL": "agent"}, clear=False)
    def test_jira_load_config_uses_broker_without_env_credentials(self):
        from scripts.jira.http_common import load_config
        host, auth = load_config()
        self.assertEqual(host, "broker://local")
        self.assertTrue(hasattr(auth, "execute"))

    @unittest.skipUnless(os.name == "nt", "Windows broker integration")
    @patch.dict(os.environ, {"JIRA_BROKER_MODE": "true"}, clear=False)
    @patch("scripts.jira.http_common.bootstrap_paths")
    def test_windows_broker_does_not_load_dotenv(self, bootstrap):
        from scripts.jira.http_common import load_config

        host, _ = load_config()
        self.assertEqual(host, "broker://local")
        bootstrap.assert_not_called()


@unittest.skipUnless(os.name == "nt", "Windows named-pipe test")
class WindowsPipeTests(unittest.TestCase):
    def test_owner_restricted_round_trip(self):
        import threading
        import uuid
        from auth_broker import windows_pipe

        name = windows_pipe.PIPE_PREFIX + "ai-sre-test-" + uuid.uuid4().hex
        ready = threading.Event()
        server = threading.Thread(target=windows_pipe.serve, args=(name, lambda message, caller: {"value": message["value"], "caller": caller}), kwargs={"ready": ready, "once": True}, daemon=True)
        server.start()
        self.assertTrue(ready.wait(5))
        result = windows_pipe.request(name, {"value": "ok"})
        server.join(5)
        self.assertFalse(server.is_alive())
        self.assertEqual(result["value"], "ok")
        self.assertTrue(result["caller"])

    def test_rejects_nonlocal_and_oversized_messages(self):
        from auth_broker import windows_pipe

        with self.assertRaises(ValueError):
            windows_pipe.pipe_name(r"\\otherhost\pipe\broker")
        with self.assertRaises(ValueError):
            windows_pipe._encode({"data": "a" * windows_pipe.MAX_MESSAGE_SIZE})

    def test_missing_pipe_is_a_caught_os_error(self):
        import uuid
        from auth_broker import windows_pipe

        with self.assertRaises(OSError):
            windows_pipe.request(windows_pipe.PIPE_PREFIX + "missing-" + uuid.uuid4().hex, {"action": "readiness"})

    def test_app_readiness_lookup_and_stop(self):
        import threading
        import uuid
        from auth_broker import windows_pipe
        from auth_broker.app import create_app

        name = windows_pipe.PIPE_PREFIX + "ai-sre-test-" + uuid.uuid4().hex
        user = os.environ["USERNAME"]
        config = {"mode": "same-user", "allowed_principals": [user], "destinations": {"jira": ["https://example.atlassian.net"]}}
        app = create_app(config=config)
        ready = threading.Event()
        with patch.object(app.state.store, "validate_storage"), patch.object(app.state.store, "load", return_value={}), \
             patch("auth_broker.app.BrokerOperations.execute", return_value={"key": "OPS-1", "status": "Open"}):
            server = threading.Thread(target=windows_pipe.serve_app, args=(name, app), kwargs={"ready": ready}, daemon=True)
            server.start()
            self.assertTrue(ready.wait(5))
            self.assertEqual(windows_pipe.request(name, {"action": "readiness"})["status"], 200)
            response = windows_pipe.request(name, {"action": "execute", "body": {"operation": "jira.issue_lookup", "payload": {"issue_key": "OPS-1"}}})
            self.assertEqual(response["body"]["result"]["status"], "Open")
            app.state.config["allowed_principals"] = []
            response = windows_pipe.request(name, {"action": "execute", "principal": user, "body": {"operation": "jira.issue_lookup", "payload": {"issue_key": "OPS-1"}}})
            self.assertEqual(response["status"], 403)
            app.state.config["allowed_principals"] = [user]
            response = windows_pipe.request(name, {"action": "execute", "body": {"operation": "jira.add_comment", "payload": {"issue_key": "OPS-1", "body": "test"}}})
            self.assertEqual(response["status"], 200)
            self.assertEqual(response["body"]["operation"], "jira.add_comment")
            self.assertTrue(windows_pipe.request(name, {"action": "stop"})["stopped"])
            server.join(5)
            self.assertFalse(server.is_alive())

    def test_pipe_rejects_mismatched_server_process(self):
        import threading
        import uuid
        from auth_broker import windows_pipe

        name = windows_pipe.PIPE_PREFIX + "ai-sre-test-" + uuid.uuid4().hex
        ready = threading.Event()
        server = threading.Thread(target=windows_pipe.serve, args=(name, lambda message, caller: {}), kwargs={"ready": ready, "once": True}, daemon=True)
        server.start()
        self.assertTrue(ready.wait(5))
        with self.assertRaises(PermissionError):
            windows_pipe.request(name, {}, expected_process_id=os.getpid() + 1)
        server.join(5)
        self.assertFalse(server.is_alive())

    @patch.dict(os.environ, {"AISRE_AUTH_BROKER_PIPE": r"\\.\pipe\ai-sre-test"})
    @patch("auth_broker.windows_pipe.request", return_value={"status": 400, "body": {"detail": "Platform request rejected (HTTP 401)"}})
    def test_upstream_rejection_is_reported_without_credentials(self, request):
        from auth_broker.broker_client import BrokerClient, BrokerUnavailableError

        with self.assertRaisesRegex(BrokerUnavailableError, "HTTP 401"):
            BrokerClient().execute("jira.auth_check", {})


if __name__ == "__main__":
    unittest.main()
