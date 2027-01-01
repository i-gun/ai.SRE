#!/usr/bin/env python3
"""Shared Jira auth/bootstrap and HTTP JSON request helpers."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import requests
from requests.auth import HTTPBasicAuth

from bootstrap_shared import bootstrap_paths


PROJECT_ROOT = Path(__file__).resolve().parents[2]
JIRA_SKILL_PATH = PROJECT_ROOT / ".github" / "skills" / "jira-issue-operations"


def load_config() -> Tuple[str, HTTPBasicAuth]:
    windows_broker_mode = os.name == "nt" and os.getenv("JIRA_BROKER_MODE", "").strip().lower() in {"1", "true", "yes", "on"}
    if not windows_broker_mode:
        bootstrap_paths(skill_paths=[JIRA_SKILL_PATH], override_env=True)

    if os.getenv("JIRA_BROKER_MODE", "").strip().lower() in {"1", "true", "yes", "on"}:
        from auth_broker.broker_client import BrokerClient

        class BrokerAuth:
            def __init__(self) -> None:
                self.client = BrokerClient()

            def execute(self, method: str, path: str, payload: Optional[Dict[str, Any]] = None) -> Any:
                if method == "GET" and path.startswith("/rest/api/3/issue/"):
                    issue_key = path.rsplit("/", 1)[-1].upper()
                    return {"result": self.client.execute("jira.issue_lookup", {"issue_key": issue_key})}
                if method == "POST" and path.endswith("/comment"):
                    issue_key = path.split("/issue/", 1)[1].split("/", 1)[0].upper()
                    body = (payload or {}).get("body")
                    if isinstance(body, dict):
                        text_parts = []
                        for block in body.get("content", []):
                            for item in block.get("content", []):
                                if isinstance(item.get("text"), str):
                                    text_parts.append(item["text"])
                        body_text = " ".join(text_parts)
                    else:
                        body_text = str(body or "")
                    return {"result": self.client.execute("jira.add_comment", {"issue_key": issue_key, "body": body_text})}
                raise RuntimeError("This Jira script operation is not allowlisted in broker mode")

        return "broker://local", BrokerAuth()  # type: ignore[return-value]

    host = os.getenv("JIRA_HOST", "").strip().rstrip("/")
    username = os.getenv("JIRA_USERNAME", "").strip()
    api_token = os.getenv("JIRA_API_TOKEN", "").strip()

    missing = [
        name
        for name, value in [
            ("JIRA_HOST", host),
            ("JIRA_USERNAME", username),
            ("JIRA_API_TOKEN", api_token),
        ]
        if not value
    ]
    if missing:
        raise RuntimeError(f"Missing Jira credentials: {', '.join(missing)}")

    return host, HTTPBasicAuth(username, api_token)


def request_json(
    method: str,
    host: str,
    auth: HTTPBasicAuth,
    path: str,
    *,
    payload: Optional[Dict[str, Any]] = None,
    params: Optional[Dict[str, Any]] = None,
) -> Any:
    headers = {"Accept": "application/json"}
    if payload is not None:
        headers["Content-Type"] = "application/json"

    if hasattr(auth, "execute"):
        data = auth.execute(method, path, payload)
        return data.get("result") if isinstance(data, dict) else data

    response = requests.request(
        method,
        f"{host}{path}",
        auth=auth,
        headers=headers,
        json=payload,
        params=params,
        timeout=30,
    )
    response.raise_for_status()
    if not response.text:
        return {}
    return response.json()
