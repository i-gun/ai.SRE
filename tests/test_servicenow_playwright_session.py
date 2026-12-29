"""Browser-session authentication and fallback tests; no browser or network."""

from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

PROJECT_ROOT = Path(__file__).resolve().parents[1]
CLIENT_PATH = PROJECT_ROOT / ".github" / "skills" / "servicenow-incident-operations"
if str(CLIENT_PATH) not in sys.path:
    sys.path.insert(0, str(CLIENT_PATH))

import servicenow_client  # noqa: E402
import session_cache  # noqa: E402
from playwright_session_auth import PlaywrightAuthError, PlaywrightSession  # noqa: E402

HOST = "https://example.service-now.com"
URL = HOST + "/api/now/table/incident"


def fake_playwright(status=200):
    playwright = MagicMock()
    context = playwright.chromium.launch.return_value.new_context.return_value
    page = MagicMock(url=HOST + "/now")
    page.evaluate.return_value = "user-token"
    context.pages = [page]
    context.request.get.return_value.status = 200
    response = playwright.request.new_context.return_value.fetch.return_value
    response.status = status
    response.body.return_value = b'{"result": []}'
    return playwright


@patch("sys.stderr", new=MagicMock())
@patch.dict(os.environ, {"SERVICENOW_PLAYWRIGHT_SESSION_CACHE": "false"})
class TestPlaywrightSession(unittest.TestCase):
    def test_session_sends_token_without_following_redirects_or_persisting(self):
        playwright = fake_playwright()
        session = PlaywrightSession(HOST, playwright_factory=lambda: playwright)
        response = session.request("POST", URL, json={"a": 1})
        self.assertEqual(response.json(), {"result": []})
        options = playwright.request.new_context.return_value.fetch.call_args.kwargs
        self.assertEqual(options["headers"]["X-UserToken"], "user-token")
        self.assertEqual(options["max_redirects"], 0)
        context = playwright.chromium.launch.return_value.new_context.return_value
        context.storage_state.assert_called_once_with()

    def test_window_closed_by_sso_is_reopened_once(self):
        playwright = fake_playwright()
        context = playwright.chromium.launch.return_value.new_context.return_value
        page = context.pages[0]
        context.pages = []

        def new_page():
            if context.new_page.call_count == 2:
                context.pages = [page]
            return context.new_page.return_value

        context.new_page.side_effect = new_page
        session = PlaywrightSession(HOST, playwright_factory=lambda: playwright)
        self.assertEqual(session.request("GET", URL).status_code, 200)
        self.assertEqual(context.new_page.call_count, 2)

    def test_edge_is_used_when_chrome_cannot_start(self):
        playwright = fake_playwright()
        browser = playwright.chromium.launch.return_value
        playwright.chromium.launch.side_effect = [RuntimeError("no chrome"), browser]
        with patch.dict(os.environ, {}, clear=True):
            session = PlaywrightSession(HOST, playwright_factory=lambda: playwright)
        session.login()
        channels = [c.kwargs["channel"] for c in playwright.chromium.launch.call_args_list]
        self.assertEqual(channels, ["chrome", "msedge"])

    def test_expired_session_is_not_replayed(self):
        for status in (302, 401):
            with self.subTest(status=status):
                playwright = fake_playwright(status)
                session = PlaywrightSession(HOST, playwright_factory=lambda: playwright)
                with self.assertRaises(PlaywrightAuthError):
                    session.request("PATCH", URL, json={})
                playwright.request.new_context.return_value.fetch.assert_called_once()

    def test_other_hosts_and_insecure_hosts_are_refused(self):
        factory = MagicMock()
        session = PlaywrightSession(HOST, playwright_factory=factory)
        with self.assertRaises(PlaywrightAuthError):
            session.request("GET", "https://other.example/api")
        with self.assertRaises(PlaywrightAuthError):
            PlaywrightSession("http://example.service-now.com")
        factory.assert_not_called()

    def test_failed_login_is_redacted_and_not_retried(self):
        factory = MagicMock(side_effect=RuntimeError("https://idp.example/?secret=x"))
        session = PlaywrightSession(HOST, playwright_factory=factory)
        for _ in range(2):
            with self.assertRaises(PlaywrightAuthError) as error:
                session.request("GET", URL)
            self.assertNotIn("secret", str(error.exception))
        factory.assert_called_once()


@patch("sys.stderr", new=MagicMock())
class TestClientFallback(unittest.TestCase):
    def client(self, status=401, **environment):
        values = {
            "SERVICENOW_HOST": HOST,
            "SERVICENOW_USERNAME": "user",
            "SERVICENOW_PASSWORD": "password",
            "SERVICENOW_ASSIGNMENT_GROUPS": "Group A",
            **environment,
        }
        with patch.dict(os.environ, values, clear=True):
            client = servicenow_client.ServiceNowClient.from_env()
        if client.config.auth_mode == "basic":
            client.session = MagicMock()
            client.session.request.return_value = MagicMock(status_code=status)
        return client

    def call(self, client, environment=None):
        with patch.dict(os.environ, environment or {}, clear=True):
            return client._request("GET", "/api/now/table/incident")

    @patch.object(servicenow_client, "PlaywrightSession")
    def test_rejected_credentials_fall_back_once_and_stay(self, browser):
        browser.return_value.request.return_value = MagicMock(status_code=200)
        client = self.client()
        self.call(client)
        self.call(client)
        browser.assert_called_once_with(HOST)
        client.session.request.assert_called_once()
        self.assertEqual(browser.return_value.request.call_count, 2)

    @patch.object(servicenow_client, "PlaywrightSession")
    def test_no_fallback_for_forbidden_opt_out_or_ci(self, browser):
        cases = (
            (self.client(403), {}),
            (self.client(SERVICENOW_PLAYWRIGHT_FALLBACK="false"), {}),
            (self.client(), {"CI": "true"}),
        )
        for client, environment in cases:
            with self.assertRaises(servicenow_client.ServiceNowAPIError):
                self.call(client, environment)
        browser.assert_not_called()

    @patch.object(servicenow_client, "PlaywrightSession")
    def test_rejected_oauth_token_falls_back(self, browser):
        browser.return_value.request.return_value = MagicMock(status_code=200)
        client = self.client(
            SERVICENOW_AUTH_MODE="oauth_client_credentials",
            SERVICENOW_CLIENT_ID="id",
            SERVICENOW_CLIENT_SECRET="secret",
        )
        with patch("servicenow_client.requests.Session.post") as post:
            post.return_value = MagicMock(status_code=401)
            self.call(client)
        browser.return_value.request.assert_called_once()

    @patch.object(servicenow_client, "PlaywrightSession")
    def test_fallback_failure_keeps_original_reason(self, browser):
        browser.return_value.request.side_effect = PlaywrightAuthError("Timed out")
        with self.assertRaisesRegex(servicenow_client.ServiceNowAPIError, "401.*Timed out"):
            self.call(self.client())

    def test_explicit_mode_needs_no_password(self):
        client = self.client(
            SERVICENOW_AUTH_MODE="playwright_session",
            SERVICENOW_USERNAME="",
            SERVICENOW_PASSWORD="",
        )
        self.assertIsInstance(client.session, PlaywrightSession)


@patch("sys.stderr", new=MagicMock())
class TestSavedSession(unittest.TestCase):
    COOKIES = [
        {"name": "JSESSIONID", "value": "secret-cookie", "domain": "example.service-now.com", "path": "/"},
        {"name": "idp", "value": "idp-cookie", "domain": ".idp.example", "path": "/"},
    ]

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "host.session"
        patches = (
            patch.dict(os.environ, {"SERVICENOW_PLAYWRIGHT_SESSION_CACHE": "true"}, clear=True),
            patch.object(session_cache, "session_path", lambda host: self.path),
            patch.object(session_cache, "protect", lambda data: b"enc:" + data[::-1]),
            patch.object(session_cache, "unprotect", lambda data: data[4:][::-1]),
        )
        for item in patches:
            item.start()
            self.addCleanup(item.stop)

    def session(self, probe=200, status=200):
        playwright = fake_playwright(status)
        api = playwright.request.new_context.return_value
        api.get.return_value.status = probe
        api.storage_state.return_value = {"cookies": self.COOKIES}
        return PlaywrightSession(HOST, playwright_factory=lambda: playwright), playwright

    def save(self, age=0, host=HOST):
        session_cache.save(
            host, {"login_time": time.time() - age, "token": "saved-token", "cookies": []}
        )

    def test_login_is_saved_without_idp_cookies_and_reused_without_browser(self):
        first, _ = self.session()
        first.request("GET", URL)
        self.assertNotIn(b"secret-cookie", self.path.read_bytes())
        self.assertEqual(session_cache.load(HOST)["cookies"], self.COOKIES[:1])
        second, playwright = self.session()
        second.request("GET", URL)
        playwright.chromium.launch.assert_not_called()
        options = playwright.request.new_context.return_value.fetch.call_args.kwargs
        self.assertEqual(options["headers"]["X-UserToken"], "user-token")

    def test_rotated_cookies_do_not_extend_maximum_age(self):
        self.save(age=3600)
        saved_at = session_cache.load(HOST)["login_time"]
        session, _ = self.session()
        session.request("GET", URL)
        record = session_cache.load(HOST)
        self.assertEqual(record["cookies"], self.COOKIES[:1])
        self.assertEqual(record["login_time"], saved_at)

    def test_unusable_file_leads_to_interactive_login(self):
        cases = {
            "rejected 401": (lambda: self.save(), 401),
            "rejected 302": (lambda: self.save(), 302),
            "too old": (lambda: self.save(age=9 * 3600), 200),
            "wrong host": (lambda: self.save(host="https://other.service-now.com"), 200),
            "corrupt": (lambda: self.path.write_bytes(b"garbage"), 200),
        }
        for name, (prepare, probe) in cases.items():
            with self.subTest(name):
                prepare()
                session, playwright = self.session(probe=probe)
                session.login()
                playwright.chromium.launch.assert_called_once()
                self.assertEqual(session_cache.load(HOST)["token"], "user-token")

    def test_server_and_network_errors_keep_the_file(self):
        for probe in (503, RuntimeError("offline")):
            with self.subTest(probe=probe):
                self.save()
                session, playwright = self.session()
                api = playwright.request.new_context.return_value
                if isinstance(probe, Exception):
                    api.get.side_effect = probe
                else:
                    api.get.return_value.status = probe
                with self.assertRaises(PlaywrightAuthError):
                    session.login()
                playwright.chromium.launch.assert_not_called()
                self.assertTrue(self.path.exists())

    def test_rejected_write_is_not_replayed(self):
        self.save()
        session, playwright = self.session(status=401)
        with self.assertRaises(PlaywrightAuthError):
            session.request("PATCH", URL, json={})
        playwright.request.new_context.return_value.fetch.assert_called_once()
        playwright.chromium.launch.assert_not_called()
        self.assertFalse(self.path.exists())

    def test_logout_elsewhere_is_not_undone(self):
        self.save()
        session, _ = self.session()
        session.login()
        self.path.unlink()
        session.request("GET", URL)
        self.assertFalse(self.path.exists())

    def test_disabled_or_ci_never_reads_or_writes(self):
        for environment in ({}, {"SERVICENOW_PLAYWRIGHT_SESSION_CACHE": "true", "CI": "true"}):
            with self.subTest(environment), patch.dict(os.environ, environment, clear=True):
                with patch.object(session_cache, "load") as load, patch.object(session_cache, "save") as save:
                    session, _ = self.session()
                    session.request("GET", URL)
                load.assert_not_called()
                save.assert_not_called()

    def test_encryption_failure_keeps_session_in_memory_only(self):
        with patch.object(session_cache, "protect", side_effect=session_cache.SessionCacheError("no")):
            session, _ = self.session()
            self.assertEqual(session.request("GET", URL).status_code, 200)
        self.assertEqual(list(self.path.parent.iterdir()), [])


@unittest.skipUnless(sys.platform == "win32", "DPAPI is Windows only")
class TestDpapi(unittest.TestCase):
    def test_round_trip_is_encrypted(self):
        encrypted = session_cache.protect(b"secret-value")
        self.assertNotIn(b"secret-value", encrypted)
        self.assertEqual(session_cache.unprotect(encrypted), b"secret-value")


if __name__ == "__main__":
    unittest.main()
