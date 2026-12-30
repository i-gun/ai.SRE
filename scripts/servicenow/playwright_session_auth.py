"""Interactive ServiceNow browser-session authentication through Playwright.

A visible browser opens, the user completes SSO/MFA, and REST calls then reuse
that session. Cookies and the session token are kept in memory, unless
SERVICENOW_PLAYWRIGHT_SESSION_CACHE=true saves them DPAPI-encrypted for reuse.

Check a login (read-only), inspect or remove the saved session:
    python scripts/servicenow/playwright_session_auth.py --host https://<instance>.service-now.com
    python scripts/servicenow/playwright_session_auth.py --status
    python scripts/servicenow/playwright_session_auth.py --logout
"""

from __future__ import annotations

import argparse
import atexit
import json as json_module
import os
import sys
import time
from typing import Any, Callable, Dict, Optional
from urllib.parse import urlsplit

import session_cache

DEFAULT_LOGIN_TIMEOUT_SECONDS = 180
DEFAULT_BROWSER_CHANNELS = ("chrome", "msedge")
PROBE_PATH = "/api/now/table/incident?sysparm_limit=1&sysparm_fields=sys_id"
LOCAL_HOSTS = {"127.0.0.1", "localhost"}


class PlaywrightAuthError(Exception):
    """Raised when a browser session cannot be established or used."""


class SessionResponse:
    """The subset of requests.Response used by the ServiceNow client."""

    def __init__(self, status_code: int, content: bytes):
        self.status_code = status_code
        self.content = content

    @property
    def text(self) -> str:
        return self.content.decode("utf-8", errors="replace")

    def json(self) -> Any:
        return json_module.loads(self.text)


def _origin(url: str) -> tuple:
    parts = urlsplit(url)
    return parts.scheme, parts.netloc.lower()


def _describe(seen: Dict[str, Any]) -> str:
    return " (" + ", ".join(f"{key}: {value}" for key, value in seen.items()) + ")"


def _warn(message: str) -> None:
    print(f"ServiceNow saved session: {message}", file=sys.stderr)


def _rejected(status: int) -> bool:
    return status == 401 or 300 <= status < 400


def _start_playwright() -> Any:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise PlaywrightAuthError(
            "Playwright is not installed. Run: python -m pip install -r requirements.txt"
        ) from None
    return sync_playwright().start()


class PlaywrightSession:
    """Offers requests.Session.request() on top of an interactive browser login."""

    def __init__(
        self,
        host: str,
        *,
        login_timeout: float = DEFAULT_LOGIN_TIMEOUT_SECONDS,
        channel: Optional[str] = None,
        headless: bool = False,
        use_cache: Optional[bool] = None,
        playwright_factory: Callable[[], Any] = _start_playwright,
    ):
        parts = urlsplit(host)
        secure = parts.scheme == "https" or (
            parts.scheme == "http" and parts.hostname in LOCAL_HOSTS
        )
        if not secure or not parts.netloc or parts.username is not None:
            raise PlaywrightAuthError("Browser-session authentication requires an HTTPS host")
        self.host = host.rstrip("/")
        self.login_timeout = login_timeout
        chosen = channel or os.getenv("SERVICENOW_PLAYWRIGHT_CHANNEL", "").strip()
        self.channels = (chosen,) if chosen else DEFAULT_BROWSER_CHANNELS
        self.headless = headless
        self.headers: Dict[str, str] = {
            "Accept": "application/json",
            "Content-Type": "application/json",
        }
        self._factory = playwright_factory
        self._playwright: Any = None
        self._api: Any = None
        self._token = ""
        self._login_error = ""
        self.use_cache = (
            session_cache.enabled_by_environment() if use_cache is None else use_cache
        )
        # Set only while this session is backed by the saved file.
        self._login_time: Optional[float] = None
        self._saved_cookies: list = []

    def login(self) -> None:
        if self._api is not None:
            return
        # One failed or abandoned login must not reopen the browser on every call.
        if self._login_error:
            raise PlaywrightAuthError(self._login_error)
        if self.use_cache and self._restore():
            return
        print(
            "ServiceNow browser login: complete SSO/MFA in the window that opens. "
            "Actions will be performed and audited as the user who signs in.",
            file=sys.stderr,
        )
        try:
            self._playwright = self._factory()
            browser = self._launch()
            try:
                context = browser.new_context()
                context.new_page().goto(self.host, timeout=self.login_timeout * 1000)
                self._token = self._wait_for_token(context)
                self._api = self._playwright.request.new_context(
                    storage_state=context.storage_state()
                )
            finally:
                browser.close()
            atexit.register(self.close)
        except PlaywrightAuthError as exc:
            self._fail_login(str(exc))
        except Exception as exc:  # Playwright messages can contain SSO URLs.
            self._fail_login(f"Browser login failed ({type(exc).__name__})")
        if self.use_cache:
            self._login_time = time.time()
            self._persist(new_login=True)

    def _open_saved(self, record: Dict[str, Any]) -> int:
        """Load a saved session and return the status of a read-only probe."""
        self._playwright = self._factory()
        self._api = self._playwright.request.new_context(
            storage_state={"cookies": record["cookies"], "origins": []}
        )
        return self._api.get(
            self.host + PROBE_PATH,
            headers={"Accept": "application/json", "X-UserToken": record["token"]},
            max_redirects=0,
        ).status

    def _restore(self) -> bool:
        try:
            record = session_cache.load(self.host)
        except session_cache.InvalidSessionFile as exc:
            _warn(f"{exc}; deleting it.")
            self._delete_saved()
            return False
        except session_cache.SessionCacheError as exc:
            _warn(f"{exc}; keeping this session in memory only.")
            self.use_cache = False
            return False
        if record is None:
            return False
        try:
            status = self._open_saved(record)
        except PlaywrightAuthError:
            raise
        except Exception as exc:
            self.close()
            raise PlaywrightAuthError(
                f"Could not check the saved session ({type(exc).__name__}); it was kept"
            ) from None
        if status == 200:
            self._token = record["token"]
            self._login_time = record["login_time"]
            self._saved_cookies = record["cookies"]
            atexit.register(self.close)
            minutes = int((time.time() - record["login_time"]) / 60)
            _warn(f"reusing a login from {minutes} minute(s) ago.")
            return True
        self.close()
        if _rejected(status):
            _warn("rejected by ServiceNow; deleting it.")
            self._delete_saved()
            return False
        raise PlaywrightAuthError(f"Saved session check returned HTTP {status}; it was kept")

    def _persist(self, *, new_login: bool = False) -> None:
        try:
            hostname = urlsplit(self.host).hostname
            # Identity-provider cookies are never saved.
            cookies = sorted(
                (
                    cookie
                    for cookie in self._api.storage_state()["cookies"]
                    if cookie["domain"].lstrip(".").lower() == hostname
                ),
                key=lambda cookie: (cookie["name"], cookie.get("path", "")),
            )
            if not new_login:
                if cookies == self._saved_cookies:
                    return
                current = session_cache.load(self.host)
                # Another process logged out or logged in again; leave its choice alone.
                if current is None or current["login_time"] != self._login_time:
                    self._login_time = None
                    return
            session_cache.save(
                self.host,
                {"login_time": self._login_time, "token": self._token, "cookies": cookies},
            )
            self._saved_cookies = cookies
        except session_cache.InvalidSessionFile:
            self._delete_saved()
            self._login_time = None
        except Exception as exc:  # Saving is optional; the request has already succeeded.
            _warn(f"not saved ({type(exc).__name__}); keeping this session in memory only.")
            self._login_time = None

    def _delete_saved(self) -> None:
        try:
            session_cache.delete(self.host)
        except session_cache.SessionCacheError as exc:
            _warn(str(exc))

    def _discard_rejected(self) -> None:
        """Delete the saved file unless another process has since logged in again."""
        try:
            current = session_cache.load(self.host)
        except session_cache.InvalidSessionFile:
            self._delete_saved()
        except session_cache.SessionCacheError as exc:
            _warn(str(exc))
        else:
            if current and current["login_time"] == self._login_time:
                self._delete_saved()

    def saved_status(self) -> str:
        """Describe the saved session without changing it or opening a browser."""
        if os.getenv("CI"):
            return "Saved sessions are not read in CI"
        try:
            record = session_cache.load(self.host)
            if record is None:
                return "Saved session: none"
            age = int((time.time() - record["login_time"]) / 60)
            limit = session_cache.max_age_seconds() / 3600
        except session_cache.InvalidSessionFile as exc:
            return f"Saved session: exists, valid: no ({exc})"
        except session_cache.SessionCacheError as exc:
            return f"Saved session: unavailable ({exc})"
        try:
            status = self._open_saved(record)
            valid = "yes" if status == 200 else "no" if _rejected(status) else f"unknown (HTTP {status})"
        except Exception as exc:
            valid = f"unknown ({type(exc).__name__})"
        finally:
            self.close()
        return f"Saved session: exists, age: {age} min (maximum {limit:g} h), valid: {valid}"

    def _launch(self) -> Any:
        for channel in self.channels:
            try:
                return self._playwright.chromium.launch(
                    channel=channel, headless=self.headless
                )
            except Exception:
                continue
        raise PlaywrightAuthError(
            "Could not start a browser (tried: " + ", ".join(self.channels) + ")"
        )

    def _fail_login(self, message: str) -> None:
        self.close()
        self._login_error = message
        raise PlaywrightAuthError(message) from None

    def _wait_for_token(self, context: Any) -> str:
        """Wait until a page on the instance holds a token for an authenticated user."""
        deadline = time.monotonic() + self.login_timeout
        reopened = False
        # Hostname and status only: full SSO URLs can carry secrets.
        seen = {"page_host": "none", "token": "no", "api_status": "not called"}
        while time.monotonic() < deadline:
            if not context.pages:
                # SSO can close its own window while the context keeps the session.
                if reopened or not self._reopen(context):
                    raise PlaywrightAuthError(
                        "Browser window was closed before login completed" + _describe(seen)
                    )
                reopened = True
            for page in context.pages:
                seen["page_host"] = urlsplit(page.url).hostname or "none"
                # Never evaluate scripts on identity-provider pages.
                if _origin(page.url) != _origin(self.host):
                    continue
                try:
                    token = page.evaluate("window.g_ck || ''")
                    if token:
                        seen["token"] = "yes"
                        seen["api_status"] = self._probe(context, token)
                        if seen["api_status"] == 200:
                            return token
                except Exception:  # The page can navigate while being inspected.
                    continue
            try:
                context.pages[0].wait_for_timeout(1000)
            except Exception:
                time.sleep(1)
        raise PlaywrightAuthError("Timed out waiting for browser login" + _describe(seen))

    def _reopen(self, context: Any) -> bool:
        try:
            context.new_page().goto(self.host, timeout=self.login_timeout * 1000)
        except Exception:  # The whole browser was closed.
            return False
        return True

    def _probe(self, context: Any, token: str) -> int:
        # Login pages also expose g_ck for guests, so confirm API access.
        response = context.request.get(
            self.host + PROBE_PATH,
            headers={"Accept": "application/json", "X-UserToken": token},
            max_redirects=0,
        )
        return response.status

    def request(
        self,
        method: str,
        url: str,
        *,
        params: Optional[Dict[str, Any]] = None,
        json: Optional[Dict[str, Any]] = None,
        timeout: float = 30,
    ) -> SessionResponse:
        if _origin(url) != _origin(self.host):
            raise PlaywrightAuthError("Refusing to send the session outside the ServiceNow host")
        self.login()
        options: Dict[str, Any] = {
            "method": method,
            "headers": {**self.headers, "X-UserToken": self._token},
            "timeout": timeout * 1000,
            "max_redirects": 0,
        }
        if params:
            options["params"] = {k: v for k, v in params.items() if v is not None}
        if json is not None:
            options["data"] = json_module.dumps(json)
        try:
            response = self._api.fetch(url, **options)
            status, content = response.status, response.body()
        except Exception as exc:
            raise PlaywrightAuthError(
                f"Browser-session request failed ({type(exc).__name__})"
            ) from None
        if _rejected(status):
            if self._login_time is not None:
                self._discard_rejected()
            self.close()
            # The request is not replayed; the next call asks for a new login.
            raise PlaywrightAuthError("ServiceNow browser session expired or was rejected")
        if status < 400 and self._login_time is not None:
            self._persist()
        return SessionResponse(status, content)

    def close(self) -> None:
        for resource, method in ((self._api, "dispose"), (self._playwright, "stop")):
            if resource is not None:
                try:
                    getattr(resource, method)()
                except Exception:
                    pass
        self._api = self._playwright = None
        self._token = ""
        self._login_time = None
        self._saved_cookies = []


def main() -> int:
    try:
        from dotenv import load_dotenv

        load_dotenv(os.path.join(os.path.dirname(__file__), "..", "..", ".env"))
    except ImportError:
        pass
    parser = argparse.ArgumentParser(description="Verify ServiceNow browser-session login")
    parser.add_argument("--host", default=os.getenv("SERVICENOW_HOST", "").strip())
    parser.add_argument("--timeout", type=float, default=DEFAULT_LOGIN_TIMEOUT_SECONDS)
    parser.add_argument("--channel", help="chrome or msedge; default tries both")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--status", action="store_true", help="describe the saved session")
    action.add_argument("--logout", action="store_true", help="delete the saved session")
    args = parser.parse_args()
    try:
        session = PlaywrightSession(
            args.host, login_timeout=args.timeout, channel=args.channel
        )
        if args.status:
            print(session.saved_status())
            return 0
        if args.logout:
            removed = session_cache.delete(session.host)
            print("Saved session deleted" if removed else "No saved session to delete")
            print("This does not end the session on the ServiceNow server.")
            return 0
        response = session.request("GET", session.host + PROBE_PATH)
    except (PlaywrightAuthError, session_cache.SessionCacheError) as exc:
        print(f"FAILED: {exc}", file=sys.stderr)
        return 1
    print(f"Read-only check returned HTTP {response.status_code}")
    return 0 if response.status_code == 200 else 1


if __name__ == "__main__":
    raise SystemExit(main())
