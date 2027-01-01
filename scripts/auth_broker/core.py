"""Security core for the local ai.SRE authentication broker."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import stat
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, Optional

import keyring
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


class BrokerError(Exception):
    pass


class BrokerConfigurationError(BrokerError):
    pass


class BrokerApprovalError(BrokerError):
    pass


class BrokerCallerError(BrokerError):
    pass


def redact(value: Any) -> str:
    """Best-effort secret redaction for logs and exceptions."""
    if value is None:
        return ""
    text = str(value)
    return "<redacted>" if text else ""


class CredentialStore:
    FORMAT_VERSION = 1

    def __init__(self, profile_dir: Optional[Path] = None):
        self.profile_dir = profile_dir or default_profile_dir()
        self.credential_path = self.profile_dir / "credentials.json"
        self.keyring_service = "ai.SRE-auth-broker"
        self.keyring_name = "master-key-v1"

    def validate_storage(self) -> None:
        self.profile_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        if sys.platform != "win32":
            current = stat.S_IMODE(self.profile_dir.stat().st_mode)
            if current & 0o077:
                raise BrokerConfigurationError("Credential directory permissions are too open")
            if not os.access(self.profile_dir, os.W_OK | os.X_OK):
                raise BrokerConfigurationError("Credential directory is not accessible")

    def _require_secure_keyring(self) -> Any:
        try:
            backend = keyring.get_keyring()
            name = f"{backend.__class__.__module__}.{backend.__class__.__name__}".lower()
        except Exception as exc:
            raise BrokerConfigurationError("Secure OS keyring is unavailable") from exc

        unavailable = ("fail", "plaintext", "basic", "memory", "null")
        if any(token in name for token in unavailable):
            raise BrokerConfigurationError("Insecure or unavailable keyring backend")
        if sys.platform.startswith("linux") and "secretservice" not in name:
            raise BrokerConfigurationError("Linux secure keyring backend is unavailable or locked")
        return backend

    def _get_or_create_key(self) -> bytes:
        backend = self._require_secure_keyring()
        try:
            encoded = keyring.get_password(self.keyring_service, self.keyring_name)
        except Exception as exc:
            raise BrokerConfigurationError("Secure keyring could not be opened") from exc
        if encoded:
            key = bytes.fromhex(encoded)
            if len(key) != 32:
                raise BrokerConfigurationError("Broker master key has invalid length")
            return key

        key = os.urandom(32)
        try:
            keyring.set_password(self.keyring_service, self.keyring_name, key.hex())
        except Exception as exc:
            raise BrokerConfigurationError("Could not store broker master key") from exc
        return key

    def _load_key(self) -> bytes:
        backend = self._require_secure_keyring()
        try:
            encoded = keyring.get_password(self.keyring_service, self.keyring_name)
        except Exception as exc:
            raise BrokerConfigurationError("Secure keyring could not be opened") from exc
        if not encoded:
            raise BrokerConfigurationError("Broker master key is missing")
        key = bytes.fromhex(encoded)
        if len(key) != 32:
            raise BrokerConfigurationError("Broker master key has invalid length")
        return key

    def enroll(self, credentials: Dict[str, Any]) -> None:
        self.validate_storage()
        payload = json.dumps(credentials, sort_keys=True, separators=(",", ":")).encode("utf-8")
        if len(payload) > 256 * 1024:
            raise BrokerConfigurationError("Credential payload is too large")
        key = self._get_or_create_key()
        nonce = os.urandom(12)
        ciphertext = AESGCM(key).encrypt(nonce, payload, b"ai.SRE/auth-broker/v1")
        envelope = {
            "version": self.FORMAT_VERSION,
            "nonce": nonce.hex(),
            "ciphertext": ciphertext.hex(),
        }
        encoded = json.dumps(envelope, separators=(",", ":")).encode("utf-8")
        descriptor = None
        temporary = None
        try:
            descriptor, temporary = tempfile.mkstemp(prefix="credentials.", suffix=".tmp", dir=self.profile_dir)
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(encoded)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, self.credential_path)
            if sys.platform != "win32":
                os.chmod(self.credential_path, 0o600)
        except OSError as exc:
            raise BrokerConfigurationError("Could not write credential storage") from exc
        finally:
            if temporary and os.path.exists(temporary):
                os.unlink(temporary)

    def load(self) -> Dict[str, Any]:
        self.validate_storage()
        try:
            raw = self.credential_path.read_bytes()
        except FileNotFoundError:
            raise BrokerConfigurationError("No enrolled credentials")
        except OSError as exc:
            raise BrokerConfigurationError("Credential file is inaccessible") from exc
        if len(raw) > 512 * 1024:
            raise BrokerConfigurationError("Credential file is too large")
        if sys.platform != "win32":
            if stat.S_IMODE(self.credential_path.stat().st_mode) & 0o077:
                raise BrokerConfigurationError("Credential file permissions are too open")
        try:
            envelope = json.loads(raw.decode("utf-8"))
            if envelope.get("version") != self.FORMAT_VERSION:
                raise BrokerConfigurationError("Unsupported credential storage version")
            nonce = bytes.fromhex(envelope["nonce"])
            ciphertext = bytes.fromhex(envelope["ciphertext"])
        except (UnicodeDecodeError, json.JSONDecodeError, KeyError, ValueError, TypeError):
            raise BrokerConfigurationError("Credential file is corrupt")

        key = self._load_key()
        try:
            plaintext = AESGCM(key).decrypt(nonce, ciphertext, b"ai.SRE/auth-broker/v1")
        except InvalidTag:
            raise BrokerConfigurationError("Credential integrity check failed")
        try:
            result = json.loads(plaintext.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise BrokerConfigurationError("Decrypted credential data is invalid")
        if not isinstance(result, dict):
            raise BrokerConfigurationError("Credential data must be an object")
        return result

    def delete(self) -> bool:
        try:
            self.credential_path.unlink()
        except FileNotFoundError:
            return False
        except OSError as exc:
            raise BrokerConfigurationError("Could not delete credential storage") from exc
        return True

    def rotate_key(self) -> None:
        """Re-encrypt credentials under a fresh 32-byte master key."""
        credentials = self.load()
        old_key = self._load_key()
        self._require_secure_keyring()
        new_key = os.urandom(32)

        payload = json.dumps(credentials, sort_keys=True, separators=(",", ":")).encode("utf-8")
        nonce = os.urandom(12)
        ciphertext = AESGCM(new_key).encrypt(nonce, payload, b"ai.SRE/auth-broker/v1")
        envelope = {"version": self.FORMAT_VERSION, "nonce": nonce.hex(), "ciphertext": ciphertext.hex()}
        temporary = self.profile_dir / "credentials.rotate.tmp"
        temporary.write_text(json.dumps(envelope, separators=(",", ":")), encoding="utf-8")

        try:
            keyring.set_password(self.keyring_service, self.keyring_name, new_key.hex())
        except Exception as exc:
            temporary.unlink(missing_ok=True)
            raise BrokerConfigurationError("Could not save rotated broker master key") from exc
        try:
            os.replace(temporary, self.credential_path)
        except OSError:
            temporary.unlink(missing_ok=True)
            try:
                keyring.set_password(self.keyring_service, self.keyring_name, old_key.hex())
            except Exception:
                pass
            raise BrokerConfigurationError("Could not replace credential storage during key rotation")
        if sys.platform != "win32":
            os.chmod(self.credential_path, 0o600)


def default_profile_dir() -> Path:
    if sys.platform == "win32":
        base = os.getenv("LOCALAPPDATA") or os.getenv("APPDATA")
        if not base:
            raise BrokerConfigurationError("Windows local application data directory is unavailable")
        return Path(base) / "ai.SRE" / "auth-broker"
    if sys.platform == "darwin":
        base = os.getenv("HOME")
        if not base:
            raise BrokerConfigurationError("macOS home directory is unavailable")
        return Path(base) / "Library" / "Application Support" / "ai.SRE" / "auth-broker"
    base = os.getenv("XDG_CONFIG_HOME")
    if base:
        return Path(base) / "ai-sre" / "auth-broker"
    home = os.getenv("HOME")
    if not home:
        raise BrokerConfigurationError("Linux home directory is unavailable")
    return Path(home) / ".config" / "ai-sre" / "auth-broker"


@dataclass(frozen=True)
class Approval:
    operation: str
    payload_digest: str
    caller: str
    target: str
    expires_at: float


class ApprovalRegistry:
    def __init__(self, ttl_seconds: int = 120):
        self.ttl_seconds = ttl_seconds
        self._approvals: Dict[str, Approval] = {}

    @staticmethod
    def payload_digest(operation: str, payload: Dict[str, Any], caller: str, target: str) -> str:
        canonical = json.dumps(
            {"operation": operation, "payload": payload, "caller": caller, "target": target},
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        return hashlib.sha256(canonical).hexdigest()

    def issue(self, operation: str, payload: Dict[str, Any], caller: str, target: str,
              approver: str) -> str:
        if not approver or approver == caller:
            raise BrokerApprovalError("Approver must be independently authorized")
        digest = self.payload_digest(operation, payload, caller, target)
        nonce = os.urandom(16).hex()
        token = hmac.new(os.urandom(32), nonce.encode("ascii"), hashlib.sha256).hexdigest()
        self._approvals[token] = Approval(operation, digest, caller, target, time.time() + self.ttl_seconds)
        return token

    def consume(self, token: str, operation: str, payload: Dict[str, Any], caller: str, target: str) -> None:
        approval = self._approvals.pop(token, None)
        if approval is None:
            raise BrokerApprovalError("Approval is invalid or already used")
        if time.time() >= approval.expires_at:
            raise BrokerApprovalError("Approval has expired")
        digest = self.payload_digest(operation, payload, caller, target)
        if not hmac.compare_digest(digest, approval.payload_digest):
            raise BrokerApprovalError("Approval payload does not match")
        if not hmac.compare_digest(operation, approval.operation):
            raise BrokerApprovalError("Approval operation does not match")
        if not hmac.compare_digest(caller, approval.caller):
            raise BrokerApprovalError("Approval caller does not match")
        if not hmac.compare_digest(target, approval.target):
            raise BrokerApprovalError("Approval target does not match")


def validate_principal(caller: str, allowed: Iterable[str]) -> None:
    allowed_set = set(allowed)
    if caller not in allowed_set:
        raise BrokerCallerError("Caller principal is not authorized")
