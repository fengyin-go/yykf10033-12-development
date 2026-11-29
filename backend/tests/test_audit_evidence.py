"""内审取证授权流程测试：按案授权、领取抽查、签出封存、冲突撤回与回写核对。

覆盖题目场景：
1. 稽核员先按有效授权领取两份合同抽查（A、B）。
2. A 已受理签出并封存待签脱敏稿，主管撤回 A 的合同明细访问。
3. 撤回与待签凭据冲突的处置：按取证范围终止，或依赖同案独立的本轮脱敏取证授权。
4. 无有效合同明细授权时不能打开正文；越权提交被拒且不影响凭据留档。
5. 已签入的脱敏凭据按原签认记录核对，不因后续撤回而变。
6. 凭据标出授权范围与实际签出版本；合同签订结果回写内审待办并核对案件。
7. A 是否仍可签、是否需要补领授权才能计入本轮；B 不受影响。
"""
from __future__ import annotations

import importlib
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import app.seed as seed_mod
import app.store as store_mod


def _reload_store():
    importlib.reload(seed_mod)
    importlib.reload(store_mod)
    # 服务模块持有动态 _db()，无需重载；审计服务也通过 _db() 取最新 store。
    from app.store import store
    return store


def _fresh_service():
    from app.services.audit_evidence import AuditEvidenceService
    return AuditEvidenceService()


AUDIT_ID = 3          # 逾期催收流程专项（待确认）
CONTRACT_A = 4        # 合同#4 张三
CONTRACT_B = 5        # 合同#5 吴九


def test_full_evidence_authorization_scenario():
    store = _reload_store()
    svc = _fresh_service()

    # ---------- 1. 按案签发两项授权（A 两条范围、B 合同明细） ----------
    auth_a_detail, msg = svc.issue_authorization(AUDIT_ID, CONTRACT_A, "合同明细")
    assert auth_a_detail is not None, msg
    auth_a_redacted, msg = svc.issue_authorization(AUDIT_ID, CONTRACT_A, "脱敏取证")
    assert auth_a_redacted is not None, msg
    auth_b_detail, msg = svc.issue_authorization(AUDIT_ID, CONTRACT_B, "合同明细")
    assert auth_b_detail is not None, msg
    assert auth_a_detail["授权范围"] == "合同明细"
    assert auth_a_detail["案件编号"] == "CONT-0004"
    assert auth_b_detail["案件编号"] == "CONT-0005"

    # ---------- 2. 先领两单 ----------
    sample_a, msg = svc.claim_sample(AUDIT_ID, CONTRACT_A, required_scope="合同明细")
    assert sample_a is not None, msg
    sample_b, msg = svc.claim_sample(AUDIT_ID, CONTRACT_B, required_scope="合同明细")
    assert sample_b is not None, msg
    assert sample_a["案件编号"] == "CONT-0004"
    assert sample_b["案件编号"] == "CONT-0005"
    assert sample_a["是否计入本轮"] is False

    # ---------- 3. 经办受理 A 的签出，封存待签脱敏稿 ----------
    cred_a, msg = svc.checkout(sample_a["id"], scope="脱敏取证")
    assert cred_a is not None, msg
    assert cred_a["status"] == "待签"
    assert cred_a["授权范围"] == "脱敏取证"
    assert cred_a["实际签出版本"] == 1
    assert cred_a["脱敏稿"] is not None
    assert cred_a["脱敏稿"]["借款金额"] == "***"
    assert cred_a["封存时间"] != "—"

    # 待签凭据标出授权范围与实际签出版本
    round_creds = svc.list_round_credentials(AUDIT_ID)
    assert any(c["凭据编号"] == cred_a["凭据编号"] for c in round_creds)
    assert all(c["授权范围"] and c["实际签出版本"] for c in round_creds)

    # B 也能正常签出（保持继续办理）
    cred_b, msg = svc.checkout(sample_b["id"], scope="合同明细")
    assert cred_b is not None, msg
    assert cred_b["status"] == "待签"

    # ---------- 4. 主管撤回 A 的合同明细访问 ----------
    revoked, msg = svc.revoke_authorization(
        auth_a_detail["id"], actor="审批主管", reason="撤回 A 的合同明细访问")
    assert revoked is not None, msg
    assert revoked["authorization"]["status"] == "已撤销"

    # 冲突报告：A 的待签凭据（脱敏取证）有同案独立授权可继续签入
    conflicts = revoked["conflicts"]
    assert len(conflicts) == 1
    conflict = conflicts[0]
    assert conflict["授权范围"] == "脱敏取证"
    assert conflict["can_terminate"] is True
    assert conflict["independent_authorization"] == auth_a_redacted["授权编号"]
    assert conflict["可继续签入"] is True
    assert revoked["independent_scope_preserved"] is True

    # ---------- 5. 无有效合同明细授权时不能打开 A 正文 ----------
    detail, msg = svc.open_contract_detail(CONTRACT_A, AUDIT_ID)
    assert detail is None
    assert "越权" in msg or "拒绝" in msg
    # 越权提交不产生凭据/授权改动
    assert store.find("contract", CONTRACT_A) is not None
    assert svc.list_credentials(contract_id=CONTRACT_A)[0]["status"] == "待签"

    # 撤回 A 不影响有独立授权的 B：B 正文仍可读取
    b_detail, msg = svc.open_contract_detail(CONTRACT_B, AUDIT_ID)
    assert b_detail is not None, msg
    permission_b = svc.verify_evidence_permission(CONTRACT_B, AUDIT_ID, "合同明细")
    assert permission_b["allowed"] is True
    assert permission_b["version"] == 1

    # A 的合同明细权限核验为不通过
    permission_a = svc.verify_evidence_permission(CONTRACT_A, AUDIT_ID, "合同明细")
    assert permission_a["allowed"] is False

    # ---------- 6. 试签 A 的脱敏证据：依赖同案独立脱敏取证授权成功 ----------
    signed_a, msg = svc.checkin(cred_a["id"], signer="稽核员")
    assert signed_a is not None, msg
    assert signed_a["status"] == "已签入"
    assert signed_a["签入依据授权"] == auth_a_redacted["授权编号"]
    assert signed_a["签认记录"]["授权范围"] == "脱敏取证"
    assert signed_a["签认记录"]["实际签出版本"] == 1
    assert signed_a["签认记录"]["案件编号"] == "CONT-0004"

    # ---------- 7. 已签入的脱敏凭据按原签认记录核对，不因后来收回授权而变 ----------
    verify_ok = svc.verify_credential(cred_a["id"])
    assert verify_ok["ok"] is True
    assert verify_ok["match"] is True
    assert verify_ok["授权范围"] == "脱敏取证"
    assert verify_ok["实际签出版本"] == 1
    snapshot_before = dict(verify_ok["签认记录"])

    # 再撤回脱敏取证授权，历史签认记录不变
    svc.revoke_authorization(auth_a_redacted["id"], actor="审批主管")
    verify_after = svc.verify_credential(cred_a["id"])
    assert verify_after["ok"] is True
    assert verify_after["签认记录"] == snapshot_before

    # ---------- 8. A 是否还能成为一条可签抽查 / 是否需要补领授权计入本轮 ----------
    eligibility = svc.sample_eligibility(sample_a["id"])
    assert eligibility["ok"] is True
    assert eligibility["案件编号"] == "CONT-0004"
    # 脱敏取证授权也已撤回，因此 A 当前没有有效授权 => 不可签、需补领
    assert eligibility["可签"] is False
    assert eligibility["需补领授权"] is True
    assert "合同明细取证授权" in " ".join(eligibility["缺失项"])
    # 已签入的脱敏凭据仍然在档
    assert eligibility["已签入凭据"][0]["授权范围"] == "脱敏取证"

    # 补领合同明细授权后，A 恢复可签，但仍需补签合同明细凭据才能计入本轮
    reissued, msg = svc.issue_authorization(AUDIT_ID, CONTRACT_A, "合同明细")
    assert reissued is not None, msg
    assert reissued["版本"] == 2
    eligibility2 = svc.sample_eligibility(sample_a["id"])
    assert eligibility2["可签"] is True
    assert eligibility2["可计入本轮"] is False
    assert eligibility2["需补签凭据"] is True

    # ---------- 9. B 继续办理并计入本轮 ----------
    signed_b, msg = svc.checkin(cred_b["id"], signer="稽核员")
    assert signed_b is not None, msg
    assert signed_b["status"] == "已签入"
    assert sample_b["是否计入本轮"] is True
    assert sample_b["计入依据凭据"] == cred_b["凭据编号"]
    assert sample_b["案件编号"] == "CONT-0005"

    # ---------- 10. 合同签订取证结果回写内审待办，核对案件 ----------
    todos = svc.list_todos(audit_id=AUDIT_ID)
    todo_b = next(t for t in todos if t["凭据编号"] == cred_b["凭据编号"])
    assert todo_b["抽查案件"] == todo_b["凭据案件"] == "CONT-0005"
    assert todo_b["案件一致"] is True
    assert todo_b["授权范围"] == "合同明细"
    assert todo_b["实际签出版本"] == 1

    link = svc.verify_case_link(sample_b["id"], cred_b["id"])
    assert link["match"] is True

    verified_todo, msg = svc.verify_evidence_todo(todo_b["id"], auditor="稽核员")
    assert verified_todo is not None, msg
    assert verified_todo["status"] == "已核对"
    assert verified_todo["案件一致"] is True
    assert "v1" in verified_todo["核对结论"]

    # A 的待办也存在且案件一致，但因凭据未计入本轮仍只是待核对状态
    todo_a = next(t for t in todos if t["凭据编号"] == cred_a["凭据编号"])
    assert todo_a["抽查案件"] == todo_a["凭据案件"] == "CONT-0004"
    assert todo_a["status"] == "待核对"


def test_claim_requires_active_authorization():
    _reload_store()
    svc = _fresh_service()
    sample, msg = svc.claim_sample(AUDIT_ID, CONTRACT_A, required_scope="合同明细")
    assert sample is None
    assert "无有效取证授权" in msg


def test_pending_conflict_can_be_terminated_by_scope():
    _reload_store()
    svc = _fresh_service()
    auth_detail, _ = svc.issue_authorization(AUDIT_ID, CONTRACT_A, "合同明细")
    auth_redacted, _ = svc.issue_authorization(AUDIT_ID, CONTRACT_A, "脱敏取证")
    sample, _ = svc.claim_sample(AUDIT_ID, CONTRACT_A, required_scope="合同明细")
    cred, _ = svc.checkout(sample["id"], scope="脱敏取证")
    assert cred["status"] == "待签"

    revoked, msg = svc.revoke_authorization(auth_redacted["id"], actor="审批主管")
    assert revoked is not None, msg
    conflict = revoked["conflicts"][0]
    assert conflict["可继续签入"] is False  # 同范围没有独立授权了

    terminated, msg = svc.terminate_pending(cred["id"], actor="负责人")
    assert terminated is not None, msg
    assert terminated["status"] == "已终止"
    # 终止后不能再签入
    signed, msg = svc.checkin(cred["id"])
    assert signed is None
    assert "已终止" in msg


def test_detail_denial_does_not_touch_credential_archive():
    _reload_store()
    svc = _fresh_service()
    auth_detail, _ = svc.issue_authorization(AUDIT_ID, CONTRACT_A, "合同明细")
    auth_redacted, _ = svc.issue_authorization(AUDIT_ID, CONTRACT_A, "脱敏取证")
    sample, _ = svc.claim_sample(AUDIT_ID, CONTRACT_A, required_scope="合同明细")
    cred, _ = svc.checkout(sample["id"], scope="脱敏取证")
    svc.checkin(cred["id"])
    before = dict(store_rows("audit_credential")[0])

    svc.revoke_authorization(auth_detail["id"], actor="审批主管")
    detail, msg = svc.open_contract_detail(CONTRACT_A, AUDIT_ID)
    assert detail is None
    after = store_rows("audit_credential")[0]
    assert after == before
    verify = svc.verify_credential(cred["id"])
    assert verify["ok"] is True


def store_rows(table: str):
    from app.store import store
    return store.rows(table)


def test_round_credentials_must_carry_scope_and_version():
    _reload_store()
    svc = _fresh_service()
    svc.issue_authorization(AUDIT_ID, CONTRACT_A, "脱敏取证")
    sample, _ = svc.claim_sample(AUDIT_ID, CONTRACT_A, required_scope="合同明细")
    cred, _ = svc.checkout(sample["id"], scope="脱敏取证")
    rows = svc.list_round_credentials(AUDIT_ID)
    assert rows
    for row in rows:
        assert row["授权范围"] == "脱敏取证"
        assert row["实际签出版本"] == 1
        assert row["凭据标签"] == "脱敏取证/v1"


if __name__ == "__main__":
    import traceback

    failures = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"PASS {name}")
            except Exception:
                failures += 1
                print(f"FAIL {name}")
                traceback.print_exc()
    sys.exit(1 if failures else 0)


def test_authorization_version_increments_and_expiry_blocks_use():
    _reload_store()
    svc = _fresh_service()
    first, _ = svc.issue_authorization(AUDIT_ID, CONTRACT_A, "合同明细")
    second, _ = svc.issue_authorization(AUDIT_ID, CONTRACT_A, "合同明细")
    assert first["版本"] == 1
    assert second["版本"] == 2

    expired, msg = svc.issue_authorization(
        AUDIT_ID, CONTRACT_B, "合同明细", valid_until="2000-01-01")
    assert expired is not None, msg
    assert svc.verify_evidence_permission(CONTRACT_B, AUDIT_ID, "合同明细")["allowed"] is False
    sample, msg = svc.claim_sample(AUDIT_ID, CONTRACT_B, required_scope="合同明细")
    assert sample is None
    assert "无有效取证授权" in msg


def test_case_mismatch_blocks_checkin_and_todo_verify():
    _reload_store()
    svc = _fresh_service()
    svc.issue_authorization(AUDIT_ID, CONTRACT_A, "合同明细")
    sample, _ = svc.claim_sample(AUDIT_ID, CONTRACT_A, required_scope="合同明细")
    cred, _ = svc.checkout(sample["id"], scope="合同明细")
    # 篡改凭据案件，模拟案件错配
    cred["案件编号"] = "CONT-9999"
    signed, msg = svc.checkin(cred["id"])
    assert signed is None
    assert "不一致" in msg

    link = svc.verify_case_link(sample["id"], cred["id"])
    assert link["match"] is False
    assert link["抽查案件"] == "CONT-0004"
    assert link["凭据案件"] == "CONT-9999"


def test_case_link_rejects_cross_contract_credential():
    _reload_store()
    svc = _fresh_service()
    svc.issue_authorization(AUDIT_ID, CONTRACT_A, "合同明细")
    svc.issue_authorization(AUDIT_ID, CONTRACT_B, "合同明细")
    sample_a, _ = svc.claim_sample(AUDIT_ID, CONTRACT_A, required_scope="合同明细")
    sample_b, _ = svc.claim_sample(AUDIT_ID, CONTRACT_B, required_scope="合同明细")
    cred_b, _ = svc.checkout(sample_b["id"], scope="合同明细")
    link = svc.verify_case_link(sample_a["id"], cred_b["id"])
    assert link["match"] is False
    assert link["same_contract"] is False


def test_access_log_records_denial_without_mutating_archive():
    _reload_store()
    svc = _fresh_service()
    auth_redacted, _ = svc.issue_authorization(AUDIT_ID, CONTRACT_A, "脱敏取证")
    sample, _ = svc.claim_sample(AUDIT_ID, CONTRACT_A, required_scope="合同明细")
    cred, _ = svc.checkout(sample["id"], scope="脱敏取证")
    svc.checkin(cred["id"])
    before_creds = [dict(r) for r in store_rows("audit_credential")]
    before_auths = [dict(r) for r in store_rows("audit_authorization")]

    denied, msg = svc.open_contract_detail(CONTRACT_A, AUDIT_ID, requester="越权用户")
    assert denied is None
    assert "越权" in msg

    log = svc.list_access_log(audit_id=AUDIT_ID, contract_id=CONTRACT_A)
    assert log and log[-1]["结果"].startswith("拒绝")
    assert log[-1]["请求人"] == "越权用户"
    assert [dict(r) for r in store_rows("audit_credential")] == before_creds
    assert [dict(r) for r in store_rows("audit_authorization")] == before_auths

    allowed, msg = svc.open_contract_detail(CONTRACT_A, AUDIT_ID)
    assert allowed is None  # 脱敏授权不能读正文


def test_terminated_credential_cannot_be_counted():
    _reload_store()
    svc = _fresh_service()
    svc.issue_authorization(AUDIT_ID, CONTRACT_A, "合同明细")
    sample, _ = svc.claim_sample(AUDIT_ID, CONTRACT_A, required_scope="合同明细")
    cred, _ = svc.checkout(sample["id"], scope="合同明细")
    svc.terminate_pending(cred["id"])
    elig = svc.sample_eligibility(sample["id"])
    assert elig["可计入本轮"] is False
    assert elig["是否计入本轮"] is False
    signed, msg = svc.checkin(cred["id"])
    assert signed is None


def test_authorization_is_scoped_to_its_audit():
    _reload_store()
    svc = _fresh_service()
    other_audit = 1
    svc.issue_authorization(AUDIT_ID, CONTRACT_A, "合同明细")
    # 同一合同在另一审计单下没有授权，仍然不能读取正文
    denied, msg = svc.open_contract_detail(CONTRACT_A, other_audit)
    assert denied is None
    assert "越权" in msg
    permitted = svc.verify_evidence_permission(CONTRACT_A, other_audit, "合同明细")
    assert permitted["allowed"] is False
    # 原审计单下仍然有效
    granted = svc.verify_evidence_permission(CONTRACT_A, AUDIT_ID, "合同明细")
    assert granted["allowed"] is True


def test_claim_uses_audit_registered_sample_scope_by_default():
    _reload_store()
    svc = _fresh_service()
    # 审计单 3 登记的抽查范围是“脱敏取证”
    audit = svc._audit(AUDIT_ID)
    assert audit["抽查范围"] == "脱敏取证"

    svc.issue_authorization(AUDIT_ID, CONTRACT_A, "脱敏取证")
    sample, msg = svc.claim_sample(AUDIT_ID, CONTRACT_A)  # 不显式传 required_scope
    assert sample is not None, msg
    assert sample["要求取证范围"] == "脱敏取证"

    cred, msg = svc.checkout(sample["id"], scope="脱敏取证")
    assert cred is not None, msg
    svc.checkin(cred["id"])
    # 凭据范围与审计单登记范围一致，可直接计入本轮
    assert sample["是否计入本轮"] is True
    elig = svc.sample_eligibility(sample["id"])
    assert elig["可计入本轮"] is True


def test_new_audit_record_requires_sample_scope():
    _reload_store()
    from app.services import service_for
    svc = service_for("internal_audit")
    entry, missing = svc.create_entry({
        "审计范围": "2026年Q4测试审计",
        "审计日期": "2026-11-29",
        "抽样笔数": "10",
    })
    assert entry is None
    assert "抽查范围" in missing

    entry, missing = svc.create_entry({
        "审计范围": "2026年Q4测试审计",
        "抽查范围": "合同明细",
        "审计日期": "2026-11-29",
        "抽样笔数": "10",
    })
    assert entry is not None
    assert missing == []
    assert entry["抽查范围"] == "合同明细"
