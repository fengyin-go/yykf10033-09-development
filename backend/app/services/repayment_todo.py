"""还款待办领域服务：承接撤销办理结果、在途结清款确认与余款退还。"""
from __future__ import annotations

from app.services.base import BaseModuleService


class RepaymentTodoService(BaseModuleService):
    MODULE = "repayment_todo"
    ENTITY = "还款待办"
    OPERATION_TERM = "办结待办"
    LIST_FIELDS = [
        "关联合同", "待办类型", "来源单据", "待办金额", "可办理日期", "经办人员",
        "待办状态", "备注说明",
    ]
    REQUIRED_FIELDS = ["关联合同", "待办类型", "来源单据", "待办金额"]
    STATUS_ORDER = ["待处理", "已完成"]
    ACTION_RULES = {"办结待办": "已完成"}
    NEGATIVE_ACTIONS = []
