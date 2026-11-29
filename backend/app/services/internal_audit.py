"""__NAME__领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。"""
from __future__ import annotations

from app.services.base import BaseModuleService


class InternalAuditService(BaseModuleService):
    MODULE = "internal_audit"
    ENTITY = "审计单"
    OPERATION_TERM = "确认审计"
    LIST_FIELDS = ["审计范围", "抽查范围", "审计日期", "抽样笔数", "问题笔数", "审计结论", "审计人员", "整改期限", "备注说明"]
    REQUIRED_FIELDS = ["审计范围", "抽查范围", "审计日期", "抽样笔数"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已整改"]
    ACTION_RULES = {"确认审计": "已确认", "下发整改": "待确认", "验收整改": "已整改"}
    NEGATIVE_ACTIONS = []
