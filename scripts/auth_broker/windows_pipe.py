"""Owner-restricted local named-pipe transport for Windows."""

from __future__ import annotations

import json
import re
from typing import Any, Callable

import pywintypes
import win32api
import win32con
import win32file
import win32pipe
import win32security


MAX_MESSAGE_SIZE = 512 * 1024
PIPE_PREFIX = "\\\\.\\pipe\\"
FIRST_PIPE_INSTANCE = 0x00080000
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


def pipe_name(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"\\\\\.\\pipe\\[A-Za-z0-9._-]{1,120}", value):
        raise ValueError("Invalid local broker pipe name")
    return value


def current_user_sid():
    token = win32security.OpenProcessToken(win32api.GetCurrentProcess(), win32con.TOKEN_QUERY)
    try:
        return win32security.GetTokenInformation(token, win32security.TokenUser)[0]
    finally:
        token.Close()


def _process_user_sid(process_id: int):
    process = win32api.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, process_id)
    try:
        token = win32security.OpenProcessToken(process, win32con.TOKEN_QUERY)
        try:
            return win32security.GetTokenInformation(token, win32security.TokenUser)[0]
        finally:
            token.Close()
    finally:
        process.Close()


def _security_attributes(owner_sid):
    acl = win32security.ACL()
    acl.AddAccessAllowedAce(win32security.ACL_REVISION, win32con.GENERIC_READ | win32con.GENERIC_WRITE, owner_sid)
    descriptor = win32security.SECURITY_DESCRIPTOR()
    descriptor.SetSecurityDescriptorDacl(1, acl, 0)
    attributes = pywintypes.SECURITY_ATTRIBUTES()
    attributes.SECURITY_DESCRIPTOR = descriptor
    return attributes


def _encode(message: dict[str, Any]) -> bytes:
    data = json.dumps(message, separators=(",", ":")).encode("utf-8")
    if len(data) > MAX_MESSAGE_SIZE:
        raise ValueError("Broker message is too large")
    return data


def _decode(data: bytes) -> dict[str, Any]:
    if len(data) > MAX_MESSAGE_SIZE:
        raise ValueError("Broker message is too large")
    message = json.loads(data.decode("utf-8"))
    if not isinstance(message, dict):
        raise ValueError("Invalid broker message")
    return message


def serve(name: str, handler: Callable[[dict[str, Any], str], dict[str, Any]], *, ready=None, once=False) -> None:
    name = pipe_name(name)
    owner_sid = current_user_sid()
    handle = win32pipe.CreateNamedPipe(
        name, win32pipe.PIPE_ACCESS_DUPLEX | FIRST_PIPE_INSTANCE,
        win32pipe.PIPE_TYPE_MESSAGE | win32pipe.PIPE_READMODE_MESSAGE | win32pipe.PIPE_WAIT | win32pipe.PIPE_REJECT_REMOTE_CLIENTS,
        1, MAX_MESSAGE_SIZE, MAX_MESSAGE_SIZE, 5000, _security_attributes(owner_sid),
    )
    try:
        if ready is not None:
            ready.set()
        while True:
            try:
                try:
                    win32pipe.ConnectNamedPipe(handle, None)
                except pywintypes.error as exc:
                    if exc.winerror != 535:
                        raise
                win32security.ImpersonateNamedPipeClient(handle)
                try:
                    token = win32security.OpenThreadToken(win32api.GetCurrentThread(), win32con.TOKEN_QUERY, True)
                    try:
                        caller_sid = win32security.GetTokenInformation(token, win32security.TokenUser)[0]
                    finally:
                        token.Close()
                finally:
                    win32security.RevertToSelf()
                if caller_sid != owner_sid:
                    raise PermissionError("Broker pipe caller is not the owner")
                account, _, _ = win32security.LookupAccountSid(None, caller_sid)
                _, data = win32file.ReadFile(handle, MAX_MESSAGE_SIZE + 1)
                message = _decode(data)
                response = handler(message, account)
                win32file.WriteFile(handle, _encode(response))
                if message.get("action") == "stop" and response.get("stopped") is True:
                    return
            except (OSError, ValueError, pywintypes.error):
                pass
            finally:
                try:
                    win32pipe.DisconnectNamedPipe(handle)
                except pywintypes.error:
                    pass
            if once:
                return
    finally:
        handle.Close()


def serve_app(name: str, app, *, ready=None) -> None:
    from fastapi.testclient import TestClient

    with TestClient(app, raise_server_exceptions=False) as client:
        def dispatch(message: dict[str, Any], caller: str) -> dict[str, Any]:
            action = message.get("action")
            if action == "stop":
                return {"stopped": True}
            if action == "readiness":
                response = client.get("/v1/readiness")
            elif action == "execute":
                body = message.get("body")
                if not isinstance(body, dict) or len(_encode(body)) > 16 * 1024:
                    return {"status": 400, "body": {"detail": "Invalid request"}}
                response = client.post("/v1/execute", json=body, headers={"X-AISRE-Principal": caller})
            else:
                return {"status": 400, "body": {"detail": "Invalid request"}}
            return {"status": response.status_code, "body": response.json()}

        serve(name, dispatch, ready=ready)


def request(name: str, message: dict[str, Any], timeout_ms: int = 1000, *, expected_process_id: int | None = None) -> dict[str, Any]:
    try:
        return _request(name, message, timeout_ms, expected_process_id)
    except pywintypes.error as exc:
        raise OSError("Broker pipe operation failed") from exc


def _request(name: str, message: dict[str, Any], timeout_ms: int, expected_process_id: int | None) -> dict[str, Any]:
    name = pipe_name(name)
    win32pipe.WaitNamedPipe(name, timeout_ms)
    handle = win32file.CreateFile(
        name, win32con.GENERIC_READ | win32con.GENERIC_WRITE, 0, None,
        win32con.OPEN_EXISTING, win32con.SECURITY_SQOS_PRESENT | (win32security.SecurityImpersonation << 16), None,
    )
    try:
        process_id = win32pipe.GetNamedPipeServerProcessId(handle)
        if expected_process_id is not None and process_id != expected_process_id:
            raise PermissionError("Broker pipe server process does not match")
        if _process_user_sid(process_id) != current_user_sid():
            raise PermissionError("Broker pipe server is not the current user")
        win32pipe.SetNamedPipeHandleState(handle, win32pipe.PIPE_READMODE_MESSAGE, None, None)
        win32file.WriteFile(handle, _encode(message))
        _, data = win32file.ReadFile(handle, MAX_MESSAGE_SIZE + 1)
        return _decode(data)
    finally:
        handle.Close()