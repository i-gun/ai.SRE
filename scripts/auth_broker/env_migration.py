"""Explicit, one-time migration of integration settings into encrypted storage."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from scripts.bootstrap_shared import iter_env_raw

from .core import BrokerConfigurationError, CredentialStore


PREFIX_GROUPS = {
    "AZURE_": "azuregit",
    "AZUREPORTAL_": "azureportal",
    "CONFLUENCE_": "confluence",
    "DYNATRACE_": "dynatrace",
    "EMAILER_": "emailer",
    "GITHUB_": "github",
    "GIT_": "git",
    "GPG_": "gpg",
    "JIRA_": "jira",
    "NEWRELIC_": "newrelic",
    "SERVICENOW_": "servicenow",
}
SHARED_KEYS = {"ENVIRONMENT_PROFILE", "REQUESTS_CA_BUNDLE"}
MIGRATION_KEY = "_env_migration"


def _https_origin(value: str) -> str | None:
    try:
        parts = urlsplit(value.strip())
        if (parts.scheme != "https" or not parts.hostname or parts.username or parts.password
                or parts.port not in (None, 443) or parts.path not in ("", "/") or parts.query or parts.fragment):
            return None
    except ValueError:
        return None
    return value.strip().rstrip("/")


def _provider_entries(values: dict[str, str]) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    jira_host = _https_origin(values.get("JIRA_HOST", ""))
    jira_user = values.get("JIRA_USERNAME", "").strip()
    jira_token = values.get("JIRA_API_TOKEN", "").strip()
    if jira_host and jira_user and jira_token:
        result["jira"] = {"host": jira_host, "username": jira_user, "api_token": jira_token}

    nr_key = values.get("NEWRELIC_API_KEY", "").strip()
    raw_ids = [value.strip() for value in values.get("NEWRELIC_ACCOUNT_IDS", "").split(",") if value.strip()]
    if nr_key and raw_ids and all(value.isascii() and value.isdigit() and len(value) <= 12 and int(value) > 0 for value in raw_ids):
        result["newrelic"] = {"host": "https://api.newrelic.com", "api_key": nr_key,
                              "account_ids": [int(value) for value in raw_ids]}
    return result


def migrate_env(store: CredentialStore, source: Path, *, replace_existing: bool = False) -> dict[str, list[str]]:
    if not source.is_file():
        raise BrokerConfigurationError("Migration source is not an accessible file")
    try:
        if source.stat().st_size > 1024 * 1024:
            raise BrokerConfigurationError("Migration source is too large")
        groups: dict[str, dict[str, str]] = {}
        values: dict[str, str] = {}
        for key, value in iter_env_raw(source):
            group = "shared" if key in SHARED_KEYS else next(
                (name for prefix, name in PREFIX_GROUPS.items() if key.startswith(prefix)), None
            )
            if group is None:
                continue
            if key in values:
                raise BrokerConfigurationError("Migration source contains duplicate integration keys")
            values[key] = value
            groups.setdefault(group, {})[key] = value
    except (OSError, UnicodeError) as exc:
        raise BrokerConfigurationError("Migration source could not be read") from exc

    if not groups:
        raise BrokerConfigurationError("Migration source has no recognized integration settings")
    existing = store.load() if store.credential_path.exists() else {}
    if MIGRATION_KEY in existing:
        raise BrokerConfigurationError("A source migration has already been completed for this broker profile")
    providers = _provider_entries(values)
    conflicts = sorted(set(providers) & set(existing))
    if conflicts and not replace_existing:
        raise BrokerConfigurationError("Existing provider credentials would be replaced: " + ", ".join(conflicts))
    merged = dict(existing)
    merged.update(providers)
    merged[MIGRATION_KEY] = {"version": 1, "groups": groups}
    store.enroll(merged)
    return {"stored_groups": sorted(groups), "adapter_entries": sorted(providers)}