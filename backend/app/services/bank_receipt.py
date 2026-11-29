"""银行回单领域服务：回单必须关联提前结清单或普通期次，回单号全系统唯一。"""
from __future__ import annotations

from app.services.base import BaseModuleService


class BankReceiptService(BaseModuleService):
    MODULE = "bank_receipt"
    ENTITY = "银行回单"
    OPERATION_TERM = "核对回单"
    LIST_FIELDS = [
        "回单编号", "关联合同", "回单类型", "回单金额", "关联类型", "关联凭据",
        "经办人员", "登记日期", "回单状态", "备注说明",
    ]
    REQUIRED_FIELDS = ["回单编号", "关联合同", "回单金额", "关联类型", "关联凭据"]
    STATUS_ORDER = ["已登记", "已核对", "已作废"]
    ACTION_RULES = {"核对回单": "已核对", "作废回单": "已作废"}
    NEGATIVE_ACTIONS = ["作废回单"]

    def create_entry(self, values):
        # 回单号唯一性在登记入口强校验，重复提交同一回单只记一次。
        import app.store as _store_mod
        receipt_no = str(values.get("回单编号") or "").strip()
        if receipt_no:
            for row in _store_mod.store.rows(self.MODULE):
                if str(row.get("回单编号")) == receipt_no:
                    return None, [f"回单{receipt_no}已登记，同一回单只记一次"]
        link_type = str(values.get("关联类型") or "").strip()
        if link_type and link_type not in ("提前结清单", "普通期次"):
            return None, ["关联类型只能是「提前结清单」或「普通期次」"]
        return super().create_entry(values)
