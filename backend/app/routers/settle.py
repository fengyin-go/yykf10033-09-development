"""提前结清撤销办理专用路由。

通用资源路由（resource.py）仍负责列表/登记/动作；本路由只承载撤销场景下
需要跨 early_settle、repayment、bank_receipt、repayment_todo 四个模块的编排动作。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.services import settle_flow

router = APIRouter(prefix="/api/settle", tags=["提前结清撤销办理"])


class SettleSubmitPayload(BaseModel):
    settle_amount: float
    operator: str = "客户经理A"
    receipt_no: str | None = None
    remark: str = ""


class RevokePayload(BaseModel):
    operator: str = "经办柜员"
    reason: str = "客户申请撤销提前结清"


class InstallmentReceiptPayload(BaseModel):
    receipt_no: str
    operator: str = "经办柜员"
    paid_date: str | None = None


class LateSettlementPayload(BaseModel):
    receipt_no: str
    operator: str = "经办柜员"
    arrival_amount: float | None = None
    refund_receipt_no: str | None = None


class DemoPayload(BaseModel):
    operator: str = "客户经理A"


def _result(ok: bool, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": ok, "message": message, **extra}


@router.post("/demo-contract")
def build_demo_contract(payload: DemoPayload) -> dict[str, Any]:
    """构造四期各500元、前两期已实还的试办合同（可重复调用）。"""
    data = settle_flow.ensure_demo_contract(operator=payload.operator)
    return _result(True, f"试办合同{settle_flow.DEMO_CONTRACT}已就绪", **data)


@router.post("/contracts/{contract_no}/submit")
def submit_settlement(contract_no: str, payload: SettleSubmitPayload) -> dict[str, Any]:
    """提交提前结清：覆盖期次锁定为处理中，可选登记在途银行回单。"""
    entry, message = settle_flow.submit_early_settle(
        contract_no=contract_no,
        settle_amount=payload.settle_amount,
        operator=payload.operator,
        receipt_no=payload.receipt_no,
        remark=payload.remark,
    )
    return _result(entry is not None, message, entry=entry)


@router.post("/early-settles/{settle_id}/revoke")
def revoke_settlement(settle_id: int, payload: RevokePayload) -> dict[str, Any]:
    """撤销提前结清：恢复普通期次，在途结清款转待银行确认并落还款待办。"""
    entry, message = settle_flow.revoke_early_settle(
        settle_id, operator=payload.operator, reason=payload.reason,
    )
    return _result(entry is not None, message, entry=entry)


@router.post("/installments/{repayment_id}/receive")
def receive_installment(repayment_id: int, payload: InstallmentReceiptPayload) -> dict[str, Any]:
    """收取普通期款并关联银行回单；处理中/已实还/重复回单都会被拦截。"""
    entry, message = settle_flow.receive_installment(
        repayment_id,
        receipt_no=payload.receipt_no,
        operator=payload.operator,
        paid_date=payload.paid_date,
    )
    return _result(entry is not None, message, entry=entry)


@router.post("/early-settles/{settle_id}/late-receipt")
def receive_late_settlement(settle_id: int, payload: LateSettlementPayload) -> dict[str, Any]:
    """银行收到撤销后迟到的结清款：冲抵到期本金，余款原路退回。"""
    entry, message = settle_flow.receive_late_settlement(
        settle_id,
        receipt_no=payload.receipt_no,
        operator=payload.operator,
        arrival_amount=payload.arrival_amount,
        refund_receipt_no=payload.refund_receipt_no,
    )
    return _result(entry is not None, message, entry=entry)


@router.get("/contracts/{contract_no}/reconciliation")
def reconciliation(contract_no: str) -> dict[str, Any]:
    """逐笔对账：本金、实收、在途款、退款、回单与待办，含重复实收校验。"""
    return settle_flow.contract_reconciliation(contract_no)


@router.get("/installments/{repayment_id}/collectability")
def collectability(repayment_id: int) -> dict[str, Any]:
    """经办核对：本期能否缴、尾款/余款怎么查、下一张可办理期款时间。"""
    return settle_flow.collectability_guide(repayment_id)
