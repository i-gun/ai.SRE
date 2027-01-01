"""Jira Cloud project, dashboard, and issue operations client."""

from __future__ import annotations

import base64
import os
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

import requests


class JiraConfigError(Exception):
    """Raised when Jira configuration is invalid."""


class JiraValidationError(Exception):
    """Raised when Jira operation inputs fail validation checks."""


class JiraAPIError(Exception):
    """Raised when Jira API calls fail."""


@dataclass
class JiraConfig:
    host: str
    username: str
    api_token: str

    @classmethod
    def from_env(cls) -> "JiraConfig":
        host = os.getenv("JIRA_HOST", "").strip()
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
            raise JiraConfigError(
                "Missing required Jira environment variables: " + ", ".join(missing)
            )

        if not (host.startswith("https://") or host.startswith("http://")):
            raise JiraConfigError("JIRA_HOST must start with http:// or https://")

        return cls(
            host=host.rstrip("/"),
            username=username,
            api_token=api_token,
        )


class BrokerJiraClient:
    """Broker-backed subset of the Jira client."""

    @staticmethod
    def _execute(operation: str, payload: Dict[str, Any], *, approval_token: Optional[str] = None) -> Dict[str, Any]:
        from scripts.auth_broker.broker_client import BrokerClient, BrokerSession, BrokerUnavailableError

        try:
            with BrokerSession():
                client = BrokerClient()
                if approval_token:
                    return client.execute(operation, payload, approval_token=approval_token)
                return client.execute(operation, payload)
        except BrokerUnavailableError as exc:
            raise JiraAPIError(str(exc)) from exc

    def list_projects(self, *, limit: int = 25) -> List[Dict[str, Any]]:
        result = self._execute("jira.project_list", {"limit": JiraClient._normalize_limit(limit)})
        values = result.get("values", [])
        return values if isinstance(values, list) else []

    def list_dashboards(self, *, limit: int = 25) -> List[Dict[str, Any]]:
        result = self._execute("jira.dashboard_list", {"limit": JiraClient._normalize_limit(limit)})
        values = result.get("values", [])
        return values if isinstance(values, list) else []

    def search_issues(self, *, jql: str, limit: int = 25, fields: Optional[List[str]] = None) -> List[Dict[str, Any]]:
        normalized_jql = jql.strip()
        if not normalized_jql:
            raise JiraValidationError("JQL is required for Jira issue search.")
        payload: Dict[str, Any] = {"jql": normalized_jql, "limit": JiraClient._normalize_limit(limit)}
        if fields is not None:
            payload["fields"] = fields
        result = self._execute("jira.issue_search", payload)
        issues = result.get("issues", [])
        return issues if isinstance(issues, list) else []

    def get_issue(self, issue_key: str, *, fields: Optional[List[str]] = None) -> Dict[str, Any]:
        normalized_issue_key = JiraClient._normalize_issue_key(issue_key)
        payload: Dict[str, Any] = {"issue_key": normalized_issue_key}
        if fields is not None:
            payload["fields"] = fields
        result = self._execute("jira.issue_lookup", payload)
        if "fields" in result and isinstance(result["fields"], dict):
            return {"key": result.get("key", normalized_issue_key), "fields": result["fields"]}
        # Compatibility for broker implementations that return the narrow flat shape.
        return {"key": result.get("key", normalized_issue_key), "fields": {
            "summary": result.get("summary"),
            "status": {"name": result.get("status")} if result.get("status") is not None else None,
            "updated": result.get("updated"),
        }}

    def get_project_issue_types(self, *, project_key: str) -> List[str]:
        project_key = project_key.strip()
        if not project_key:
            raise JiraValidationError("project_key is required for issue type lookup.")
        result = self._execute("jira.project_issue_types", {"project_key": project_key})
        records = result.get("issue_types", [])
        if not isinstance(records, list):
            return []
        names = []
        for record in records:
            name = str(record.get("name") or "").strip() if isinstance(record, dict) else ""
            if name and name not in names:
                names.append(name)
        return names

    def create_issue(self, *, project_key: str, issue_type: str, summary: str, description: Optional[Any] = None,
                     assignee: Optional[str] = None, priority: Optional[str] = None,
                     labels: Optional[List[str]] = None, components: Optional[List[str]] = None,
                     extra_fields: Optional[Dict[str, Any]] = None, verify_issue_type_available: bool = True,
                     approval_token: Optional[str] = None) -> Dict[str, Any]:
        fields: Dict[str, Any] = {"project": {"key": project_key.strip()},
                                  "issuetype": {"name": issue_type.strip()}, "summary": summary.strip()}
        if description:
            fields["description"] = description
        if assignee:
            fields["assignee"] = {"id": assignee}
        if priority:
            fields["priority"] = {"name": priority}
        if labels:
            fields["labels"] = labels
        if components:
            fields["components"] = [{"name": item} for item in components]
        if extra_fields:
            fields.update(extra_fields)
        return self._execute("jira.issue_create", {"fields": fields}, approval_token=approval_token)

    def update_issue(self, issue_key: str, *, fields: Dict[str, Any], approval_token: Optional[str] = None) -> Dict[str, Any]:
        return self._execute("jira.issue_update", {"issue_key": JiraClient._normalize_issue_key(issue_key), "fields": fields},
                             approval_token=approval_token)

    def resolve_team_id_from_project_history(self, *, project_key: str, team_name: str, limit: int = 50) -> str:
        result = self._execute("jira.team_resolve", {"project_key": project_key, "team_name": team_name,
                                                       "limit": JiraClient._normalize_limit(limit)})
        team_id = result.get("team_id")
        if not isinstance(team_id, str) or not team_id:
            raise JiraValidationError("Unable to resolve team id")
        return team_id

    def add_attachment(self, issue_key: str, *, filename: str, content: bytes,
                       content_type: Optional[str] = None, approval_token: Optional[str] = None) -> Dict[str, Any]:
        if len(content) > 1024 * 1024:
            raise JiraValidationError("Attachment content exceeds 1 MiB")
        payload = {"issue_key": JiraClient._normalize_issue_key(issue_key), "filename": filename,
                   "content_base64": base64.b64encode(content).decode("ascii"),
                   "content_type": content_type or "application/octet-stream"}
        return self._execute("jira.issue_attachment", payload, approval_token=approval_token)

    def add_comment(self, issue_key: str, *, comment: str, approval_token: Optional[str] = None) -> Dict[str, Any]:
        return self._execute("jira.add_comment", {"issue_key": JiraClient._normalize_issue_key(issue_key), "body": comment.strip()},
                             approval_token=approval_token)

    def link_issues(self, *, inward_issue_key: str, outward_issue_key: str, link_type: str = "Relates",
                    comment: Optional[str] = None, approval_token: Optional[str] = None) -> Dict[str, Any]:
        payload: Dict[str, Any] = {"inward_issue_key": inward_issue_key, "outward_issue_key": outward_issue_key,
                                   "link_type": link_type}
        if comment:
            payload["comment"] = comment
        return self._execute("jira.issue_link", payload, approval_token=approval_token)

    def list_fields(self) -> List[Dict[str, Any]]:
        result = self._execute("jira.field_catalog", {})
        fields = result.get("fields", [])
        return fields if isinstance(fields, list) else []

    def get_create_meta(self, *, project_key: str, issue_type: str) -> Dict[str, Any]:
        return self._execute("jira.create_meta", {"project_key": project_key, "issue_type": issue_type})

    def __getattr__(self, name: str) -> Any:
        raise JiraAPIError(f"Jira method '{name}' is unavailable in broker mode")


class JiraClient:
    """Client wrapper for Jira Cloud project, dashboard, and issue operations."""

    PROJECT_SEARCH_PATH = "/rest/api/3/project/search"
    DASHBOARD_SEARCH_PATH = "/rest/api/3/dashboard/search"
    ISSUE_SEARCH_PATH = "/rest/api/3/search"
    ISSUE_PATH = "/rest/api/3/issue"
    CREATE_META_PATH = "/rest/api/3/issue/createmeta"
    FIELD_CATALOG_PATH = "/rest/api/3/field"
    PROJECT_STATUSES_PATH_TEMPLATE = "/rest/api/3/project/{project_key}/statuses"
    ISSUE_SEARCH_JQL_PATH = "/rest/api/3/search/jql"
    TEAM_FIELD_ID = "customfield_11002"
    DEFAULT_TIMEOUT_SECONDS = 30
    # Pause before recovery search after a failed creation attempt (seconds).
    CREATION_RECOVERY_PAUSE_SECONDS = 3

    DEFAULT_ISSUE_FIELDS = [
        "summary",
        "status",
        "assignee",
        "priority",
        "issuetype",
        "project",
        "labels",
        "updated",
    ]

    def __init__(self, config: JiraConfig):
        self.config = config
        self.session = requests.Session()
        self.session.auth = (config.username, config.api_token)
        self.session.headers.update(
            {
                "Accept": "application/json",
                "Content-Type": "application/json",
            }
        )

    @classmethod
    def from_env(cls) -> "JiraClient | BrokerJiraClient":
        if os.name == "nt" and os.getenv("JIRA_BROKER_MODE", "").strip().lower() in {"1", "true", "yes", "on"}:
            return BrokerJiraClient()
        return cls(JiraConfig.from_env())

    def _url(self, path: str) -> str:
        return f"{self.config.host}{path}"

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: Optional[Dict[str, Any]] = None,
        json: Optional[Dict[str, Any]] = None,
    ) -> Any:
        try:
            response = self.session.request(
                method=method,
                url=self._url(path),
                params=params,
                json=json,
                timeout=self.DEFAULT_TIMEOUT_SECONDS,
            )
        except requests.RequestException as exc:
            raise JiraAPIError(f"Jira request failed: {exc}") from exc

        if response.status_code >= 400:
            detail = self._safe_error_detail(response)
            raise JiraAPIError(f"Jira API error ({response.status_code}): {detail}")

        if response.status_code == 204 or not response.text.strip():
            return {}

        try:
            payload = response.json()
        except ValueError as exc:
            raise JiraAPIError("Jira returned non-JSON response") from exc

        return payload

    @staticmethod
    def _safe_error_detail(response: requests.Response) -> str:
        try:
            body = response.json()
        except ValueError:
            return response.text[:300] if response.text else "Unknown error"

        if isinstance(body, dict):
            messages: List[str] = []
            error_messages = body.get("errorMessages")
            if isinstance(error_messages, list):
                messages.extend(str(item) for item in error_messages if item)

            errors = body.get("errors")
            if isinstance(errors, dict):
                messages.extend(f"{key}: {value}" for key, value in errors.items())

            if messages:
                return "; ".join(messages)

            return str(body)

        return str(body)

    @staticmethod
    def _normalize_issue_key(issue_key: str) -> str:
        normalized = issue_key.strip()
        if not normalized:
            raise JiraValidationError("Issue key or ID is required.")
        return normalized

    @staticmethod
    def _normalize_limit(limit: int) -> int:
        if limit <= 0:
            raise JiraValidationError("Limit must be greater than zero.")
        return limit

    def list_projects(self, *, limit: int = 25) -> List[Dict[str, Any]]:
        payload = self._request(
            "GET",
            self.PROJECT_SEARCH_PATH,
            params={"maxResults": self._normalize_limit(limit)},
        )
        values = payload.get("values", [])
        if not isinstance(values, list):
            raise JiraAPIError("Jira project search returned an unexpected response shape")
        return values

    def list_dashboards(self, *, limit: int = 25) -> List[Dict[str, Any]]:
        payload = self._request(
            "GET",
            self.DASHBOARD_SEARCH_PATH,
            params={"maxResults": self._normalize_limit(limit)},
        )
        values = payload.get("values", [])
        if not isinstance(values, list):
            raise JiraAPIError("Jira dashboard search returned an unexpected response shape")
        return values

    def search_issues(
        self,
        *,
        jql: str,
        limit: int = 25,
        fields: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        normalized_jql = jql.strip()
        if not normalized_jql:
            raise JiraValidationError("JQL is required for Jira issue search.")

        payload = self._request(
            "POST",
            self.ISSUE_SEARCH_JQL_PATH,
            json={
                "jql": normalized_jql,
                "maxResults": self._normalize_limit(limit),
                "fields": fields or self.DEFAULT_ISSUE_FIELDS,
            },
        )
        issues = payload.get("issues", [])
        if not isinstance(issues, list):
            raise JiraAPIError("Jira issue search returned an unexpected response shape")
        return issues

    def get_issue(
        self,
        issue_key: str,
        *,
        fields: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        normalized_issue_key = self._normalize_issue_key(issue_key)
        return self._request(
            "GET",
            f"{self.ISSUE_PATH}/{normalized_issue_key}",
            params={"fields": ",".join(fields or self.DEFAULT_ISSUE_FIELDS)},
        )

    def get_project_issue_types(self, *, project_key: str) -> List[str]:
        normalized_project_key = project_key.strip()
        if not normalized_project_key:
            raise JiraValidationError("project_key is required for issue type lookup.")

        payload = self._request(
            "GET",
            self.PROJECT_STATUSES_PATH_TEMPLATE.format(project_key=normalized_project_key),
        )

        records: List[Dict[str, Any]] = []
        if isinstance(payload, list):
            records = [item for item in payload if isinstance(item, dict)]
        elif isinstance(payload, dict):
            # Defensive compatibility for potential proxies/wrappers.
            possible = payload.get("values") or payload.get("result") or []
            if isinstance(possible, list):
                records = [item for item in possible if isinstance(item, dict)]

        issue_types: List[str] = []
        seen = set()
        for item in records:
            name = str(item.get("name") or "").strip()
            if name and name.lower() not in seen:
                issue_types.append(name)
                seen.add(name.lower())

        return issue_types

    def ensure_issue_type_available(self, *, project_key: str, issue_type: str) -> None:
        normalized_project_key = project_key.strip()
        normalized_issue_type = issue_type.strip()

        if not normalized_project_key:
            raise JiraValidationError("project_key is required for issue type preflight.")
        if not normalized_issue_type:
            raise JiraValidationError("issue_type is required for issue type preflight.")

        available_issue_types = self.get_project_issue_types(project_key=normalized_project_key)
        if not available_issue_types:
            raise JiraValidationError(
                "Unable to verify issue type availability for project "
                f"'{normalized_project_key}'."
            )

        normalized_available = {name.lower(): name for name in available_issue_types}
        if normalized_issue_type.lower() not in normalized_available:
            raise JiraValidationError(
                f"Issue type '{normalized_issue_type}' is not available in project "
                f"'{normalized_project_key}'. Available types: {', '.join(available_issue_types)}"
            )

    def create_issue(
        self,
        *,
        project_key: str,
        issue_type: str,
        summary: str,
        description: Optional[Any] = None,
        assignee: Optional[str] = None,
        priority: Optional[str] = None,
        labels: Optional[List[str]] = None,
        components: Optional[List[str]] = None,
        extra_fields: Optional[Dict[str, Any]] = None,
        verify_issue_type_available: bool = True,
    ) -> Dict[str, Any]:
        normalized_project_key = project_key.strip()
        normalized_issue_type = issue_type.strip()
        normalized_summary = summary.strip()

        if not normalized_project_key:
            raise JiraValidationError("project_key is required for Jira issue creation.")
        if not normalized_issue_type:
            raise JiraValidationError("issue_type is required for Jira issue creation.")
        if not normalized_summary:
            raise JiraValidationError("summary is required for Jira issue creation.")

        if verify_issue_type_available:
            self.ensure_issue_type_available(
                project_key=normalized_project_key,
                issue_type=normalized_issue_type,
            )

        fields: Dict[str, Any] = {
            "project": {"key": normalized_project_key},
            "issuetype": {"name": normalized_issue_type},
            "summary": normalized_summary,
        }

        if isinstance(description, str):
            if description.strip():
                fields["description"] = description.strip()
        elif isinstance(description, dict):
            if description:
                fields["description"] = description
        elif description is not None:
            raise JiraValidationError(
                "description must be a non-empty string or Atlassian Document Format object."
            )
        if assignee and assignee.strip():
            fields["assignee"] = {"id": assignee.strip()}
        if priority and priority.strip():
            fields["priority"] = {"name": priority.strip()}
        if labels:
            fields["labels"] = [label.strip() for label in labels if label and label.strip()]
        if components:
            fields["components"] = [
                {"name": component.strip()}
                for component in components
                if component and component.strip()
            ]
        if extra_fields:
            fields.update(extra_fields)

        return self._request("POST", self.ISSUE_PATH, json={"fields": fields})

    def update_issue(self, issue_key: str, *, fields: Dict[str, Any]) -> Dict[str, Any]:
        normalized_issue_key = self._normalize_issue_key(issue_key)
        if not fields:
            raise JiraValidationError("At least one field change is required.")

        return self._request(
            "PUT",
            f"{self.ISSUE_PATH}/{normalized_issue_key}",
            json={"fields": fields},
        )

    def resolve_team_id_from_project_history(
        self,
        *,
        project_key: str,
        team_name: str,
        limit: int = 50,
    ) -> str:
        """Resolve Atlassian Team UUID for a project by sampling recent issues.

        Team fields of schema type `team` often do not expose allowedValues,
        so this method derives a safe UUID by matching visible team names on
        recent issues where Team is already populated.
        """
        normalized_project_key = project_key.strip()
        normalized_team_name = team_name.strip()
        if not normalized_project_key:
            raise JiraValidationError("project_key is required for team resolution.")
        if not normalized_team_name:
            raise JiraValidationError("team_name is required for team resolution.")

        payload = self._request(
            "POST",
            self.ISSUE_SEARCH_JQL_PATH,
            json={
                "jql": (
                    f'project = {normalized_project_key} '
                    'AND "Team[Team]" is not EMPTY ORDER BY updated DESC'
                ),
                "maxResults": self._normalize_limit(limit),
                "fields": [self.TEAM_FIELD_ID],
            },
        )

        issues = payload.get("issues", [])
        if not isinstance(issues, list):
            raise JiraAPIError("Jira team lookup returned an unexpected response shape")

        for issue in issues:
            if not isinstance(issue, dict):
                continue
            fields = issue.get("fields", {})
            if not isinstance(fields, dict):
                continue

            team_value = fields.get(self.TEAM_FIELD_ID)
            if not isinstance(team_value, dict):
                continue

            candidate_id = str(team_value.get("id") or "").strip()
            candidate_name = str(team_value.get("name") or team_value.get("title") or "").strip()
            if not candidate_id or not candidate_name:
                continue

            if candidate_name.lower() == normalized_team_name.lower():
                return candidate_id

        raise JiraValidationError(
            "Unable to resolve team id from project history for "
            f"project '{normalized_project_key}' and team '{normalized_team_name}'."
        )

    def set_issue_team(
        self,
        *,
        issue_key: str,
        team_id: Optional[str] = None,
        team_name: Optional[str] = None,
        project_key: Optional[str] = None,
        verify: bool = True,
    ) -> Dict[str, Any]:
        """Set Team field on an issue using UUID directly or resolved from history."""
        normalized_issue_key = self._normalize_issue_key(issue_key)
        normalized_team_id = (team_id or "").strip()

        if not normalized_team_id:
            normalized_team_name = (team_name or "").strip()
            normalized_project_key = (project_key or "").strip()
            if not normalized_team_name:
                raise JiraValidationError(
                    "Either team_id or team_name must be provided for Team field update."
                )
            if not normalized_project_key:
                raise JiraValidationError(
                    "project_key is required when resolving team_id from team_name."
                )
            normalized_team_id = self.resolve_team_id_from_project_history(
                project_key=normalized_project_key,
                team_name=normalized_team_name,
            )

        self.update_issue(
            normalized_issue_key,
            fields={self.TEAM_FIELD_ID: normalized_team_id},
        )

        if not verify:
            return {
                "issue_key": normalized_issue_key,
                "team_id": normalized_team_id,
                "team_name": None,
            }

        issue = self.get_issue(normalized_issue_key, fields=[self.TEAM_FIELD_ID])
        issue_fields = issue.get("fields", {}) if isinstance(issue, dict) else {}
        team_value = issue_fields.get(self.TEAM_FIELD_ID) if isinstance(issue_fields, dict) else None

        if not isinstance(team_value, dict):
            raise JiraValidationError(
                "Team update completed but verification could not read a team object from the issue."
            )

        applied_team_id = str(team_value.get("id") or "").strip()
        if applied_team_id != normalized_team_id:
            raise JiraValidationError(
                "Team update completed but verification mismatch was detected. "
                f"Expected team id '{normalized_team_id}', got '{applied_team_id or 'N/A'}'."
            )

        applied_team_name = str(team_value.get("name") or team_value.get("title") or "").strip() or None
        return {
            "issue_key": normalized_issue_key,
            "team_id": applied_team_id,
            "team_name": applied_team_name,
        }

    def add_attachment(
        self,
        issue_key: str,
        *,
        filename: str,
        content: bytes,
        content_type: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Upload a file attachment to an existing issue (multipart upload).

        Additive method used for incident->problem->Jira handoff support files
        (docs, images); does not affect CVE/secrets flow field mappings or scripts.
        Jira requires bypassing XSRF check via X-Atlassian-Token for this endpoint,
        so this bypasses the shared JSON session and issues a standalone request.
        """
        normalized_issue_key = self._normalize_issue_key(issue_key)
        normalized_filename = (filename or "").strip()
        if not normalized_filename:
            raise JiraValidationError("filename is required for attachment upload.")
        if not content:
            raise JiraValidationError("content is required for attachment upload.")

        try:
            response = requests.post(
                self._url(f"{self.ISSUE_PATH}/{normalized_issue_key}/attachments"),
                auth=(self.config.username, self.config.api_token),
                headers={"X-Atlassian-Token": "no-check", "Accept": "application/json"},
                files={
                    "file": (
                        normalized_filename,
                        content,
                        content_type or "application/octet-stream",
                    )
                },
                timeout=self.DEFAULT_TIMEOUT_SECONDS,
            )
        except requests.RequestException as exc:
            raise JiraAPIError(f"Jira attachment upload failed: {exc}") from exc

        if response.status_code >= 400:
            detail = self._safe_error_detail(response)
            raise JiraAPIError(
                f"Jira attachment upload error ({response.status_code}): {detail}"
            )

        try:
            payload = response.json()
        except ValueError as exc:
            raise JiraAPIError("Jira attachment upload returned non-JSON response") from exc

        if isinstance(payload, list) and payload:
            return payload[0]
        return {"raw": payload}

    def add_comment(self, issue_key: str, *, comment: str) -> Dict[str, Any]:
        normalized_issue_key = self._normalize_issue_key(issue_key)
        normalized_comment = comment.strip()
        if not normalized_comment:
            raise JiraValidationError("Comment body cannot be empty.")

        return self._request(
            "POST",
            f"{self.ISSUE_PATH}/{normalized_issue_key}/comment",
            json={"body": normalized_comment},
        )

    def link_issues(
        self,
        *,
        inward_issue_key: str,
        outward_issue_key: str,
        link_type: str = "Relates",
        comment: Optional[str] = None,
    ) -> Dict[str, Any]:
        normalized_inward_issue_key = self._normalize_issue_key(inward_issue_key)
        normalized_outward_issue_key = self._normalize_issue_key(outward_issue_key)
        normalized_link_type = link_type.strip() or "Relates"

        payload: Dict[str, Any] = {
            "type": {"name": normalized_link_type},
            "inwardIssue": {"key": normalized_inward_issue_key},
            "outwardIssue": {"key": normalized_outward_issue_key},
        }

        if comment and comment.strip():
            payload["comment"] = {"body": comment.strip()}

        return self._request("POST", "/rest/api/3/issueLink", json=payload)

    # ------------------------------------------------------------------
    # Field metadata (no probe issue required)
    # ------------------------------------------------------------------

    def list_fields(self) -> List[Dict[str, Any]]:
        """Return the global Jira field catalog visible to the configured identity."""
        payload = self._request("GET", self.FIELD_CATALOG_PATH)
        if not isinstance(payload, list):
            raise JiraAPIError("Jira field catalog returned an unexpected response shape.")
        return [field for field in payload if isinstance(field, dict)]

    def get_create_meta(self, *, project_key: str, issue_type: str) -> Dict[str, Any]:
        """Return field metadata for issue creation using the createmeta API.

        Returns a dict ``{"fields": {field_id: {schema, allowedValues, ...}}}``
        identical to the shape produced by the old editmeta endpoint, but without
        creating any throwaway probe issue.
        """
        normalized_project_key = project_key.strip()
        normalized_issue_type = issue_type.strip()
        if not normalized_project_key:
            raise JiraValidationError("project_key is required for create metadata lookup.")
        if not normalized_issue_type:
            raise JiraValidationError("issue_type is required for create metadata lookup.")

        payload = self._request(
            "GET",
            self.CREATE_META_PATH,
            params={
                "projectKeys": normalized_project_key,
                "issuetypeNames": normalized_issue_type,
                "expand": "projects.issuetypes.fields",
            },
        )
        projects = payload.get("projects", [])
        if not isinstance(projects, list) or not projects:
            raise JiraAPIError(
                f"createmeta returned no projects for '{normalized_project_key}'."
            )
        issue_types = projects[0].get("issuetypes", [])
        if not isinstance(issue_types, list) or not issue_types:
            raise JiraAPIError(
                f"createmeta returned no issue types for '{normalized_issue_type}' "
                f"in project '{normalized_project_key}'."
            )
        fields = issue_types[0].get("fields", {})
        if not isinstance(fields, dict):
            raise JiraAPIError("createmeta fields have an unexpected shape.")
        return {"fields": fields}

    # ------------------------------------------------------------------
    # Idempotent issue creation
    # ------------------------------------------------------------------

    def find_recent_issue(
        self,
        *,
        project_key: str,
        issue_type: str,
        summary: str,
        within_minutes: int = 30,
    ) -> Optional[Dict[str, Any]]:
        """Search for a recently created issue that exactly matches project/type/summary.

        Returns the first matching issue dict or ``None``.  Never raises — a
        search failure is treated as "not found" so callers can proceed safely.
        """
        escaped = summary.replace("\\", "\\\\").replace('"', '\\"')
        jql = (
            f'project = "{project_key}" AND issuetype = "{issue_type}" '
            f'AND summary ~ "{escaped}" AND created >= "-{within_minutes}m" '
            f'ORDER BY created DESC'
        )
        try:
            issues = self.search_issues(
                jql=jql,
                limit=10,
                fields=["summary", "status", "issuetype", "created"],
            )
        except (JiraAPIError, JiraValidationError):
            return None
        for issue in issues:
            f = issue.get("fields") or {}
            if str(f.get("summary", "")).strip().lower() == summary.strip().lower():
                return issue
        return None

    def idempotent_create_issue(
        self,
        *,
        project_key: str,
        issue_type: str,
        summary: str,
        description: Optional[Any] = None,
        assignee: Optional[str] = None,
        priority: Optional[str] = None,
        labels: Optional[List[str]] = None,
        components: Optional[List[str]] = None,
        extra_fields: Optional[Dict[str, Any]] = None,
        verify_issue_type_available: bool = True,
        recovery_window_minutes: int = 30,
    ) -> Tuple[Dict[str, Any], str]:
        """Create an issue idempotently; never leaves unreachable duplicate tickets.

        Returns a tuple ``(issue_payload, action)`` where *action* is one of:
        - ``"created"``            — fresh issue was created.
        - ``"recovered_existing"`` — a matching issue already existed; reused it.
        - ``"recovered_partial"``  — creation call failed but the issue was found
                                     afterward (e.g. network timeout after commit);
                                     the caller should update missing fields rather
                                     than retrying creation.

        Raises ``JiraAPIError`` or ``JiraValidationError`` only when creation
        genuinely fails and no partial issue can be found.
        """
        # Step 1: pre-flight duplicate check.
        existing = self.find_recent_issue(
            project_key=project_key,
            issue_type=issue_type,
            summary=summary,
            within_minutes=recovery_window_minutes,
        )
        if existing:
            return existing, "recovered_existing"

        # Step 2: attempt creation.
        try:
            created = self.create_issue(
                project_key=project_key,
                issue_type=issue_type,
                summary=summary,
                description=description,
                assignee=assignee,
                priority=priority,
                labels=labels,
                components=components,
                extra_fields=extra_fields,
                verify_issue_type_available=verify_issue_type_available,
            )
            return created, "created"
        except (JiraAPIError, requests.RequestException):
            # Step 3: pause, then search for a partial creation before giving up.
            time.sleep(self.CREATION_RECOVERY_PAUSE_SECONDS)
            recovered = self.find_recent_issue(
                project_key=project_key,
                issue_type=issue_type,
                summary=summary,
                within_minutes=5,
            )
            if recovered:
                return recovered, "recovered_partial"
            raise