"""Narrow, typed platform operations for the authentication broker."""

from __future__ import annotations

import base64
import ipaddress
import re
import socket
from dataclasses import dataclass
from typing import Any, Dict, Optional
from urllib.parse import urlsplit

import requests
from pydantic import BaseModel, Field, field_validator


class BrokerOperationError(Exception):
    pass


class BrokerDestinationError(BrokerOperationError):
    pass


class IncidentLookupRequest(BaseModel):
    sys_id: str = Field(min_length=1, max_length=64)

    @field_validator("sys_id")
    @classmethod
    def validate_sys_id(cls, value: str) -> str:
        value = value.strip()
        if not re.fullmatch(r"[0-9a-fA-F]{32}", value):
            raise ValueError("sys_id must be a 32-character hexadecimal value")
        return value.lower()


class JiraLookupRequest(BaseModel):
    issue_key: str = Field(min_length=1, max_length=32)

    @field_validator("issue_key")
    @classmethod
    def validate_issue_key(cls, value: str) -> str:
        value = value.strip().upper()
        if not re.fullmatch(r"[A-Z][A-Z0-9]*-[1-9][0-9]{0,9}", value):
            raise ValueError("issue_key has an unsupported format")
        return value


class ConfluenceLookupRequest(BaseModel):
    page_id: str = Field(min_length=1, max_length=64)

    @field_validator("page_id")
    @classmethod
    def validate_page_id(cls, value: str) -> str:
        value = value.strip()
        if not value.isdigit():
            raise ValueError("page_id must contain digits only")
        return value


class NewRelicReadRequest(BaseModel):
    account_id: int = Field(gt=0, le=999999999999)


class JiraCommentRequest(BaseModel):
    issue_key: str = Field(min_length=1, max_length=32)
    body: str = Field(min_length=1, max_length=2000)

    @field_validator("issue_key")
    @classmethod
    def validate_issue_key(cls, value: str) -> str:
        value = value.strip().upper()
        if not re.fullmatch(r"[A-Z][A-Z0-9]*-[1-9][0-9]{0,9}", value):
            raise ValueError("issue_key has an unsupported format")
        return value


@dataclass(frozen=True)
class OperationSpec:
    name: str
    provider: str
    classification: str
    required_permission: str


OPERATION_SPECS = {
    "servicenow.auth_check": OperationSpec("servicenow.auth_check", "servicenow", "read", "table/incident read"),
    "servicenow.incident_lookup": OperationSpec("servicenow.incident_lookup", "servicenow", "read", "table/incident read"),
    "newrelic.auth_check": OperationSpec("newrelic.auth_check", "newrelic", "read", "NerdGraph query"),
    "newrelic.predefined_read": OperationSpec("newrelic.predefined_read", "newrelic", "read", "NerdGraph Logs query"),
    "jira.auth_check": OperationSpec("jira.auth_check", "jira", "read", "issue read"),
    "jira.project_list": OperationSpec("jira.project_list", "jira", "read", "project read"),
    "jira.dashboard_list": OperationSpec("jira.dashboard_list", "jira", "read", "dashboard read"),
    "jira.issue_search": OperationSpec("jira.issue_search", "jira", "read", "issue read"),
    "jira.issue_lookup": OperationSpec("jira.issue_lookup", "jira", "read", "issue read"),
    "jira.project_issue_types": OperationSpec("jira.project_issue_types", "jira", "read", "issue type read"),
    "jira.issue_create": OperationSpec("jira.issue_create", "jira", "write", "issue create"),
    "jira.issue_update": OperationSpec("jira.issue_update", "jira", "write", "issue edit"),
    "jira.team_resolve": OperationSpec("jira.team_resolve", "jira", "read", "issue read"),
    "jira.issue_attachment": OperationSpec("jira.issue_attachment", "jira", "write", "attachment add"),
    "jira.add_comment": OperationSpec("jira.add_comment", "jira", "write", "issue comment add"),
    "jira.issue_link": OperationSpec("jira.issue_link", "jira", "write", "issue link"),
    "jira.field_catalog": OperationSpec("jira.field_catalog", "jira", "read", "field read"),
    "jira.create_meta": OperationSpec("jira.create_meta", "jira", "read", "issue metadata read"),
    "confluence.auth_check": OperationSpec("confluence.auth_check", "confluence", "read", "page read"),
    "confluence.page_lookup": OperationSpec("confluence.page_lookup", "confluence", "read", "page read"),
}


def validate_destination(host: str, allowlist: Dict[str, Any], provider: str) -> str:
    if not isinstance(host, str):
        raise BrokerDestinationError("Configured destination is invalid")
    parts = urlsplit(host.strip().rstrip("/"))
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
        raise BrokerDestinationError("Only configured HTTPS destinations are allowed")
    if parts.port not in (None, 443):
        raise BrokerDestinationError("Configured destination port is not allowed")
    if urlsplit(host).query or urlsplit(host).fragment:
        raise BrokerDestinationError("Configured destination cannot contain query or fragment")

    allowed = allowlist.get(provider)
    if not isinstance(allowed, list) or host.rstrip("/") not in allowed:
        raise BrokerDestinationError("Destination is not allowlisted")

    hostname = parts.hostname.lower()
    if hostname.startswith("."):
        raise BrokerDestinationError("Invalid destination hostname")
    try:
        ipaddress.ip_address(hostname)
        raise BrokerDestinationError("Literal IP destinations are not allowed")
    except ValueError:
        pass

    try:
        addresses = {item[4][0] for item in socket.getaddrinfo(hostname, 443, type=socket.SOCK_STREAM)}
    except socket.gaierror as exc:
        raise BrokerDestinationError("Configured destination could not be resolved") from exc
    for address in addresses:
        parsed = ipaddress.ip_address(address)
        if parsed.is_private or parsed.is_loopback or parsed.is_link_local or parsed.is_reserved:
            raise BrokerDestinationError("Configured destination resolves to a prohibited address")
    return host.rstrip("/")


def _safe_json(response: requests.Response) -> Dict[str, Any]:
    if len(response.content) > 512 * 1024:
        raise BrokerOperationError("Platform response exceeded size limit")
    if not response.text:
        return {}
    try:
        data = response.json()
    except ValueError:
        raise BrokerOperationError("Platform returned an invalid JSON response")
    if not isinstance(data, dict):
        raise BrokerOperationError("Platform returned an invalid response shape")
    return data


def _request(method: str, url: str, *, auth: Any = None, headers: Optional[Dict[str, str]] = None,
             json_body: Optional[Dict[str, Any]] = None, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    session = requests.Session()
    session.trust_env = False
    try:
        response = session.request(
            method,
            url,
            auth=auth,
            headers=headers,
            json=json_body,
            params=params,
            timeout=20,
            allow_redirects=False,
        )
    except requests.Timeout:
        raise BrokerOperationError("Platform request timed out")
    except requests.RequestException:
        raise BrokerOperationError("Platform request failed")

    if response.status_code >= 400:
        raise BrokerOperationError(f"Platform request rejected (HTTP {response.status_code})")
    return _safe_json(response)


class BrokerOperations:
    def __init__(self, credentials: Dict[str, Any], allowlist: Dict[str, Any]):
        self.credentials = credentials
        self.allowlist = allowlist

    def execute(self, operation: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        spec = OPERATION_SPECS.get(operation)
        if spec is None:
            raise BrokerOperationError("Operation is not allowlisted")

        if operation.startswith("servicenow."):
            return self._servicenow(operation, payload)
        if operation.startswith("newrelic."):
            return self._newrelic(operation, payload)
        if operation.startswith("jira."):
            return self._jira(operation, payload)
        if operation.startswith("confluence."):
            return self._confluence(operation, payload)
        raise BrokerOperationError("Operation is not implemented")

    def _servicenow(self, operation: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        config = self.credentials.get("servicenow", {})
        host = validate_destination(str(config.get("host", "")), self.allowlist, "servicenow")
        auth_mode = config.get("auth_mode", "basic")
        if auth_mode not in {"basic", "oauth_client_credentials"}:
            raise BrokerOperationError("Unsupported ServiceNow authentication mode")

        auth = None
        headers = {"Accept": "application/json"}
        if auth_mode == "basic":
            username = config.get("username")
            password = config.get("password")
            if not isinstance(username, str) or not isinstance(password, str):
                raise BrokerConfigurationError("ServiceNow basic credentials are incomplete")
            auth = (username, password)
        else:
            raise BrokerOperationError("OAuth adapters require the maintained ServiceNow client")

        if operation == "servicenow.auth_check":
            data = _request("GET", f"{host}/api/now/table/incident", auth=auth,
                            headers=headers, params={"sysparm_limit": 1})
            return {"authenticated": True, "records_seen": len(data.get("result", []))}

        if operation == "servicenow.incident_lookup":
            request = IncidentLookupRequest.model_validate(payload)
            data = _request("GET", f"{host}/api/now/table/incident/{request.sys_id}", auth=auth,
                            headers=headers, params={"sysparm_fields": "number,short_description,state,sys_updated_on"})
            result = data.get("result", {})
            if not isinstance(result, dict):
                return {"found": False}
            return {"found": True, "number": result.get("number"), "short_description": result.get("short_description"),
                    "state": result.get("state"), "sys_updated_on": result.get("sys_updated_on")}
        raise BrokerOperationError("Operation is not implemented")

    def _newrelic(self, operation: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        config = self.credentials.get("newrelic", {})
        host = validate_destination(str(config.get("host", "https://api.newrelic.com")), self.allowlist, "newrelic")
        api_key = config.get("api_key")
        account_ids = config.get("account_ids")
        if not isinstance(api_key, str) or not isinstance(account_ids, list):
            raise BrokerConfigurationError("New Relic credentials are incomplete")
        headers = {"API-Key": api_key, "Content-Type": "application/json"}

        if operation == "newrelic.auth_check":
            query = "query { actor { user { name } } }"
            data = _request("POST", f"{host}/graphql", headers=headers,
                            json_body={"query": query})
            return {"authenticated": "data" in data and "actor" in data.get("data", {})}

        request = NewRelicReadRequest.model_validate(payload)
        if request.account_id not in account_ids:
            raise BrokerOperationError("New Relic account is not allowlisted")
        if operation == "newrelic.predefined_read":
            query = "query($accountId:Int!) { actor { account(id:$accountId) { name } } }"
            data = _request("POST", f"{host}/graphql", headers=headers,
                            json_body={"query": query, "variables": {"accountId": request.account_id}})
            account = data.get("data", {}).get("actor", {}).get("account", {})
            return {"account_id": request.account_id, "account_name": account.get("name")}
        raise BrokerOperationError("Operation is not implemented")

    def _jira(self, operation: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        config = self.credentials.get("jira", {})
        host = validate_destination(str(config.get("host", "")), self.allowlist, "jira")
        username = config.get("username")
        api_token = config.get("api_token")
        if not isinstance(username, str) or not isinstance(api_token, str):
            raise BrokerConfigurationError("Jira credentials are incomplete")
        auth = (username, api_token)

        if operation == "jira.auth_check":
            data = _request("GET", f"{host}/rest/api/3/myself", auth=auth,
                            headers={"Accept": "application/json"})
            return {"authenticated": True, "account_id": data.get("accountId")}

        if operation == "jira.project_list":
            limit = payload.get("limit", 25)
            if not isinstance(limit, int) or limit <= 0 or limit > 100:
                raise BrokerOperationError("limit must be an integer from 1 through 100")
            data = _request("GET", f"{host}/rest/api/3/project/search", auth=auth,
                            headers={"Accept": "application/json"}, params={"maxResults": limit})
            return {"values": data.get("values", [])}

        if operation == "jira.dashboard_list":
            limit = payload.get("limit", 25)
            if not isinstance(limit, int) or limit <= 0 or limit > 100:
                raise BrokerOperationError("limit must be an integer from 1 through 100")
            data = _request("GET", f"{host}/rest/api/3/dashboard/search", auth=auth,
                            headers={"Accept": "application/json"}, params={"maxResults": limit})
            return {"values": data.get("values", [])}

        if operation == "jira.issue_search":
            jql = payload.get("jql")
            limit = payload.get("limit", 25)
            fields = payload.get("fields")
            if not isinstance(jql, str) or not jql.strip() or len(jql) > 4000:
                raise BrokerOperationError("jql must be a non-empty string of at most 4000 characters")
            if not isinstance(limit, int) or limit <= 0 or limit > 100:
                raise BrokerOperationError("limit must be an integer from 1 through 100")
            if fields is not None and (not isinstance(fields, list) or not fields or
                                       any(not isinstance(field, str) or not field.strip() for field in fields)):
                raise BrokerOperationError("fields must be a non-empty list of field names")
            data = _request("POST", f"{host}/rest/api/3/search/jql", auth=auth,
                            headers={"Accept": "application/json", "Content-Type": "application/json"},
                            json_body={"jql": jql.strip(), "maxResults": limit,
                                       "fields": fields or ["summary", "status", "assignee", "priority",
                                                            "issuetype", "project", "labels", "updated"]})
            return {"issues": data.get("issues", [])}

        if operation == "jira.issue_lookup":
            request = JiraLookupRequest.model_validate(payload)
            requested_fields = payload.get("fields")
            if requested_fields is None:
                field_names = "summary,status,updated"
            elif (not isinstance(requested_fields, list) or not requested_fields or
                  any(not isinstance(field, str) or not field.strip() for field in requested_fields)):
                raise BrokerOperationError("fields must be a non-empty list of field names")
            else:
                field_names = ",".join(requested_fields)
            data = _request("GET", f"{host}/rest/api/3/issue/{request.issue_key}", auth=auth,
                            headers={"Accept": "application/json"}, params={"fields": field_names})
            fields = data.get("fields", {})
            if isinstance(fields, dict):
                status = fields.get("status")
                result_fields = dict(fields)
                if isinstance(status, dict):
                    result_fields["status"] = {"name": status.get("name")}
                return {"key": data.get("key"), "fields": result_fields}
            return {"key": data.get("key"), "fields": {}}

        if operation == "jira.project_issue_types":
            project_key = payload.get("project_key")
            if not isinstance(project_key, str) or not re.fullmatch(r"[A-Z][A-Z0-9]*", project_key.strip().upper()) or len(project_key.strip()) > 32:
                raise BrokerOperationError("project_key is invalid")
            data = _request("GET", f"{host}/rest/api/3/project/{project_key.strip().upper()}/statuses", auth=auth,
                            headers={"Accept": "application/json"})
            return {"issue_types": data if isinstance(data, list) else data.get("values", [])}

        if operation == "jira.issue_create":
            fields = payload.get("fields")
            if not isinstance(fields, dict) or not fields:
                raise BrokerOperationError("fields must be a non-empty Jira fields object")
            data = _request("POST", f"{host}/rest/api/3/issue", auth=auth,
                            headers={"Accept": "application/json", "Content-Type": "application/json"},
                            json_body={"fields": fields})
            return {"key": data.get("key")}

        if operation == "jira.issue_update":
            issue_key = payload.get("issue_key")
            fields = payload.get("fields")
            if not isinstance(issue_key, str):
                raise BrokerOperationError("issue_key is required")
            try:
                normalized_key = JiraLookupRequest.model_validate({"issue_key": issue_key}).issue_key
            except Exception as exc:
                raise BrokerOperationError("issue_key is invalid") from exc
            if not isinstance(fields, dict) or not fields:
                raise BrokerOperationError("fields must be a non-empty Jira fields object")
            _request("PUT", f"{host}/rest/api/3/issue/{normalized_key}", auth=auth,
                     headers={"Accept": "application/json", "Content-Type": "application/json"},
                     json_body={"fields": fields})
            return {"key": normalized_key, "updated": True}

        if operation == "jira.team_resolve":
            project_key = payload.get("project_key")
            team_name = payload.get("team_name")
            limit = payload.get("limit", 50)
            if not isinstance(project_key, str) or not isinstance(team_name, str):
                raise BrokerOperationError("project_key and team_name are required")
            if not isinstance(limit, int) or limit <= 0 or limit > 100:
                raise BrokerOperationError("limit must be an integer from 1 through 100")
            data = _request("POST", f"{host}/rest/api/3/search/jql", auth=auth,
                            headers={"Accept": "application/json", "Content-Type": "application/json"},
                            json_body={"jql": f'project = {project_key.strip()} AND "Team[Team]" is not EMPTY ORDER BY updated DESC',
                                       "maxResults": limit, "fields": ["customfield_11002"]})
            for issue in data.get("issues", []):
                fields = issue.get("fields", {}) if isinstance(issue, dict) else {}
                team = fields.get("customfield_11002") if isinstance(fields, dict) else None
                if isinstance(team, dict):
                    candidate_name = str(team.get("name") or team.get("title") or "").strip()
                    candidate_id = str(team.get("id") or "").strip()
                    if candidate_name.lower() == team_name.strip().lower() and candidate_id:
                        return {"team_id": candidate_id, "team_name": candidate_name}
            raise BrokerOperationError("Unable to resolve team name")

        if operation == "jira.issue_attachment":
            issue_key = payload.get("issue_key")
            filename = payload.get("filename")
            content_base64 = payload.get("content_base64")
            content_type = payload.get("content_type")
            if not isinstance(issue_key, str) or not isinstance(filename, str) or not filename.strip():
                raise BrokerOperationError("issue_key and filename are required")
            if not isinstance(content_base64, str) or not content_base64:
                raise BrokerOperationError("content_base64 is required")
            try:
                normalized_key = JiraLookupRequest.model_validate({"issue_key": issue_key}).issue_key
                content = base64.b64decode(content_base64, validate=True)
            except Exception as exc:
                raise BrokerOperationError("Attachment payload is invalid") from exc
            if len(content) > 1024 * 1024:
                raise BrokerOperationError("Attachment content exceeds 1 MiB")
            if not isinstance(content_type, str) or not content_type.strip():
                content_type = "application/octet-stream"
            session = requests.Session()
            session.trust_env = False
            try:
                response = session.post(
                    f"{host}/rest/api/3/issue/{normalized_key}/attachments",
                    auth=auth,
                    headers={"X-Atlassian-Token": "no-check", "Accept": "application/json"},
                    files={"file": (filename.strip(), content, content_type.strip())},
                    timeout=20,
                    allow_redirects=False,
                )
            except requests.RequestException as exc:
                raise BrokerOperationError("Attachment upload failed") from exc
            if response.status_code >= 400:
                raise BrokerOperationError(f"Platform request rejected (HTTP {response.status_code})")
            data = _safe_json(response)
            if isinstance(data, list) and data:
                return {"attachment": data[0]}
            return {"attachment": data}

        if operation == "jira.add_comment":
            request = JiraCommentRequest.model_validate(payload)
            data = _request("POST", f"{host}/rest/api/3/issue/{request.issue_key}/comment", auth=auth,
                            headers={"Accept": "application/json", "Content-Type": "application/json"},
                            json_body={"body": {"type": "doc", "version": 1,
                                               "content": [{"type": "paragraph", "content": [{"type": "text", "text": request.body}]}]}})
            return {"key": data.get("key"), "comment_id": data.get("id")}

        if operation == "jira.issue_link":
            inward = payload.get("inward_issue_key")
            outward = payload.get("outward_issue_key")
            link_type = payload.get("link_type", "Relates")
            comment = payload.get("comment")
            if not isinstance(inward, str) or not isinstance(outward, str):
                raise BrokerOperationError("inward_issue_key and outward_issue_key are required")
            if not isinstance(link_type, str) or not link_type.strip():
                raise BrokerOperationError("link_type must be a non-empty string")
            try:
                inward_key = JiraLookupRequest.model_validate({"issue_key": inward}).issue_key
                outward_key = JiraLookupRequest.model_validate({"issue_key": outward}).issue_key
            except Exception as exc:
                raise BrokerOperationError("Issue link keys are invalid") from exc
            body = {
                "type": {"name": link_type.strip()},
                "inwardIssue": {"key": inward_key},
                "outwardIssue": {"key": outward_key},
            }
            if isinstance(comment, str) and comment.strip():
                body["comment"] = {"body": comment.strip()}
            data = _request("POST", f"{host}/rest/api/3/issueLink", auth=auth,
                            headers={"Accept": "application/json", "Content-Type": "application/json"},
                            json_body=body)
            return {"linked": True, "link_id": data.get("id")}

        if operation == "jira.field_catalog":
            data = _request("GET", f"{host}/rest/api/3/field", auth=auth,
                            headers={"Accept": "application/json"})
            if not isinstance(data, list):
                raise BrokerOperationError("Jira field catalog returned an unexpected response")
            return {"fields": [field for field in data if isinstance(field, dict)]}

        if operation == "jira.create_meta":
            project_key = payload.get("project_key")
            issue_type = payload.get("issue_type")
            if not isinstance(project_key, str) or not project_key.strip():
                raise BrokerOperationError("project_key is required")
            if not isinstance(issue_type, str) or not issue_type.strip():
                raise BrokerOperationError("issue_type is required")
            data = _request("GET", f"{host}/rest/api/3/issue/createmeta", auth=auth,
                            headers={"Accept": "application/json"},
                            params={"projectKeys": project_key.strip(), "issuetypeNames": issue_type.strip(),
                                    "expand": "projects.issuetypes.fields"})
            projects = data.get("projects", [])
            if not isinstance(projects, list) or not projects:
                raise BrokerOperationError("createmeta returned no projects")
            issue_types = projects[0].get("issuetypes", [])
            fields = issue_types[0].get("fields", {}) if isinstance(issue_types, list) and issue_types else {}
            return {"fields": fields}
        raise BrokerOperationError("Operation is not implemented")

    def _confluence(self, operation: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        config = self.credentials.get("confluence", {})
        host = validate_destination(str(config.get("host", "")), self.allowlist, "confluence")
        username = config.get("username")
        api_token = config.get("api_token")
        space_keys = config.get("space_keys")
        if not isinstance(username, str) or not isinstance(api_token, str) or not isinstance(space_keys, list):
            raise BrokerConfigurationError("Confluence credentials are incomplete")
        auth = (username, api_token)

        if operation == "confluence.auth_check":
            data = _request("GET", f"{host}/wiki/api/v2/spaces", auth=auth,
                            headers={"Accept": "application/json"}, params={"limit": 1})
            return {"authenticated": True, "spaces_seen": len(data.get("results", []))}

        if operation == "confluence.page_lookup":
            request = ConfluenceLookupRequest.model_validate(payload)
            data = _request("GET", f"{host}/wiki/api/v2/pages/{request.page_id}", auth=auth,
                            headers={"Accept": "application/json"},
                            params={"body-format": "storage"})
            page_space = data.get("spaceId")
            if not isinstance(page_space, str):
                raise BrokerOperationError("Platform response omitted page scope")
            return {"id": data.get("id"), "title": data.get("title")}
        raise BrokerOperationError("Operation is not implemented")
