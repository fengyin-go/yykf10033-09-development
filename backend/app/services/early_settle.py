"""提前还款领域服务。

状态流：草稿 → 待审批 → 已结清；客户可在结清款银行在途时发起撤销，
撤销办理（revoke_early_settle）负责恢复普通期次、挂起在途结清款并落还款待办。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService


class EarlySettleService(BaseModuleService):
    MODULE = "early_settle"
    ENTITY = "提前还款单"
    OPERATION_TERM = "审批结清"
    LIST_FIELDS = [
        "关联合同", "剩余本金", "申请日期", "违约金", "实还日期", "处理状态", "经办人员",
        "覆盖期次", "在途结清款", "实收结清款", "实退余款", "结清款状态", "银行回单",
        "待确认回单号", "退款凭据", "撤销日期", "撤销经办", "撤销原因", "备注说明",
    ]
    REQUIRED_FIELDS = ["关联合同", "剩余本金", "申请日期"]
    STATUS_ORDER = ["草稿", "待审批", "已结清", "已撤销", "已驳回"]
    ACTION_RULES = {
        "审批结清": "已结清",
        "退回协商": "草稿",
        "执行结清": "已驳回",
        "撤销办理": "已撤销",
    }
    NEGATIVE_ACTIONS = ["执行结清"]

    # 终态列表：到达这些状态后不再挂待办。
    TERMINAL_STATUSES = ("已结清", "已撤销", "已驳回")

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        if action == "撤销办理":
            from app.services.settle_flow import revoke_early_settle
            return revoke_early_settle(entry_id, operator="经办柜员", reason="客户申请撤销提前结清")

        entry = self.get_entry(entry_id)
        if entry is None:
            return None, f"提前还款单 {entry_id} 不存在或已归档"
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
        entry["status"] = target
        entry["pending"] = target not in self.TERMINAL_STATUSES
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS
        if target == "已结清":
            entry["处理状态"] = "已正常结清"
        return entry, f"{self.ENTITY}已{action}"
