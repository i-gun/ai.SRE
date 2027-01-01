"""FastAPI application for the local authentication broker."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import FastAPI, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from .core import (
    ApprovalRegistry,
    BrokerApprovalError,
    BrokerCallerError,
    BrokerConfigurationError,
    BrokerError,
    CredentialStore,
    validate_principal,
)
from .operations import BrokerOperationError, BrokerOperations, OPERATION_SPECS


class ExecuteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operation: str = Field(min_length=1, max_length=128)
    payload: Dict[str, Any] = Field(default_factory=dict)
    approval_token: Optional[str] = Field(default=None, max_length=128)


class ExecuteResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operation: str
    result: Dict[str, Any]


def load_broker_config() -> Dict[str, Any]:
    path_text = os.getenv("AISRE_AUTH_BROKER_CONFIG")
    if not path_text:
        raise BrokerConfigurationError("AISRE_AUTH_BROKER_CONFIG is required")
    path = Path(path_text).expanduser()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise BrokerConfigurationError("Broker configuration is unreadable") from exc
    if not isinstance(data, dict):
        raise BrokerConfigurationError("Broker configuration must be an object")
    return data


def create_app(*, profile_dir: Optional[Path] = None, config: Optional[Dict[str, Any]] = None,
               approvals: Optional[ApprovalRegistry] = None) -> FastAPI:
    app = FastAPI(title="ai.SRE local authentication broker", docs_url=None, redoc_url=None)
    app.state.store = CredentialStore(profile_dir)
    app.state.config = config or load_broker_config()
    app.state.approvals = approvals or ApprovalRegistry(ttl_seconds=120)

    @app.middleware("http")
    async def bound_request_size(request: Request, call_next):
        length = request.headers.get("content-length")
        if length:
            try:
                if int(length) > 2 * 1024 * 1024:
                    raise HTTPException(status_code=413, detail="Request is too large")
            except ValueError:
                raise HTTPException(status_code=400, detail="Invalid content length")
        return await call_next(request)

    @app.get("/v1/readiness")
    async def readiness(request: Request):
        try:
            app.state.store.validate_storage()
            app.state.store.load()
        except BrokerError:
            raise HTTPException(status_code=503, detail="Broker is not ready")
        return {"ready": True}

    @app.post("/v1/execute", response_model=ExecuteResponse)
    async def execute(request: ExecuteRequest, x_aisre_principal: Optional[str] = Header(default=None)):
        caller = (x_aisre_principal or "").strip()
        if not caller:
            raise HTTPException(status_code=401, detail="Caller principal is required")

        config = app.state.config
        allowed_principals = config.get("allowed_principals", [])
        try:
            validate_principal(caller, allowed_principals)
        except BrokerCallerError:
            raise HTTPException(status_code=403, detail="Caller principal is not authorized")

        spec = OPERATION_SPECS.get(request.operation)
        if spec is None:
            raise HTTPException(status_code=404, detail="Operation is not allowlisted")

        destinations = config.get("destinations", {}).get(spec.provider, [])
        if not isinstance(destinations, list) or len(destinations) != 1:
            raise HTTPException(status_code=503, detail="Provider destination must have exactly one configured host")
        target = str(destinations[0]).rstrip("/")

        if spec.classification == "write":
            mode = str(config.get("mode", "same-user"))
            if mode not in {"same-user", "isolated"}:
                raise HTTPException(status_code=503, detail="Broker write mode is invalid")
            if mode == "isolated":
                approver_channel = config.get("independent_approver_principals", [])
                if not isinstance(approver_channel, list) or not approver_channel:
                    raise HTTPException(status_code=403, detail="Independent write approval is unavailable")
                if not request.approval_token:
                    raise HTTPException(status_code=403, detail="Write approval is required")
                try:
                    app.state.approvals.consume(
                        request.approval_token,
                        request.operation,
                        request.payload,
                        caller,
                        target,
                    )
                except BrokerApprovalError:
                    raise HTTPException(status_code=403, detail="Approval is invalid")

        try:
            credentials = app.state.store.load()
            result = BrokerOperations(credentials, config["destinations"]).execute(request.operation, request.payload)
        except BrokerConfigurationError:
            raise HTTPException(status_code=503, detail="Credential storage is unavailable")
        except BrokerOperationError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except Exception:
            raise HTTPException(status_code=502, detail="Platform operation failed")

        return ExecuteResponse(operation=request.operation, result=result)

    @app.post("/v1/approval")
    async def issue_approval(request: Request, x_aisre_principal: Optional[str] = Header(default=None)):
        caller = (x_aisre_principal or "").strip()
        if not caller:
            raise HTTPException(status_code=401, detail="Approver principal is required")
        config = app.state.config
        approvers = config.get("independent_approver_principals", [])
        if not isinstance(approvers, list) or caller not in approvers:
            raise HTTPException(status_code=403, detail="Principal cannot approve writes")

        body = await request.json()
        if not isinstance(body, dict):
            raise HTTPException(status_code=400, detail="Invalid approval request")
        operation = body.get("operation")
        payload = body.get("payload")
        requester = body.get("requester")
        target = body.get("target")
        spec = OPERATION_SPECS.get(operation)
        if spec is None or spec.classification != "write" or not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="Only allowlisted write operations can be approved")
        if not isinstance(requester, str) or not isinstance(target, str):
            raise HTTPException(status_code=400, detail="Approval requester or target is invalid")
        allowlist = app.state.config.get("destinations", {})
        allowed_targets = {host.rstrip("/") for hosts in allowlist.values() if isinstance(hosts, list) for host in hosts}
        if target.rstrip("/") not in allowed_targets:
            raise HTTPException(status_code=403, detail="Approval target is not allowlisted")
        if caller == requester:
            raise HTTPException(status_code=403, detail="Approver cannot approve their own request")
        try:
            token = app.state.approvals.issue(operation, payload, requester, target, approver=caller)
        except BrokerApprovalError:
            raise HTTPException(status_code=403, detail="Approval could not be issued")
        return {"approval_token": token, "expires_in_seconds": 120}

    return app
