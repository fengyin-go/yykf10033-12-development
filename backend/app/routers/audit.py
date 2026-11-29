"""内审取证授权接口：按案授权、抽查领取、签出/签入、冲突处置与回写核对。

这些接口是内审稽核与合同签订之间的取证入口，与通用资源路由分开，
因为授权、凭据和访问留档都需要携带审计上下文。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from app.services.audit_evidence import (
    SCOPE_DETAIL,
    SCOPE_REDACTED,
    audit_evidence_service,
)

router = APIRouter(prefix="/api/audit", tags=["内审取证"])


class AuthorizationPayload(BaseModel):
    audit_id: int
    contract_id: int
    scope: str = SCOPE_DETAIL
    issuer: str = "审批主管"
    valid_until: str | None = None
    note: str = ""


class RevokePayload(BaseModel):
    actor: str = "审批主管"
    reason: str = ""


class SamplePayload(BaseModel):
    audit_id: int
    contract_id: int
    auditor: str = "稽核员"
    round_no: str = "本轮"
    # 留空时使用审计单登记的「抽查范围」
    required_scope: str | None = None


class CheckoutPayload(BaseModel):
    scope: str = SCOPE_REDACTED
    handler: str = "经办"


class SignPayload(BaseModel):
    signer: str = "稽核员"
    note: str = ""


class ActorPayload(BaseModel):
    actor: str = "负责人"
    reason: str = ""


class DetailPayload(BaseModel):
    audit_id: int
    requester: str = "稽核员"
    purpose: str = "读取合同正文"


class PermissionPayload(BaseModel):
    audit_id: int
    contract_id: int
    scope: str = SCOPE_DETAIL


class EvidenceResultPayload(BaseModel):
    audit_id: int
    contract_id: int
    credential_id: int


class VerifyTodoPayload(BaseModel):
    auditor: str = "稽核员"
    conclusion: str = ""


# ---------------------------------------------------------------------------
# 授权
# ---------------------------------------------------------------------------
@router.get("/authorizations")
def list_authorizations(
    audit_id: int | None = None,
    contract_id: int | None = None,
    status: str | None = None,
    scope: str | None = None,
) -> dict[str, Any]:
    items = audit_evidence_service.list_authorizations(
        audit_id=audit_id, contract_id=contract_id, status=status, scope=scope)
    return {"items": items, "total": len(items)}


@router.post("/authorizations")
def issue_authorization(payload: AuthorizationPayload) -> dict[str, Any]:
    auth, message = audit_evidence_service.issue_authorization(
        payload.audit_id, payload.contract_id, payload.scope,
        issuer=payload.issuer, valid_until=payload.valid_until, note=payload.note)
    return {"ok": auth is not None, "message": message, "entry": auth}


@router.post("/authorizations/{auth_id}/revoke")
def revoke_authorization(auth_id: int, payload: RevokePayload) -> dict[str, Any]:
    result, message = audit_evidence_service.revoke_authorization(
        auth_id, actor=payload.actor, reason=payload.reason)
    return {"ok": result is not None, "message": message, "entry": result}


# ---------------------------------------------------------------------------
# 合同签订侧：按审计范围核验取证权限
# ---------------------------------------------------------------------------
@router.post("/verify-permission")
def verify_permission(payload: PermissionPayload) -> dict[str, Any]:
    return audit_evidence_service.verify_evidence_permission(
        payload.contract_id, payload.audit_id, payload.scope)


@router.get("/access-log")
def access_log(audit_id: int | None = None, contract_id: int | None = None) -> dict[str, Any]:
    items = audit_evidence_service.list_access_log(
        audit_id=audit_id, contract_id=contract_id)
    return {"items": items, "total": len(items)}


@router.post("/contracts/{contract_id}/detail")
def open_contract_detail(contract_id: int, payload: DetailPayload) -> dict[str, Any]:
    entry, message = audit_evidence_service.open_contract_detail(
        contract_id, payload.audit_id,
        requester=payload.requester, purpose=payload.purpose)
    if entry is None:
        raise HTTPException(status_code=403, detail=message)
    return {"ok": True, "message": message, "entry": entry}


# ---------------------------------------------------------------------------
# 抽查领取
# ---------------------------------------------------------------------------
@router.get("/samples")
def list_samples(
    audit_id: int | None = None,
    auditor: str | None = None,
    status: str | None = None,
) -> dict[str, Any]:
    items = audit_evidence_service.list_samples(
        audit_id=audit_id, auditor=auditor, status=status)
    return {"items": items, "total": len(items)}


@router.post("/samples")
def claim_sample(payload: SamplePayload) -> dict[str, Any]:
    sample, message = audit_evidence_service.claim_sample(
        payload.audit_id, payload.contract_id,
        auditor=payload.auditor, round_no=payload.round_no,
        required_scope=payload.required_scope)
    return {"ok": sample is not None, "message": message, "entry": sample}


@router.get("/samples/{sample_id}/eligibility")
def sample_eligibility(
    sample_id: int,
    required_scope: str | None = None,
    round_no: str | None = None,
) -> dict[str, Any]:
    return audit_evidence_service.sample_eligibility(
        sample_id, required_scope=required_scope, round_no=round_no)


# ---------------------------------------------------------------------------
# 签出 / 签入 / 终止
# ---------------------------------------------------------------------------
@router.post("/samples/{sample_id}/checkout")
def checkout(sample_id: int, payload: CheckoutPayload) -> dict[str, Any]:
    cred, message = audit_evidence_service.checkout(
        sample_id, scope=payload.scope, handler=payload.handler)
    return {"ok": cred is not None, "message": message, "entry": cred}


@router.get("/credentials")
def list_credentials(
    audit_id: int | None = None,
    contract_id: int | None = None,
    sample_id: int | None = None,
    status: str | None = None,
) -> dict[str, Any]:
    items = audit_evidence_service.list_credentials(
        audit_id=audit_id, contract_id=contract_id, sample_id=sample_id, status=status)
    return {"items": items, "total": len(items)}


@router.get("/round-credentials")
def list_round_credentials(
    audit_id: int,
    round_no: str | None = Query(default=None),
) -> dict[str, Any]:
    items = audit_evidence_service.list_round_credentials(audit_id, round_no)
    return {"items": items, "total": len(items)}


@router.post("/credentials/{credential_id}/checkin")
def checkin(credential_id: int, payload: SignPayload) -> dict[str, Any]:
    cred, message = audit_evidence_service.checkin(
        credential_id, signer=payload.signer, note=payload.note)
    return {"ok": cred is not None, "message": message, "entry": cred}


@router.post("/credentials/{credential_id}/terminate")
def terminate(credential_id: int, payload: ActorPayload) -> dict[str, Any]:
    cred, message = audit_evidence_service.terminate_pending(
        credential_id, actor=payload.actor, reason=payload.reason)
    return {"ok": cred is not None, "message": message, "entry": cred}


@router.get("/credentials/{credential_id}/verify")
def verify_credential(credential_id: int) -> dict[str, Any]:
    return audit_evidence_service.verify_credential(credential_id)


# ---------------------------------------------------------------------------
# 案件核对 / 回写
# ---------------------------------------------------------------------------
@router.get("/case-link")
def case_link(sample_id: int, credential_id: int) -> dict[str, Any]:
    return audit_evidence_service.verify_case_link(sample_id, credential_id)


@router.post("/evidence-results")
def submit_evidence_result(payload: EvidenceResultPayload) -> dict[str, Any]:
    todo, message = audit_evidence_service.submit_evidence_result(
        payload.contract_id, payload.audit_id, payload.credential_id)
    return {"ok": todo is not None, "message": message, "entry": todo}


@router.get("/todos")
def list_todos(
    audit_id: int | None = None,
    status: str | None = None,
) -> dict[str, Any]:
    items = audit_evidence_service.list_todos(audit_id=audit_id, status=status)
    return {"items": items, "total": len(items)}


@router.post("/todos/{todo_id}/verify")
def verify_todo(todo_id: int, payload: VerifyTodoPayload) -> dict[str, Any]:
    todo, message = audit_evidence_service.verify_evidence_todo(
        todo_id, auditor=payload.auditor, conclusion=payload.conclusion)
    return {"ok": todo is not None, "message": message, "entry": todo}
