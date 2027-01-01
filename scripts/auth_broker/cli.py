"""Local operator CLI for the authentication broker."""

from __future__ import annotations

import argparse
import getpass
import json
import os
import signal
import subprocess
import time
import sys
from pathlib import Path
from typing import Any, Dict

import httpx
import uvicorn

from .app import create_app
from .core import BrokerConfigurationError, BrokerError, CredentialStore


def _read_secret(label: str) -> str:
    value = getpass.getpass(f"{label}: ").strip()
    if not value:
        raise BrokerConfigurationError(f"{label} cannot be empty")
    return value


def _load_config(path: Path) -> Dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise BrokerConfigurationError("Broker configuration is unreadable") from exc
    if not isinstance(data, dict):
        raise BrokerConfigurationError("Broker configuration must be an object")
    return data


def _provider_prompt(provider: str) -> Dict[str, Any]:
    if provider == "servicenow":
        host = input("ServiceNow HTTPS host: ").strip().rstrip("/")
        mode = input("ServiceNow auth mode [basic/oauth]: ").strip().lower() or "basic"
        if mode == "basic":
            return {"host": host, "auth_mode": "basic", "username": _read_secret("ServiceNow username"),
                    "password": _read_secret("ServiceNow password")}
        raise BrokerConfigurationError("Interactive OAuth enrollment is not implemented")
    if provider == "newrelic":
        host = input("New Relic API host [https://api.newrelic.com]: ").strip() or "https://api.newrelic.com"
        raw_ids = input("Allowed New Relic account IDs (comma-separated): ").strip()
        try:
            account_ids = [int(item.strip()) for item in raw_ids.split(",") if item.strip()]
        except ValueError:
            raise BrokerConfigurationError("New Relic account IDs must be integers")
        if not account_ids:
            raise BrokerConfigurationError("At least one New Relic account ID is required")
        return {"host": host, "api_key": _read_secret("New Relic API key"), "account_ids": account_ids}
    if provider == "jira":
        host = input("Jira HTTPS host: ").strip().rstrip("/")
        return {"host": host, "username": _read_secret("Jira username"),
                "api_token": _read_secret("Jira API token")}
    if provider == "confluence":
        host = input("Confluence HTTPS host: ").strip().rstrip("/")
        raw_spaces = input("Allowed Confluence space keys (comma-separated): ").strip()
        space_keys = [item.strip().upper() for item in raw_spaces.split(",") if item.strip()]
        if not space_keys:
            raise BrokerConfigurationError("At least one Confluence space key is required")
        return {"host": host, "username": _read_secret("Confluence username"),
                "api_token": _read_secret("Confluence API token"), "space_keys": space_keys}
    raise BrokerConfigurationError("Unknown provider")


def _runtime_paths(store: CredentialStore) -> tuple[Path, Path]:
    store.profile_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    pid_path = store.profile_dir / "broker.pid"
    socket_path = os.getenv("AISRE_AUTH_BROKER_SOCKET")
    if not socket_path:
        raise BrokerConfigurationError("AISRE_AUTH_BROKER_SOCKET is required")
    return pid_path, Path(socket_path).expanduser()


def _pid_is_broker(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except (ProcessLookupError, PermissionError):
        return False
    if sys.platform.startswith("linux"):
        try:
            command = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode("utf-8", "replace")
            return "scripts.auth_broker.cli" in command and " run" in f" {command}"
        except OSError:
            return False
    return True


def _wait_until_ready(socket_path: Path, timeout_seconds: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        if socket_path.is_socket():
            transport = httpx.HTTPTransport(uds=str(socket_path), retries=0)
            try:
                with httpx.Client(transport=transport, timeout=0.5, trust_env=False) as client:
                    response = client.get("http://unix/v1/readiness")
                    if response.status_code == 200:
                        return True
            except httpx.HTTPError:
                pass
        time.sleep(0.1)
    return False


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Manage the local ai.SRE authentication broker.",
        epilog="Examples: broker-cli status; broker-cli start; broker-cli stop",
    )
    sub = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")
    sub.add_parser("run", help="Run in foreground (operator or start command)")
    sub.add_parser("start", help="Start in background for an agent session")
    sub.add_parser("stop", help="Stop the broker started from this profile")

    enroll = sub.add_parser("enroll", help="Enroll credentials interactively (masked input)")
    enroll.add_argument("provider", choices=["servicenow", "newrelic", "jira", "confluence"])

    migrate = sub.add_parser("migrate-env", help="Explicitly import integration settings once from an environment file")
    migrate.add_argument("--env-file", required=True, type=Path, help="Source environment file")
    migrate.add_argument("--confirm", required=True, action="store_true", help="Confirm the one-time encrypted import")
    migrate.add_argument("--replace-existing", action="store_true", help="Replace conflicting provider entries")

    sub.add_parser("rotate", help="Rotate the broker master key")
    sub.add_parser("delete", help="Delete encrypted credential storage")
    sub.add_parser("status", help="Check local broker configuration and encrypted storage")
    sub.add_parser("configure-windows", help="Create a Windows same-user Jira broker configuration")
    sub.add_parser("disable", help="Disable broker access and delete credentials")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    profile_override = os.getenv("AISRE_AUTH_BROKER_PROFILE")
    store = CredentialStore(Path(profile_override).expanduser() if profile_override else None)

    try:
        if args.command == "migrate-env":
            from .env_migration import migrate_env

            result = migrate_env(store, args.env_file.expanduser(), replace_existing=args.replace_existing)
            print("Stored setting groups: " + ", ".join(result["stored_groups"]))
            print("Broker adapter entries created: " + (", ".join(result["adapter_entries"]) or "none"))
            stored_only = sorted(set(result["stored_groups"]) - set(result["adapter_entries"]))
            print("Stored only, not connected to broker operations: " + (", ".join(stored_only) or "none"))
            print("Credentials were not validated online; the source file was not modified.")
            return 0

        if args.command == "configure-windows":
            if sys.platform != "win32":
                raise BrokerConfigurationError("This configuration command is Windows-only")
            from urllib.parse import urlsplit
            import win32security
            from .windows_pipe import current_user_sid

            credentials = store.load()
            jira = credentials.get("jira")
            host = jira.get("host", "") if isinstance(jira, dict) else ""
            if not isinstance(host, str):
                raise BrokerConfigurationError("Enrolled Jira host is invalid")
            try:
                parts = urlsplit(host)
                valid_host = (parts.scheme == "https" and bool(parts.hostname) and not parts.username and not parts.password
                              and parts.port in (None, 443) and parts.path in ("", "/") and not parts.query and not parts.fragment)
            except ValueError:
                valid_host = False
            if not valid_host:
                raise BrokerConfigurationError("Enrolled Jira host must be an HTTPS origin")
            principal, _, _ = win32security.LookupAccountSid(None, current_user_sid())
            config = {"mode": "same-user", "allowed_principals": [principal],
                      "independent_approver_principals": [], "destinations": {"jira": [host.rstrip("/")]}}
            path = store.profile_dir / "broker.json"
            try:
                with path.open("x", encoding="utf-8") as handle:
                    json.dump(config, handle, indent=2)
            except FileExistsError as exc:
                raise BrokerConfigurationError("Broker configuration already exists; it was not changed") from exc
            except OSError as exc:
                raise BrokerConfigurationError("Could not create broker configuration") from exc
            print(f"Windows broker configuration created: {path}")
            return 0

        if args.command == "enroll":
            credentials = {}
            try:
                existing = store.load()
                if isinstance(existing, dict):
                    credentials = existing
            except BrokerError:
                pass
            credentials[args.provider] = _provider_prompt(args.provider)
            store.enroll(credentials)
            print(f"Enrolled {args.provider}; no credential value was printed.")
            return 0

        if args.command == "rotate":
            store.rotate_key()
            print("Broker master key rotated; credentials re-encrypted.")
            return 0

        if args.command == "delete":
            print("Credentials deleted." if store.delete() else "No credential file was present.")
            return 0

        if args.command == "disable":
            store.delete()
            print("Broker credentials deleted. Broker start is still opt-in.")
            return 0

        if args.command == "status":
            store.validate_storage()
            try:
                data = store.load()
            except BrokerError as exc:
                print(f"Not ready: {exc}")
                return 1
            providers = sorted(str(key) for key in data if isinstance(key, str) and not key.startswith("_"))
            print("Ready; enrolled providers: " + (", ".join(providers) or "none"))
            return 0

        if args.command == "start":
            if sys.platform == "win32":
                from .windows_pipe import pipe_name, request

                name = os.getenv("AISRE_AUTH_BROKER_PIPE")
                if not name or not os.getenv("AISRE_AUTH_BROKER_CONFIG"):
                    raise BrokerConfigurationError("Windows broker requires AISRE_AUTH_BROKER_PIPE and AISRE_AUTH_BROKER_CONFIG")
                try:
                    pipe_name(name)
                    readiness = request(name, {"action": "readiness"})
                    if readiness.get("status") == 200:
                        print("Broker is already running.")
                        return 0
                    raise BrokerConfigurationError("Existing broker is not ready")
                except ValueError as exc:
                    raise BrokerConfigurationError("Invalid local broker pipe name") from exc
                except OSError:
                    pass
                child_env = os.environ.copy()
                child_env["AISRE_BROKER_PYTHONPATH"] = json.dumps(sys.path)
                bootstrap = (
                    'import json,os,runpy,sys; '
                    'sys.path[:0]=json.loads(os.environ.pop("AISRE_BROKER_PYTHONPATH")); '
                    'runpy.run_module("scripts.auth_broker.cli",run_name="__main__")'
                )
                process = subprocess.Popen(
                    [getattr(sys, "_base_executable", None) or sys.executable, "-c", bootstrap, "run"],
                    cwd=str(Path(__file__).resolve().parents[2]), stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True, env=child_env,
                )
                deadline = time.monotonic() + 5.0
                while time.monotonic() < deadline and process.poll() is None:
                    try:
                        if request(name, {"action": "readiness"}, expected_process_id=process.pid).get("status") == 200:
                            print("Broker started for this agent session.")
                            return 0
                    except (OSError, ValueError):
                        time.sleep(0.1)
                if process.poll() is None:
                    process.terminate()
                raise BrokerConfigurationError("Broker did not become ready")
            pid_path, socket_path = _runtime_paths(store)
            if pid_path.exists():
                try:
                    pid = int(pid_path.read_text(encoding="ascii").strip())
                except (OSError, ValueError):
                    pid_path.unlink(missing_ok=True)
                else:
                    if _pid_is_broker(pid):
                        print("Broker is already running.")
                        return 0
                    pid_path.unlink(missing_ok=True)

            if not os.getenv("AISRE_AUTH_BROKER_CONFIG"):
                raise BrokerConfigurationError("AISRE_AUTH_BROKER_CONFIG is required")
            process = subprocess.Popen(
                [sys.executable, "-m", "scripts.auth_broker.cli", "run"],
                cwd=str(Path(__file__).resolve().parents[2]),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
                env=os.environ.copy(),
            )
            pid_path.write_text(str(process.pid), encoding="ascii")
            os.chmod(pid_path, 0o600)
            if not _wait_until_ready(socket_path):
                process.terminate()
                pid_path.unlink(missing_ok=True)
                raise BrokerConfigurationError("Broker did not become ready")
            print("Broker started for this agent session.")
            return 0

        if args.command == "stop":
            if sys.platform == "win32":
                from .windows_pipe import request

                name = os.getenv("AISRE_AUTH_BROKER_PIPE")
                if not name:
                    raise BrokerConfigurationError("Windows broker requires AISRE_AUTH_BROKER_PIPE")
                try:
                    stopped = request(name, {"action": "stop"}).get("stopped")
                except (OSError, ValueError) as exc:
                    raise BrokerConfigurationError("Broker pipe is unavailable") from exc
                if stopped is not True:
                    raise BrokerConfigurationError("Broker did not stop")
                print("Broker stopped.")
                return 0
            pid_path, socket_path = _runtime_paths(store)
            if not pid_path.exists():
                socket_path.unlink(missing_ok=True)
                print("Broker is not running.")
                return 0
            try:
                pid = int(pid_path.read_text(encoding="ascii").strip())
            except (OSError, ValueError):
                pid_path.unlink(missing_ok=True)
                socket_path.unlink(missing_ok=True)
                raise BrokerConfigurationError("Broker PID file is invalid")
            if not _pid_is_broker(pid):
                pid_path.unlink(missing_ok=True)
                socket_path.unlink(missing_ok=True)
                print("Broker is not running.")
                return 0
            os.kill(pid, signal.SIGTERM)
            for _ in range(50):
                if not _pid_is_broker(pid):
                    break
                time.sleep(0.1)
            if _pid_is_broker(pid):
                os.kill(pid, signal.SIGKILL)
            pid_path.unlink(missing_ok=True)
            socket_path.unlink(missing_ok=True)
            print("Broker stopped.")
            return 0

        if args.command == "run":
            config_path = os.getenv("AISRE_AUTH_BROKER_CONFIG")
            if sys.platform == "win32":
                from .windows_pipe import pipe_name, serve_app

                name = os.getenv("AISRE_AUTH_BROKER_PIPE")
                if not config_path or not name:
                    raise BrokerConfigurationError("Windows broker requires AISRE_AUTH_BROKER_PIPE and AISRE_AUTH_BROKER_CONFIG")
                try:
                    pipe_name(name)
                except ValueError as exc:
                    raise BrokerConfigurationError("Invalid local broker pipe name") from exc
                config = _load_config(Path(config_path).expanduser())
                if config.get("mode") != "same-user":
                    raise BrokerConfigurationError("Windows broker supports only same-user mode")
                serve_app(name, create_app(profile_dir=store.profile_dir, config=config))
                return 0
            socket_path = os.getenv("AISRE_AUTH_BROKER_SOCKET")
            if not config_path or not socket_path:
                raise BrokerConfigurationError("Broker run requires configuration and socket path")
            config = _load_config(Path(config_path).expanduser())
            mode = config.get("mode")
            if mode not in {"same-user", "isolated"}:
                raise BrokerConfigurationError("Broker mode must be same-user or isolated")
            if sys.platform == "win32":
                raise BrokerConfigurationError("Windows secure transport is not implemented in this build")
            if mode == "isolated":
                raise BrokerConfigurationError("Isolated mode is unsupported: verified peer identity and independent approver transport are not demonstrated")
            if sys.platform == "darwin" and mode == "isolated":
                raise BrokerConfigurationError("macOS isolated mode is unsupported: verified peer identity is unavailable")

            path = Path(socket_path).expanduser()
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            if path.exists():
                path.unlink()

            app = create_app(profile_dir=store.profile_dir, config=config)

            # Same-user mode relies on directory/socket ownership plus the allowed-principal allowlist.
            # Isolated mode is disabled above until peer identity and independent approval are verified.
            uvicorn.run(app, uds=str(path), uds_perms=0o600, log_config=None)
            return 0
    except BrokerError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    finally:
        if args.command == "run" and sys.platform != "win32":
            # Server exit should remove the local endpoint.
            socket_path = os.getenv("AISRE_AUTH_BROKER_SOCKET")
            if socket_path:
                try:
                    Path(socket_path).expanduser().unlink(missing_ok=True)
                except OSError:
                    pass


if __name__ == "__main__":
    raise SystemExit(main())
