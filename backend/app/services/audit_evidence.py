"""按案的审计取证授权与取证凭据领域服务。

解决内审稽核与合同签订之间的取证权限缺口：
- 内审稽核登记「审计范围」（抽查范围）后，可以按案件（合同）签发**审计取证授权**，
  授权范围彼此独立：``合同明细``（读取合同正文）与 ``脱敏取证``（签出/签入脱敏稿）。
- 稽核员领取合同抽查时，必须携带至少一项有效取证授权。
- 经办受理签出请求时封存待签脱敏稿，稽核员签入后凭据固化为审计记录。
- 授权撤回不会改写已经签入的签认记录；待签凭据与撤回冲突时，负责人可按取证范围
  终止待签凭据，也可以依赖同案独立的本轮脱敏取证授权继续签入。
- 任何读取合同正文的入口都要先核验 ``合同明细`` 授权，越权提交被拒且不触碰凭据留档。
- 合同签订产出的取证结果回写到内审待办，稽核员核对「抽查案件」与「凭据案件」一致。
"""
from __future__ import annotations

import datetime as _dt
from typing import Any

import app.store as _store_mod

from app.services.base import BaseModuleService

AUTH_TABLE = "audit_authorization"
SAMPLE_TABLE = "audit_sample"
CRED_TABLE = "audit_credential"
TODO_TABLE = "audit_evidence_todo"
LOG_TABLE = "audit_access_log"

SCOPE_DETAIL = "合同明细"
SCOPE_REDACTED = "脱敏取证"
VALID_SCOPES = (SCOPE_DETAIL, SCOPE_REDACTED)

AUTH_ACTIVE = "有效"
AUTH_REVOKED = "已撤销"
AUTH_EXPIRED = "已过期"

CRED_PENDING = "待签"
CRED_SIGNED = "已签入"
CRED_TERMINATED = "已终止"

SAMPLE_CLAIMED = "已领取"
SAMPLE_COUNTED = "已计入"
SAMPLE_TERMINATED = "已终止"

TODO_PENDING = "待核对"
TODO_VERIFIED = "已核对"


def _db():
    """动态获取数据仓库，兼容测试里的 importlib.reload。"""
    return _store_mod.store


def _today() -> str:
    return _dt.date.today().isoformat()


def _now() -> str:
    return _dt.datetime.now().isoformat(timespec="seconds")


def _next_id(table: str) -> int:
    rows = _db().rows(table)
    return max((int(row.get("id", 0)) for row in rows), default=0) + 1


def _case_no(contract: dict[str, Any]) -> str:
    """案件编号取合同编号；缺失时退回合同主键，保证抽查与凭据可横向比对。"""
    return str(contract.get("合同编号") or f"合同#{contract.get('id', '')}")


def _as_bool(value: Any) -> bool:
    return value is True or str(value).lower() in ("true", "1", "是")


class AuditEvidenceService(BaseModuleService):
    """审计取证授权服务：授权、抽查、签出/签入、冲突处置与回写核对。"""

    MODULE = AUTH_TABLE
    ENTITY = "审计取证授权"
    OPERATION_TERM = "签发授权"
    LIST_FIELDS = [
        "授权编号", "关联审计", "关联合同", "案件编号", "授权范围",
        "签发人", "签发日期", "有效期至", "版本", "备注说明",
    ]
    REQUIRED_FIELDS = ["关联审计", "关联合同", "授权范围"]
    STATUS_ORDER = [AUTH_ACTIVE, AUTH_REVOKED, AUTH_EXPIRED]
    ACTION_RULES = {"签发授权": AUTH_ACTIVE, "撤销授权": AUTH_REVOKED}
    NEGATIVE_ACTIONS = ["撤销授权"]

    # ------------------------------------------------------------------
    # 内部工具
    # ------------------------------------------------------------------
    @staticmethod
    def _contract(contract_id: int) -> dict[str, Any] | None:
        return _db().find("contract", contract_id)

    @staticmethod
    def _audit(audit_id: int) -> dict[str, Any] | None:
        return _db().find("internal_audit", audit_id)

    @staticmethod
    def _auth_active(auth: dict[str, Any] | None, today: str | None = None) -> bool:
        if auth is None or auth.get("status") != AUTH_ACTIVE:
            return False
        until = str(auth.get("有效期至") or "—").strip()
        if until in ("", "—", "-", "None"):
            return True
        return until >= (today or _today())

    def _active_authorizations(
        self, audit_id: int, contract_id: int, scope: str | None = None,
    ) -> list[dict[str, Any]]:
        today = _today()
        rows = [
            row for row in _db().rows(AUTH_TABLE)
            if int(row.get("审计单id", 0)) == int(audit_id)
            and int(row.get("合同id", 0)) == int(contract_id)
            and (scope is None or row.get("授权范围") == scope)
            and self._auth_active(row, today)
        ]
        if scope is not None:
            rows.sort(key=lambda row: int(row.get("版本", 0)))
        return rows

    def _active_authorization(
        self, audit_id: int, contract_id: int, scope: str,
    ) -> dict[str, Any] | None:
        rows = self._active_authorizations(audit_id, contract_id, scope)
        return rows[-1] if rows else None

    @staticmethod
    def _credentials_for_sample(sample_id: int) -> list[dict[str, Any]]:
        return [
            row for row in _db().rows(CRED_TABLE)
            if int(row.get("抽查id", 0)) == int(sample_id)
        ]

    @staticmethod
    def _pending_credentials(audit_id: int, contract_id: int) -> list[dict[str, Any]]:
        return [
            row for row in _db().rows(CRED_TABLE)
            if int(row.get("审计单id", 0)) == int(audit_id)
            and int(row.get("合同id", 0)) == int(contract_id)
            and row.get("status") == CRED_PENDING
        ]

    @staticmethod
    def _redacted_draft(contract: dict[str, Any]) -> dict[str, Any]:
        """封存待签脱敏稿：只保留可核对的结构字段，敏感正文一律脱敏。"""
        return {
            "合同编号": contract.get("合同编号", ""),
            "合同状态": contract.get("合同状态", ""),
            "关联申请": "***（申请人身份信息已脱敏）",
            "借款金额": "***",
            "年利率": "***",
            "还款方式": contract.get("还款方式", ""),
            "脱敏字段": ["关联申请", "借款金额", "年利率"],
            "脱敏说明": "待签脱敏稿由经办封存，稽核员签入后方可归档",
        }

    @staticmethod
    def _credential_label(cred: dict[str, Any]) -> str:
        return f"{cred.get('授权范围', '')}/v{cred.get('实际签出版本', '')}"

    @staticmethod
    def _check_credential_complete(cred: dict[str, Any]) -> bool:
        """可用凭据必须同时标出授权范围与实际签出版本。"""
        return bool(str(cred.get("授权范围") or "").strip()
                    and str(cred.get("实际签出版本") or "").strip())

    # ------------------------------------------------------------------
    # 授权
    # ------------------------------------------------------------------
    def issue_authorization(
        self,
        audit_id: int,
        contract_id: int,
        scope: str,
        *,
        issuer: str = "审批主管",
        valid_until: str | None = None,
        note: str = "",
    ) -> tuple[dict[str, Any] | None, str]:
        """按案签发一项审计取证授权，授权范围只能是合同明细或脱敏取证。"""
        audit = self._audit(audit_id)
        if audit is None:
            return None, f"审计单 {audit_id} 不存在，无法签发取证授权"
        contract = self._contract(contract_id)
        if contract is None:
            return None, f"合同 {contract_id} 不存在，无法签发取证授权"
        if scope not in VALID_SCOPES:
            return None, f"授权范围「{scope}」不合法，应为{'/'.join(VALID_SCOPES)}"

        same = [
            row for row in _db().rows(AUTH_TABLE)
            if int(row.get("审计单id", 0)) == int(audit_id)
            and int(row.get("合同id", 0)) == int(contract_id)
            and row.get("授权范围") == scope
        ]
        version = max((int(row.get("版本", 0)) for row in same), default=0) + 1
        case_no = _case_no(contract)
        auth = {
            "id": _next_id(AUTH_TABLE),
            "status": AUTH_ACTIVE,
            "pending": False,
            "abnormal": False,
            "授权编号": f"AUTH-{len(_db().rows(AUTH_TABLE)) + 1:04d}",
            "关联审计": f"审计#{audit_id}-{audit.get('审计范围', '')}",
            "审计单id": audit_id,
            "审计范围": audit.get("审计范围", ""),
            "关联合同": f"合同#{contract_id}-{case_no}",
            "合同id": contract_id,
            "案件编号": case_no,
            "授权范围": scope,
            "签发人": issuer or "审批主管",
            "签发日期": _today(),
            "有效期至": valid_until or "—",
            "版本": version,
            "备注说明": note or f"按案签发{scope}取证授权（v{version}）",
        }
        _db().rows(AUTH_TABLE).append(auth)
        return auth, f"已按案签发{scope}取证授权 {auth['授权编号']}（v{version}）"

    def revoke_authorization(
        self, auth_id: int, *, actor: str = "审批主管", reason: str = "",
    ) -> tuple[dict[str, Any] | None, str]:
        """撤回一项授权，并报告同案待签凭据的冲突与独立授权依据。

        撤回只改变本项授权；待签凭据不会被静默改写，负责人可以显式终止，
        也可以继续依赖同案、同范围的其他有效授权完成签入。
        """
        auth = _db().find(AUTH_TABLE, auth_id)
        if auth is None:
            return None, f"取证授权 {auth_id} 不存在"
        if auth.get("status") != AUTH_ACTIVE:
            return None, f"取证授权 {auth_id} 当前状态为{auth.get('status')}，不能重复撤回"

        auth["status"] = AUTH_REVOKED
        auth["pending"] = False
        auth["abnormal"] = True
        auth["撤回人"] = actor
        auth["撤回时间"] = _now()
        auth["撤回原因"] = reason or "主管撤回取证权限"

        conflicts: list[dict[str, Any]] = []
        for cred in self._pending_credentials(
            int(auth.get("审计单id", 0)), int(auth.get("合同id", 0)),
        ):
            independent = self._active_authorization(
                int(cred.get("审计单id", 0)),
                int(cred.get("合同id", 0)),
                str(cred.get("授权范围", "")),
            )
            conflicts.append({
                "凭据id": cred.get("id"),
                "凭据编号": cred.get("凭据编号"),
                "授权范围": cred.get("授权范围"),
                "实际签出版本": cred.get("实际签出版本"),
                "status": cred.get("status"),
                "can_terminate": cred.get("status") == CRED_PENDING,
                "independent_authorization": independent.get("授权编号") if independent else None,
                "independent_version": independent.get("版本") if independent else None,
                "可继续签入": independent is not None,
            })

        payload = {
            "authorization": auth,
            "conflicts": conflicts,
            "independent_scope_preserved": any(
                item["independent_authorization"] for item in conflicts
            ),
        }
        scope_label = auth.get("授权范围", "")
        if conflicts:
            message = (
                f"已撤回{scope_label}授权 {auth.get('授权编号')}；"
                f"同案仍有 {len(conflicts)} 份待签凭据，可按取证范围终止，"
                "或在存在同范围独立授权时继续签入"
            )
        else:
            message = f"已撤回{scope_label}授权 {auth.get('授权编号')}"
        return payload, message

    def verify_evidence_permission(
        self, contract_id: int, audit_id: int, scope: str = SCOPE_DETAIL,
    ) -> dict[str, Any]:
        """合同签订侧的入口：按审计范围核验取证权限，不产生任何凭据写入。"""
        contract = self._contract(contract_id)
        audit = self._audit(audit_id)
        if contract is None:
            return {"allowed": False, "scope": scope, "message": f"合同 {contract_id} 不存在"}
        if audit is None:
            return {"allowed": False, "scope": scope, "message": f"审计单 {audit_id} 不存在"}
        auth = self._active_authorization(audit_id, contract_id, scope)
        return {
            "allowed": auth is not None,
            "scope": scope,
            "audit_id": audit_id,
            "contract_id": contract_id,
            "case_no": _case_no(contract),
            "authorization": auth,
            "version": auth.get("版本") if auth else None,
            "message": (
                f"取证权限有效：{auth.get('授权编号')}（{scope} v{auth.get('版本')}）"
                if auth else f"无有效的{scope}取证授权，不能按该范围取证"
            ),
        }

    def list_authorizations(
        self, *, audit_id: int | None = None, contract_id: int | None = None,
        status: str | None = None, scope: str | None = None,
    ) -> list[dict[str, Any]]:
        rows = list(_db().rows(AUTH_TABLE))
        if audit_id is not None:
            rows = [r for r in rows if int(r.get("审计单id", 0)) == int(audit_id)]
        if contract_id is not None:
            rows = [r for r in rows if int(r.get("合同id", 0)) == int(contract_id)]
        if status:
            rows = [r for r in rows if r.get("status") == status]
        if scope:
            rows = [r for r in rows if r.get("授权范围") == scope]
        return rows

    # ------------------------------------------------------------------
    # 抽查领取
    # ------------------------------------------------------------------
    def claim_sample(
        self,
        audit_id: int,
        contract_id: int,
        *,
        auditor: str = "稽核员",
        round_no: str = "本轮",
        required_scope: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        """稽核员领取合同抽查：必须持有至少一项有效取证授权。

        本轮要求范围默认取审计单登记的「抽查范围」（内审稽核可填写），
        未登记时退回合同明细。
        """
        audit = self._audit(audit_id)
        if audit is None:
            return None, f"审计单 {audit_id} 不存在"
        contract = self._contract(contract_id)
        if contract is None:
            return None, f"合同 {contract_id} 不存在"

        required_scope = required_scope or str(audit.get("抽查范围") or SCOPE_DETAIL)
        if required_scope not in VALID_SCOPES:
            return None, f"抽查范围「{required_scope}」不合法"

        active = self._active_authorizations(audit_id, contract_id)
        if not active:
            return None, "无有效取证授权，不能领取抽查；请先按案签发授权"

        duplicate = next((
            row for row in _db().rows(SAMPLE_TABLE)
            if int(row.get("审计单id", 0)) == int(audit_id)
            and int(row.get("合同id", 0)) == int(contract_id)
            and row.get("轮次") == round_no
            and row.get("status") in (SAMPLE_CLAIMED, SAMPLE_COUNTED)
        ), None)
        if duplicate is not None:
            return duplicate, f"该合同已在本轮领取抽查（{duplicate.get('抽查编号')}）"

        case_no = _case_no(contract)
        sample = {
            "id": _next_id(SAMPLE_TABLE),
            "status": SAMPLE_CLAIMED,
            "pending": True,
            "abnormal": False,
            "抽查编号": f"SAMP-{len(_db().rows(SAMPLE_TABLE)) + 1:04d}",
            "审计单id": audit_id,
            "关联审计": f"审计#{audit_id}-{audit.get('审计范围', '')}",
            "审计范围": audit.get("审计范围", ""),
            "合同id": contract_id,
            "关联合同": f"合同#{contract_id}-{case_no}",
            "案件编号": case_no,
            "稽核员": auditor or "稽核员",
            "领取日期": _today(),
            "轮次": round_no,
            "要求取证范围": required_scope,
            "是否计入本轮": False,
            "计入依据凭据": "",
            "备注说明": f"依取证授权{active[-1].get('授权编号')}领取",
        }
        _db().rows(SAMPLE_TABLE).append(sample)
        return sample, f"已领取抽查 {sample['抽查编号']}（案件 {case_no}）"

    def list_samples(
        self, *, audit_id: int | None = None, auditor: str | None = None,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        rows = list(_db().rows(SAMPLE_TABLE))
        if audit_id is not None:
            rows = [r for r in rows if int(r.get("审计单id", 0)) == int(audit_id)]
        if auditor:
            rows = [r for r in rows if r.get("稽核员") == auditor]
        if status:
            rows = [r for r in rows if r.get("status") == status]
        return rows

    # ------------------------------------------------------------------
    # 签出 / 签入 / 终止
    # ------------------------------------------------------------------
    def checkout(
        self,
        sample_id: int,
        *,
        scope: str = SCOPE_REDACTED,
        handler: str = "经办",
    ) -> tuple[dict[str, Any] | None, str]:
        """经办受理签出：按授权范围生成凭据并封存待签脱敏稿。"""
        sample = _db().find(SAMPLE_TABLE, sample_id)
        if sample is None:
            return None, f"抽查 {sample_id} 不存在"
        if sample.get("status") not in (SAMPLE_CLAIMED, SAMPLE_COUNTED):
            return None, f"抽查 {sample_id} 状态为{sample.get('status')}，不能签出"
        if scope not in VALID_SCOPES:
            return None, f"签出范围「{scope}」不合法"

        existing = [
            row for row in self._credentials_for_sample(sample_id)
            if row.get("status") == CRED_PENDING
        ]
        if existing:
            return None, f"该抽查已有待签凭据 {existing[0].get('凭据编号')}，请先签入或终止"

        audit_id = int(sample.get("审计单id", 0))
        contract_id = int(sample.get("合同id", 0))
        auth = self._active_authorization(audit_id, contract_id, scope)
        if auth is None:
            return None, f"无有效的{scope}取证授权，不能签出"
        contract = self._contract(contract_id)
        if contract is None:
            return None, f"合同 {contract_id} 已不存在"

        cred = {
            "id": _next_id(CRED_TABLE),
            "status": CRED_PENDING,
            "pending": True,
            "abnormal": False,
            "凭据编号": f"EVID-{len(_db().rows(CRED_TABLE)) + 1:04d}",
            "抽查id": sample_id,
            "关联抽查": sample.get("抽查编号", ""),
            "授权id": auth.get("id"),
            "关联授权": auth.get("授权编号", ""),
            "审计单id": audit_id,
            "关联审计": sample.get("关联审计", ""),
            "合同id": contract_id,
            "关联合同": sample.get("关联合同", ""),
            "案件编号": _case_no(contract),
            "授权范围": scope,
            "实际签出版本": auth.get("版本"),
            "轮次": sample.get("轮次", "本轮"),
            "签出人": handler or "经办",
            "签出时间": _now(),
            "封存时间": _now() if scope == SCOPE_REDACTED else "—",
            "签入人": "",
            "签入时间": "",
            "脱敏稿": self._redacted_draft(contract) if scope == SCOPE_REDACTED else None,
            "签认记录": None,
            "原签认记录": None,
            "备注说明": f"由{auth.get('授权编号')}签出，授权范围{scope}，版本v{auth.get('版本')}",
        }
        _db().rows(CRED_TABLE).append(cred)
        label = self._credential_label(cred)
        if scope == SCOPE_REDACTED:
            return cred, f"已受理签出并封存待签脱敏稿 {cred['凭据编号']}（{label}），等待签入"
        return cred, f"已签出凭据 {cred['凭据编号']}（{label}），等待签入"

    def terminate_pending(
        self, credential_id: int, *, actor: str = "负责人", reason: str = "",
    ) -> tuple[dict[str, Any] | None, str]:
        """冲突处置：按取证范围终止待签凭据，不改动授权本身。"""
        cred = _db().find(CRED_TABLE, credential_id)
        if cred is None:
            return None, f"取证凭据 {credential_id} 不存在"
        if cred.get("status") != CRED_PENDING:
            return None, f"凭据 {cred.get('凭据编号')} 状态为{cred.get('status')}，只有待签凭据可终止"
        cred["status"] = CRED_TERMINATED
        cred["pending"] = False
        cred["abnormal"] = True
        cred["终止人"] = actor or "负责人"
        cred["终止时间"] = _now()
        cred["终止原因"] = reason or "与取证授权撤回冲突，按取证范围终止待签凭据"
        return cred, f"已终止待签凭据 {cred.get('凭据编号')}，该凭据不能签入本轮"

    def _usable_authorization(self, cred: dict[str, Any]) -> dict[str, Any] | None:
        """签入可用依据：原授权仍有效，或同案同范围存在独立有效授权。"""
        original = _db().find(AUTH_TABLE, int(cred.get("授权id", 0)))
        if self._auth_active(original):
            return original
        return self._active_authorization(
            int(cred.get("审计单id", 0)),
            int(cred.get("合同id", 0)),
            str(cred.get("授权范围", "")),
        )

    def checkin(
        self, credential_id: int, *, signer: str = "稽核员", note: str = "",
    ) -> tuple[dict[str, Any] | None, str]:
        """稽核员签入凭据：固化签认记录并回写内审待办。"""
        cred = _db().find(CRED_TABLE, credential_id)
        if cred is None:
            return None, f"取证凭据 {credential_id} 不存在"
        if cred.get("status") != CRED_PENDING:
            return None, f"凭据 {cred.get('凭据编号')} 状态为{cred.get('status')}，不能签入"
        if not self._check_credential_complete(cred):
            return None, "凭据缺少授权范围或实际签出版本，不能作为本轮稽核依据"

        auth = self._usable_authorization(cred)
        if auth is None:
            return None, (
                f"凭据 {cred.get('凭据编号')} 的{cred.get('授权范围')}授权已失效，"
                "不能签入；需补领授权后重新签出"
            )

        sample = _db().find(SAMPLE_TABLE, int(cred.get("抽查id", 0)))
        if sample is None:
            return None, f"凭据关联的抽查 {cred.get('抽查id')} 不存在"
        if str(sample.get("案件编号")) != str(cred.get("案件编号")):
            return None, (
                f"抽查案件 {sample.get('案件编号')} 与凭据案件 {cred.get('案件编号')} 不一致，不能签入"
            )

        cred["status"] = CRED_SIGNED
        cred["pending"] = False
        cred["abnormal"] = False
        cred["签入人"] = signer or "稽核员"
        cred["签入时间"] = _now()
        cred["签入依据授权"] = auth.get("授权编号")
        if note:
            cred["备注说明"] = f"{cred.get('备注说明', '')}；{note}".strip("；")

        snapshot = {
            "凭据编号": cred.get("凭据编号"),
            "抽查编号": sample.get("抽查编号"),
            "关联授权": cred.get("关联授权"),
            "签入依据授权": auth.get("授权编号"),
            "授权范围": cred.get("授权范围"),
            "实际签出版本": cred.get("实际签出版本"),
            "案件编号": cred.get("案件编号"),
            "轮次": cred.get("轮次"),
            "签出人": cred.get("签出人"),
            "签出时间": cred.get("签出时间"),
            "封存时间": cred.get("封存时间"),
            "签入人": cred.get("签入人"),
            "签入时间": cred.get("签入时间"),
        }
        cred["签认记录"] = dict(snapshot)
        cred["原签认记录"] = dict(snapshot)

        # 仅当签入凭据范围与本轮要求的取证范围一致时，抽查才计入本轮。
        # 已计入的抽查不会因为后来签入其他范围的凭据而被撤销计入。
        counted = str(cred.get("授权范围")) == str(sample.get("要求取证范围"))
        if counted:
            sample["是否计入本轮"] = True
            sample["status"] = SAMPLE_COUNTED
            sample["pending"] = False
            sample["计入依据凭据"] = cred.get("凭据编号")
        elif not sample.get("是否计入本轮"):
            sample["是否计入本轮"] = False

        todo = self._write_back_todo(cred, sample)
        message = (
            f"凭据 {cred.get('凭据编号')} 已签入（{self._credential_label(cred)}），"
            f"取证结果已回写内审待办 {todo.get('待办编号')}"
        )
        if counted:
            message += f"；抽查 {sample.get('抽查编号')} 已计入本轮"
        else:
            message += (
                f"；抽查 {sample.get('抽查编号')} 需按{sample.get('要求取证范围')}"
                "补签凭据后才能计入本轮"
            )
        return cred, message

    def list_credentials(
        self, *, audit_id: int | None = None, contract_id: int | None = None,
        sample_id: int | None = None, status: str | None = None,
    ) -> list[dict[str, Any]]:
        rows = list(_db().rows(CRED_TABLE))
        if audit_id is not None:
            rows = [r for r in rows if int(r.get("审计单id", 0)) == int(audit_id)]
        if contract_id is not None:
            rows = [r for r in rows if int(r.get("合同id", 0)) == int(contract_id)]
        if sample_id is not None:
            rows = [r for r in rows if int(r.get("抽查id", 0)) == int(sample_id)]
        if status:
            rows = [r for r in rows if r.get("status") == status]
        return rows

    def list_round_credentials(
        self, audit_id: int, round_no: str | None = None,
    ) -> list[dict[str, Any]]:
        """列出本轮可用于稽核的凭据，并显式带出授权范围与实际签出版本。"""
        rows = [
            row for row in self.list_credentials(audit_id=audit_id)
            if row.get("status") in (CRED_PENDING, CRED_SIGNED)
            and (round_no is None or row.get("轮次") == round_no)
            and self._check_credential_complete(row)
        ]
        for row in rows:
            row["凭据标签"] = self._credential_label(row)
        return rows

    # ------------------------------------------------------------------
    # 合同正文访问守卫
    # ------------------------------------------------------------------
    def _log_access(
        self, audit_id: int, contract_id: int, requester: str, result: str,
        purpose: str, note: str,
    ) -> dict[str, Any]:
        entry = {
            "id": _next_id(LOG_TABLE),
            "status": "已放行" if result.startswith("放行") else "已拒绝",
            "pending": False,
            "abnormal": not result.startswith("放行"),
            "关联审计单id": audit_id,
            "合同id": contract_id,
            "请求类型": purpose,
            "请求人": requester,
            "请求时间": _now(),
            "结果": result,
            "备注说明": note,
        }
        _db().rows(LOG_TABLE).append(entry)
        return entry

    def open_contract_detail(
        self,
        contract_id: int,
        audit_id: int,
        *,
        requester: str = "稽核员",
        purpose: str = "读取合同正文",
    ) -> tuple[dict[str, Any] | None, str]:
        """读取合同正文：必须有有效的合同明细取证授权。

        越权提交只写访问日志，绝不改动授权、凭据或内审待办，保证合法留档完整。
        """
        contract = self._contract(contract_id)
        if contract is None:
            return None, f"合同 {contract_id} 不存在"

        auth = self._active_authorization(audit_id, contract_id, SCOPE_DETAIL)
        if auth is None:
            self._log_access(
                audit_id, contract_id, requester,
                "拒绝-无有效合同明细取证授权", purpose,
                "越权读取合同正文已拒绝；凭据留档未受影响",
            )
            return None, (
                f"越权提交已拒绝：审计单 {audit_id} 对合同 {contract_id} "
                "无有效合同明细取证授权，不能读取正文"
            )

        self._log_access(
            audit_id, contract_id, requester,
            f"放行-{auth.get('授权编号')}", purpose,
            f"依据{auth.get('授权编号')}（v{auth.get('版本')}）读取正文",
        )
        return dict(contract), (
            f"取证权限有效：{auth.get('授权编号')}（合同明细 v{auth.get('版本')}）"
        )

    # ------------------------------------------------------------------
    # 回写与核对
    # ------------------------------------------------------------------
    def _write_back_todo(
        self, cred: dict[str, Any], sample: dict[str, Any],
    ) -> dict[str, Any]:
        """合同签订产出的取证结果回写到内审待办。"""
        for row in _db().rows(TODO_TABLE):
            if int(row.get("关联凭据id", 0)) == int(cred.get("id", 0)):
                row["回写时间"] = _now()
                return row

        case_match = str(sample.get("案件编号")) == str(cred.get("案件编号"))
        todo = {
            "id": _next_id(TODO_TABLE),
            "status": TODO_PENDING,
            "pending": True,
            "abnormal": not case_match,
            "待办编号": f"TODO-{len(_db().rows(TODO_TABLE)) + 1:04d}",
            "关联审计单id": cred.get("审计单id"),
            "关联审计": cred.get("关联审计", ""),
            "关联抽查id": sample.get("id"),
            "抽查编号": sample.get("抽查编号"),
            "关联凭据id": cred.get("id"),
            "凭据编号": cred.get("凭据编号"),
            "抽查案件": sample.get("案件编号"),
            "凭据案件": cred.get("案件编号"),
            "案件一致": case_match,
            "授权范围": cred.get("授权范围"),
            "实际签出版本": cred.get("实际签出版本"),
            "轮次": cred.get("轮次"),
            "回写时间": _now(),
            "核对人": "",
            "核对时间": "",
            "核对结论": "",
            "备注说明": "合同签订取证结果回写，待稽核员核对抽查与凭据案件",
        }
        _db().rows(TODO_TABLE).append(todo)
        return todo

    def submit_evidence_result(
        self,
        contract_id: int,
        audit_id: int,
        credential_id: int,
    ) -> tuple[dict[str, Any] | None, str]:
        """合同签订侧显式回写入口：只接受已签入且案件/审计/合同一致的凭据。"""
        cred = _db().find(CRED_TABLE, credential_id)
        if cred is None:
            return None, f"取证凭据 {credential_id} 不存在"
        if int(cred.get("合同id", 0)) != int(contract_id) or int(cred.get("审计单id", 0)) != int(audit_id):
            return None, "凭据关联的合同或审计单与回写目标不一致"
        if cred.get("status") != CRED_SIGNED:
            return None, f"凭据 {cred.get('凭据编号')} 尚未签入，不能回写取证结果"
        sample = _db().find(SAMPLE_TABLE, int(cred.get("抽查id", 0)))
        if sample is None:
            return None, "凭据关联抽查不存在"
        todo = self._write_back_todo(cred, sample)
        return todo, f"取证结果已回写内审待办 {todo.get('待办编号')}"

    def list_todos(
        self, *, audit_id: int | None = None, status: str | None = None,
    ) -> list[dict[str, Any]]:
        rows = list(_db().rows(TODO_TABLE))
        if audit_id is not None:
            rows = [r for r in rows if int(r.get("关联审计单id", 0)) == int(audit_id)]
        if status:
            rows = [r for r in rows if r.get("status") == status]
        return rows

    def list_access_log(
        self, *, audit_id: int | None = None, contract_id: int | None = None,
    ) -> list[dict[str, Any]]:
        rows = list(_db().rows(LOG_TABLE))
        if audit_id is not None:
            rows = [r for r in rows if int(r.get("关联审计单id", 0)) == int(audit_id)]
        if contract_id is not None:
            rows = [r for r in rows if int(r.get("合同id", 0)) == int(contract_id)]
        return rows

    def verify_case_link(
        self, sample_id: int, credential_id: int,
    ) -> dict[str, Any]:
        """核对抽查与取证凭据各自关联的案件是否一致（不改动任何记录）。"""
        sample = _db().find(SAMPLE_TABLE, sample_id)
        cred = _db().find(CRED_TABLE, credential_id)
        if sample is None:
            return {"ok": False, "message": f"抽查 {sample_id} 不存在"}
        if cred is None:
            return {"ok": False, "message": f"取证凭据 {credential_id} 不存在"}
        sample_case = str(sample.get("案件编号"))
        cred_case = str(cred.get("案件编号"))
        same_contract = int(sample.get("合同id", 0)) == int(cred.get("合同id", 0))
        same_audit = int(sample.get("审计单id", 0)) == int(cred.get("审计单id", 0))
        match = sample_case == cred_case and same_contract and same_audit
        return {
            "ok": match,
            "match": match,
            "sample_id": sample_id,
            "credential_id": credential_id,
            "抽查案件": sample_case,
            "凭据案件": cred_case,
            "same_contract": same_contract,
            "same_audit": same_audit,
            "message": (
                f"案件一致：抽查与凭据均关联 {sample_case}"
                if match else f"案件不一致：抽查 {sample_case}，凭据 {cred_case}"
            ),
        }

    def verify_credential(self, credential_id: int) -> dict[str, Any]:
        """按原签认记录核对已签入凭据；后收回授权不影响历史记录。"""
        cred = _db().find(CRED_TABLE, credential_id)
        if cred is None:
            return {"ok": False, "message": f"取证凭据 {credential_id} 不存在"}
        original = cred.get("原签认记录")
        current = cred.get("签认记录")
        if not original or not current:
            return {
                "ok": False,
                "status": cred.get("status"),
                "message": "凭据未签入，没有可核对的原签认记录",
            }
        match = dict(original) == dict(current)
        complete = self._check_credential_complete(cred)
        ok = match and complete
        return {
            "ok": ok,
            "match": match,
            "complete": complete,
            "credential_id": credential_id,
            "凭据编号": cred.get("凭据编号"),
            "status": cred.get("status"),
            "授权范围": cred.get("授权范围"),
            "实际签出版本": cred.get("实际签出版本"),
            "签认记录": dict(current),
            "message": (
                "签认记录与原签认记录一致，授权范围与签出版本齐全"
                if ok else "签认记录与原始记录不一致或缺少授权范围/签出版本"
            ),
        }

    def verify_evidence_todo(
        self, todo_id: int, *, auditor: str = "稽核员", conclusion: str = "",
    ) -> tuple[dict[str, Any] | None, str]:
        """稽核员核对内审待办：抽查案件、凭据案件与凭据签认记录三者互证。"""
        todo = _db().find(TODO_TABLE, todo_id)
        if todo is None:
            return None, f"内审待办 {todo_id} 不存在"
        if todo.get("status") != TODO_PENDING:
            return None, f"内审待办 {todo.get('待办编号')} 状态为{todo.get('status')}，无需重复核对"

        sample = _db().find(SAMPLE_TABLE, int(todo.get("关联抽查id", 0)))
        cred = _db().find(CRED_TABLE, int(todo.get("关联凭据id", 0)))
        if sample is None or cred is None:
            todo["abnormal"] = True
            return None, "待办关联的抽查或凭据不存在，核对失败"

        link = self.verify_case_link(int(sample["id"]), int(cred["id"]))
        snapshot = self.verify_credential(int(cred["id"]))
        if not link.get("match"):
            todo["abnormal"] = True
            todo["核对结论"] = link.get("message", "案件不一致")
            return None, f"案件核对失败：{link.get('message')}"
        if not snapshot.get("ok"):
            todo["abnormal"] = True
            todo["核对结论"] = snapshot.get("message", "凭据签认记录异常")
            return None, f"凭据核对失败：{snapshot.get('message')}"

        todo["status"] = TODO_VERIFIED
        todo["pending"] = False
        todo["abnormal"] = False
        todo["案件一致"] = True
        todo["核对人"] = auditor or "稽核员"
        todo["核对时间"] = _now()
        todo["核对结论"] = conclusion or (
            f"抽查与凭据案件一致（{todo.get('凭据案件')}），"
            f"凭据 {todo.get('凭据编号')} 授权范围 {todo.get('授权范围')}、"
            f"实际签出版本 v{todo.get('实际签出版本')}"
        )
        return todo, f"内审待办 {todo.get('待办编号')} 已核对通过"

    # ------------------------------------------------------------------
    # 本轮可签性 / 可计入性
    # ------------------------------------------------------------------
    def sample_eligibility(
        self,
        sample_id: int,
        *,
        required_scope: str | None = None,
        round_no: str | None = None,
    ) -> dict[str, Any]:
        """回答：A 是否还能成为一条可签抽查、是否需要补领授权才能计入本轮。"""
        sample = _db().find(SAMPLE_TABLE, sample_id)
        if sample is None:
            return {"ok": False, "message": f"抽查 {sample_id} 不存在"}

        req_scope = required_scope or str(sample.get("要求取证范围") or SCOPE_DETAIL)
        round_key = round_no or str(sample.get("轮次") or "本轮")
        audit_id = int(sample.get("审计单id", 0))
        contract_id = int(sample.get("合同id", 0))

        active_any = self._active_authorizations(audit_id, contract_id)
        active_req = self._active_authorization(audit_id, contract_id, req_scope)
        signed = [
            cred for cred in self._credentials_for_sample(sample_id)
            if cred.get("status") == CRED_SIGNED
            and str(cred.get("轮次")) == round_key
            and str(cred.get("案件编号")) == str(sample.get("案件编号"))
            and self._check_credential_complete(cred)
        ]
        signed_req = [c for c in signed if c.get("授权范围") == req_scope]
        pending = [
            cred for cred in self._credentials_for_sample(sample_id)
            if cred.get("status") == CRED_PENDING
        ]

        counted = bool(active_req and signed_req)
        signable = active_req is not None
        signable_scopes = [a.get("授权范围") for a in active_any]

        missing: list[str] = []
        if active_req is None:
            missing.append(f"{req_scope}取证授权")
        if not signed_req:
            missing.append(f"{req_scope}取证凭据")

        if counted:
            next_step = "已满足本轮计入条件"
        elif active_req is None:
            next_step = f"需补领{req_scope}授权，再按该范围重新签出并签入"
        else:
            next_step = f"授权已就绪，需按{req_scope}重新签出并签入取证凭据"

        return {
            "ok": True,
            "sample_id": sample_id,
            "抽查编号": sample.get("抽查编号"),
            "案件编号": sample.get("案件编号"),
            "轮次": round_key,
            "要求取证范围": req_scope,
            "可签": signable,
            "可签出范围": signable_scopes,
            "可计入本轮": counted,
            "是否计入本轮": bool(sample.get("是否计入本轮")),
            "需补领授权": active_req is None,
            "需补签凭据": not signed_req,
            "缺失项": missing,
            "有效授权": [
                {
                    "授权编号": a.get("授权编号"),
                    "授权范围": a.get("授权范围"),
                    "版本": a.get("版本"),
                } for a in active_any
            ],
            "已签入凭据": [
                {
                    "凭据编号": c.get("凭据编号"),
                    "授权范围": c.get("授权范围"),
                    "实际签出版本": c.get("实际签出版本"),
                } for c in signed
            ],
            "待签凭据": [
                {
                    "凭据编号": c.get("凭据编号"),
                    "授权范围": c.get("授权范围"),
                    "实际签出版本": c.get("实际签出版本"),
                } for c in pending
            ],
            "下一步": next_step,
            "message": (
                f"抽查 {sample.get('抽查编号')} 可签：" if signable else
                f"抽查 {sample.get('抽查编号')} 无有效取证授权，不可签；"
            ) + next_step,
        }


audit_evidence_service = AuditEvidenceService()
