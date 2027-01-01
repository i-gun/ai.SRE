"""Narrow opt-in client for integrations migrating to the local broker."""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict

import httpx


class BrokerUnavailableError(RuntimeError):
    pass


class BrokerSession:
    """Opt-in lifecycle helper for an agent or script process."""

    def __enter__(self) -> "BrokerSession":
        self._owns_broker = False
        if os.name == "nt":
            from .windows_pipe import request

            name = os.getenv("AISRE_AUTH_BROKER_PIPE")
            if not name or not os.getenv("AISRE_AUTH_BROKER_CONFIG"):
                raise BrokerUnavailableError("Broker mode requires AISRE_AUTH_BROKER_PIPE and AISRE_AUTH_BROKER_CONFIG")
            try:
                if request(name, {"action": "readiness"}).get("status") == 200:
                    return self
            except (OSError, ValueError):
                pass
            try:
                result = subprocess.run(
                    [sys.executable, "-m", "scripts.auth_broker.cli", "start"],
                    cwd=str(Path(__file__).resolve().parents[2]), env=os.environ.copy(),
                    capture_output=True, text=True, timeout=10, check=False,
                )
            except (OSError, subprocess.TimeoutExpired) as exc:
                raise BrokerUnavailableError("Could not start broker for agent session") from exc
            if result.returncode != 0:
                raise BrokerUnavailableError("Broker did not start for agent session")
            self._owns_broker = "Broker started for this agent session." in result.stdout
            return self
        socket_path = os.getenv("AISRE_AUTH_BROKER_SOCKET")
        if not socket_path:
            raise BrokerUnavailableError("Broker mode requires AISRE_AUTH_BROKER_SOCKET")
        if not os.getenv("AISRE_AUTH_BROKER_CONFIG"):
            raise BrokerUnavailableError("Broker mode requires AISRE_AUTH_BROKER_CONFIG")
        if not Path(socket_path).expanduser().is_socket():
            try:
                result = subprocess.run(
                    [sys.executable, "-m", "scripts.auth_broker.cli", "start"],
                    cwd=str(Path(__file__).resolve().parents[2]),
                    env=os.environ.copy(),
                    capture_output=True,
                    text=True,
                    timeout=10,
                    check=False,
                )
            except (OSError, subprocess.TimeoutExpired) as exc:
                raise BrokerUnavailableError("Could not start broker for agent session") from exc
            if result.returncode != 0:
                raise BrokerUnavailableError("Broker did not start for agent session")
            self._owns_broker = True
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        if getattr(self, "_owns_broker", False):
            subprocess.run(
                [sys.executable, "-m", "scripts.auth_broker.cli", "stop"],
                cwd=str(Path(__file__).resolve().parents[2]),
                env=os.environ.copy(),
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )


class BrokerClient:
    def __init__(self, socket_path: str | None = None, principal: str | None = None):
        self.socket_path = socket_path or os.getenv("AISRE_AUTH_BROKER_SOCKET")
        self.principal = principal or os.getenv("AISRE_AUTH_BROKER_PRINCIPAL") or os.getenv("USERNAME") or os.getenv("USER")

    def execute(self, operation: str, payload: Dict[str, Any], *, approval_token: str | None = None) -> Dict[str, Any]:
        if os.name == "nt":
            from .windows_pipe import request

            name = os.getenv("AISRE_AUTH_BROKER_PIPE")
            if not name:
                raise BrokerUnavailableError("Broker mode requires AISRE_AUTH_BROKER_PIPE")
            try:
                body: Dict[str, Any] = {"operation": operation, "payload": payload}
                if approval_token:
                    body["approval_token"] = approval_token
                response = request(name, {"action": "execute", "body": body})
            except (OSError, ValueError) as exc:
                raise BrokerUnavailableError("Broker pipe is unavailable") from exc
            status = response.get("status")
            if status != 200:
                body = response.get("body")
                detail = body.get("detail") if isinstance(body, dict) else None
                if isinstance(detail, str) and re.fullmatch(r"Platform request rejected \(HTTP [1-5][0-9]{2}\)", detail):
                    raise BrokerUnavailableError(detail)
                raise BrokerUnavailableError(f"Broker rejected operation (HTTP {status})")
            data = response.get("body")
            if not isinstance(data, dict) or not isinstance(data.get("result"), dict):
                raise BrokerUnavailableError("Broker returned an invalid response")
            return data["result"]
        if not self.socket_path:
            raise BrokerUnavailableError("Broker mode requires AISRE_AUTH_BROKER_SOCKET")
        if not self.principal:
            raise BrokerUnavailableError("Broker mode requires an authorized local principal")
        path = Path(self.socket_path).expanduser()
        if not path.is_socket():
            raise BrokerUnavailableError("Broker transport socket is unavailable")

        transport = httpx.HTTPTransport(uds=str(path), retries=0)
        try:
            with httpx.Client(transport=transport, timeout=20.0, follow_redirects=False) as client:
                response = client.post(
                    "http://unix/v1/execute",
                    json={"operation": operation, "payload": payload, **({"approval_token": approval_token} if approval_token else {})},
                    headers={"X-AISRE-Principal": self.principal},
                )
        except httpx.HTTPError as exc:
            raise BrokerUnavailableError("Broker transport failed") from exc
        if response.status_code >= 400:
            raise BrokerUnavailableError(f"Broker rejected operation (HTTP {response.status_code})")
        data = response.json()
        if not isinstance(data, dict) or not isinstance(data.get("result"), dict):
            raise BrokerUnavailableError("Broker returned an invalid response")
        return data["result"]
