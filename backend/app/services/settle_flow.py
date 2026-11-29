"""提前结清撤销与还款待办领域流程。

本模块承载提前还款（early_settle）与还款记录（repayment）之间的资金冲突规则：

1. 提前结清提交后，覆盖范围内的普通期次进入「处理中（结清锁定）」，
   期款暂不可收，但已经实还入账的期次与原收款凭据保持不变。
2. 撤销提前结清时，结清款可能还在银行在途：撤销先恢复普通期次办理，
   在途结清款只挂还款待办跟踪（银行实际回单到达前不登记回单、不确认实收），
   不能对同一笔本金重复确认实收。
3. 银行允许正常期款先收；迟到的结清款到达后，未用于归还本金的部分
   原路退回，退还凭据与提前结清单关联。
4. 撤销办理结果落到还款待办（repayment_todo），银行回单（bank_receipt）
   必须关联提前结清单或普通期次，同一回单重复提交只记一次。
5. 经办办理前可核对：本期是否可收、已实收本金、实退余款、下一次可收款时间。
"""
from __future__ import annotations

from typing import Any

import app.store as _store_mod
from app.services.data_flow import _next_id, _today

# 演示合同编号与业务日期（第三期当日到期）。
DEMO_CONTRACT = "CONT-CXL-01"
BUSINESS_DATE = "2026-11-29"

# 提前结清各状态下期次的处理标记。
SETTLE_ACTIVE_STATUSES = ("待审批", "已结清")
SETTLE_REVOKED_STATUS = "已撤销"

# 期次状态。
INSTALLMENT_PAID = "已实还"
INSTALLMENT_LOCKED = "处理中（结清锁定）"
INSTALLMENT_COLLECTABLE = "待还款"


def _store():
    return _store_mod.store


def _rows(module: str) -> list[dict[str, Any]]:
    return _store().rows(module)


def _to_float(value: Any) -> float:
    try:
        return round(float(value), 2)
    except (TypeError, ValueError):
        return 0.0


def _active_settle(contract_no: str) -> dict[str, Any] | None:
    """返回合同当前仍生效（未撤销/未驳回）的提前结清单。"""
    for row in _rows("early_settle"):
        if row.get("关联合同") == contract_no and row.get("status") in SETTLE_ACTIVE_STATUSES:
            return row
    return None


def _installments(contract_no: str) -> list[dict[str, Any]]:
    rows = [
        row for row in _rows("repayment")
        if row.get("关联合同") == contract_no and row.get("期次类型", "普通期次") == "普通期次"
    ]
    return sorted(rows, key=lambda row: int(row.get("期次序号", 0)))


# ---------------------------------------------------------------------------
# 回单登记：同一回单号全系统唯一，重复提交只记一次
# ---------------------------------------------------------------------------
def register_bank_receipt(
    *,
    receipt_no: str,
    contract_no: str,
    amount: float,
    direction: str,
    link_type: str,
    link_ref: str,
    operator: str,
    remark: str = "",
) -> tuple[dict[str, Any], bool]:
    """登记银行回单。返回 (回单记录, 是否新建)；回单号重复时返回原记录。

    link_type 只能是「提前结清单」或「普通期次」，保证回单可追溯到业务凭据。
    """
    receipt_no = str(receipt_no).strip()
    if link_type not in ("提前结清单", "普通期次"):
        raise ValueError("银行回单必须关联提前结清单或普通期次")
    existing = next(
        (row for row in _rows("bank_receipt") if str(row.get("回单编号")) == receipt_no),
        None,
    )
    if existing is not None:
        return existing, False
    entry = {
        "id": _next_id("bank_receipt"),
        "status": "已登记",
        "pending": False,
        "abnormal": False,
        "回单编号": receipt_no,
        "关联合同": contract_no,
        "回单类型": direction,  # 客户来款 / 原路退款
        "回单金额": _to_float(amount),
        "关联类型": link_type,
        "关联凭据": link_ref,
        "经办人员": operator,
        "登记日期": _today(),
        "回单状态": "已登记",
        "备注说明": remark,
    }
    _rows("bank_receipt").append(entry)
    return entry, True


def _add_todo(
    *,
    contract_no: str,
    todo_type: str,
    source_ref: str,
    amount: float,
    operator: str,
    detail: str,
    due_date: str = "—",
) -> dict[str, Any]:
    """新增一条还款待办；同来源同类型待办不重复生成。"""
    for row in _rows("repayment_todo"):
        if row.get("来源单据") == source_ref and row.get("待办类型") == todo_type:
            return row
    entry = {
        "id": _next_id("repayment_todo"),
        "status": "待处理",
        "pending": True,
        "abnormal": False,
        "关联合同": contract_no,
        "待办类型": todo_type,
        "来源单据": source_ref,
        "待办金额": _to_float(amount),
        "可办理日期": due_date,
        "经办人员": operator,
        "待办状态": "待处理",
        "备注说明": detail,
    }
    _rows("repayment_todo").append(entry)
    return entry


def _close_todos(source_ref: str, todo_type: str | None = None) -> int:
    closed = 0
    for row in _rows("repayment_todo"):
        if row.get("来源单据") == source_ref and row.get("待办状态") == "待处理":
            if todo_type is not None and row.get("待办类型") != todo_type:
                continue
            row["待办状态"] = "已完成"
            row["status"] = "已完成"
            row["pending"] = False
            row["abnormal"] = False
            closed += 1
    return closed


# ---------------------------------------------------------------------------
# 演示数据：四期贷款，每期本金 500 元，前两期已实还
# ---------------------------------------------------------------------------
def ensure_demo_contract(operator: str = "客户经理A") -> dict[str, Any]:
    """构造四期 500 元/期的试办合同；已存在则直接返回，保证可重复调用。"""
    existing = [row for row in _rows("repayment") if row.get("关联合同") == DEMO_CONTRACT]
    if existing:
        return {"contract": DEMO_CONTRACT, "created": False, "installments": _installments(DEMO_CONTRACT)}

    contract_rows = _rows("contract")
    if not any(row.get("合同编号") == DEMO_CONTRACT for row in contract_rows):
        contract_rows.append({
            "id": _next_id("contract"),
            "status": "已生效",
            "pending": False,
            "abnormal": False,
            "关联申请": "撤销试办-四期贷款",
            "合同编号": DEMO_CONTRACT,
            "借款金额": 2000.0,
            "年利率": "4.35%",
            "还款方式": "等额本金",
            "签约日期": "2026-08-29",
            "合同状态": "执行中",
            "备注说明": "提前结清撤销试办合同：四期各500元",
        })

    installments: list[dict[str, Any]] = []
    plan = [
        # 期次, 应还日期, 状态, 实还日期, 实还金额, 凭据
        (1, "2026-09-29", INSTALLMENT_PAID, "2026-09-28", 500.0, "RCPT-P1-001"),
        (2, "2026-10-29", INSTALLMENT_PAID, "2026-10-28", 500.0, "RCPT-P2-002"),
        (3, BUSINESS_DATE, INSTALLMENT_COLLECTABLE, "—", 0.0, "—"),
        (4, "2026-12-29", INSTALLMENT_COLLECTABLE, "—", 0.0, "—"),
    ]
    for seq, due, status, paid_date, paid_amount, receipt_no in plan:
        entry = {
            "id": _next_id("repayment"),
            "status": "已结清" if status == INSTALLMENT_PAID else "草稿",
            "pending": status != INSTALLMENT_PAID,
            "abnormal": False,
            "关联合同": DEMO_CONTRACT,
            "应还日期": due,
            "应还金额": 500.0,
            "实还日期": paid_date,
            "实还金额": paid_amount,
            "还款方式": "等额本金",
            "逾期天数": "0",
            "备注说明": f"第{seq}期（已实还，原凭据{receipt_no}）" if status == INSTALLMENT_PAID else f"第{seq}期",
            # 扩展字段：区分已收款与仍可收的期次。
            "期次序号": seq,
            "期次类型": "普通期次",
            "期次处理状态": status,
            "本期本金": 500.0,
            "已实收本金": paid_amount,
            "锁定来源": "—",
            "收款凭据": receipt_no,
        }
        _rows("repayment").append(entry)
        installments.append(entry)

        # 已入账期次的原收款凭据同样留痕到银行回单表，保证逐笔对账完整。
        if status == INSTALLMENT_PAID:
            register_bank_receipt(
                receipt_no=receipt_no,
                contract_no=DEMO_CONTRACT,
                amount=paid_amount,
                direction="客户来款",
                link_type="普通期次",
                link_ref=f"还款记录#{entry['id']}",
                operator=operator,
                remark=f"第{seq}期历史收款凭据",
            )
    return {"contract": DEMO_CONTRACT, "created": True, "installments": installments}


# ---------------------------------------------------------------------------
# 提前结清提交：覆盖期次锁定为「处理中」
# ---------------------------------------------------------------------------
def submit_early_settle(
    *,
    contract_no: str,
    settle_amount: float,
    operator: str,
    receipt_no: str | None = None,
    remark: str = "",
) -> tuple[dict[str, Any] | None, str]:
    """提交提前结清申请，并把未实还的普通期次锁定为处理中。"""
    installments = _installments(contract_no)
    if not installments:
        return None, f"合同 {contract_no} 没有可办理的还款期次"
    if _active_settle(contract_no) is not None:
        return None, f"合同 {contract_no} 已存在生效中的提前结清单，不能重复提交"

    settle_amount = _to_float(settle_amount)
    entry, _ = _rows_for_settle_create(
        contract_no=contract_no,
        settle_amount=settle_amount,
        operator=operator,
        remark=remark,
    )

    locked: list[int] = []
    for inst in installments:
        if inst.get("期次处理状态") == INSTALLMENT_PAID:
            # 已确认入账的期次保持已实还与原收款凭据，不参与锁定。
            continue
        inst["期次处理状态"] = INSTALLMENT_LOCKED
        inst["锁定来源"] = f"提前结清单#{entry['id']}"
        inst["备注说明"] = f"{inst.get('备注说明', '')} 提前结清处理中，期款暂不可收".strip()
        locked.append(int(inst["期次序号"]))

    entry["覆盖期次"] = "、".join(f"第{seq}期" for seq in locked)
    entry["在途结清款"] = settle_amount
    entry["实收结清款"] = 0.0
    entry["实退余款"] = 0.0
    # 在途阶段银行尚未入账：只挂待办跟踪，不登记回单，避免同一笔款到账时重复计收。
    entry["结清款状态"] = "银行在途" if receipt_no else "未提交银行"
    entry["银行回单"] = "—"
    entry["待确认回单号"] = receipt_no or "—"

    if receipt_no:
        _add_todo(
            contract_no=contract_no,
            todo_type="在途结清款确认",
            source_ref=receipt_no,
            amount=settle_amount,
            operator=operator,
            detail=f"提前结清单#{entry['id']}结清款在途（申报回单{receipt_no}），待银行入账确认",
        )
    return entry, f"提前结清单#{entry['id']}已提交，第{ '、'.join(str(seq) for seq in locked) }期进入处理中"


def _rows_for_settle_create(
    *, contract_no: str, settle_amount: float, operator: str, remark: str
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    entry = {
        "id": _next_id("early_settle"),
        "status": "待审批",
        "pending": True,
        "abnormal": False,
        "关联合同": contract_no,
        "剩余本金": settle_amount,
        "申请日期": _today(),
        "违约金": 0.0,
        "实还日期": "—",
        "处理状态": "待审批",
        "经办人员": operator,
        "备注说明": remark or "提前结清申请",
        # 撤销办理所需扩展字段。
        "撤销日期": "—",
        "撤销经办": "—",
        "撤销原因": "—",
        "覆盖期次": "—",
        "在途结清款": settle_amount,
        "实收结清款": 0.0,
        "实退余款": 0.0,
        "结清款状态": "未提交银行",
        "银行回单": "—",
        "待确认回单号": "—",
        "退款凭据": "—",
    }
    _rows("early_settle").append(entry)
    return entry, _installments(contract_no)


# ---------------------------------------------------------------------------
# 撤销办理：恢复普通期次，在途结清款转待确认，结果落还款待办
# ---------------------------------------------------------------------------
def revoke_early_settle(
    settle_id: int,
    *,
    operator: str,
    reason: str = "客户申请撤销",
) -> tuple[dict[str, Any] | None, str]:
    """撤销提前结清：恢复普通期次办理，在途结清款保留待银行确认。

    关键规则：
      - 已实还期次及其原收款凭据不受影响；
      - 被锁定的期次恢复为「待还款」，重新进入可办理序列；
      - 在途结清款不确认为实收本金，登记待办等待银行结果；
      - 撤销结果生成还款待办，下一次入口可查到可收款时间。
    """
    settle = _store().find("early_settle", settle_id)
    if settle is None:
        return None, f"提前还款单 {settle_id} 不存在或已归档"
    if settle.get("status") == SETTLE_REVOKED_STATUS:
        return None, f"提前还款单 {settle_id} 已撤销，不能重复办理"
    if settle.get("status") not in SETTLE_ACTIVE_STATUSES:
        return None, f"提前还款单 {settle_id} 当前状态「{settle.get('status')}」不允许撤销"

    contract_no = str(settle.get("关联合同"))
    in_transit = _to_float(settle.get("在途结清款"))
    pending_receipt_no = str(settle.get("待确认回单号", "—"))
    has_in_transit = in_transit > 0 and pending_receipt_no not in ("—", "", "None")

    # 1) 恢复被锁定的普通期次；已实还期次保持原样。
    restored: list[int] = []
    for inst in _installments(contract_no):
        if inst.get("期次处理状态") == INSTALLMENT_LOCKED:
            inst["期次处理状态"] = INSTALLMENT_COLLECTABLE
            inst["锁定来源"] = "—"
            inst["备注说明"] = f"第{inst['期次序号']}期提前结清已撤销，恢复普通期次办理"
            restored.append(int(inst["期次序号"]))

    # 2) 结清单置为已撤销；在途款不确认实收。
    settle["status"] = SETTLE_REVOKED_STATUS
    settle["pending"] = False
    settle["abnormal"] = False
    settle["处理状态"] = SETTLE_REVOKED_STATUS
    settle["撤销日期"] = _today()
    settle["撤销经办"] = operator
    settle["撤销原因"] = reason
    settle["结清款状态"] = "撤销待银行确认" if has_in_transit else "无在途款"
    settle["备注说明"] = f"{settle.get('备注说明', '')} 已撤销：恢复第{'、'.join(str(seq) for seq in restored)}期".strip()

    # 3) 在途结清款落还款待办，待银行回单到达后再分流（收款或退款）。
    if has_in_transit:
        _add_todo(
            contract_no=contract_no,
            todo_type="在途结清款确认",
            source_ref=pending_receipt_no,
            amount=in_transit,
            operator=operator,
            detail=(
                f"提前结清单#{settle_id}已撤销，结清款{in_transit:.2f}元仍在途；"
                f"到账后未用于本金的部分原路退回（预期回单{pending_receipt_no}）"
            ),
        )

    # 4) 撤销结果落还款待办：恢复期次重新可办，注明最早可收日期。
    next_one = next_collectable(contract_no)
    if next_one is not None:
        _add_todo(
            contract_no=contract_no,
            todo_type="普通期款收取",
            source_ref=f"撤销#{settle_id}-第{next_one['期次序号']}期",
            amount=_to_float(next_one.get("本期本金")),
            operator=operator,
            due_date=str(next_one.get("应还日期")),
            detail=(
                f"撤销提前结清单#{settle_id}后第{next_one['期次序号']}期恢复办理，"
                f"可收款日期{next_one.get('应还日期')}"
            ),
        )

    message = (
        f"提前结清单#{settle_id}已撤销，第{'、'.join(str(seq) for seq in restored) or '无'}期恢复普通期次办理"
    )
    if has_in_transit:
        message += f"；在途结清款{in_transit:.2f}元待银行确认，未确认前不计实收本金"
    return settle, message


# ---------------------------------------------------------------------------
# 普通期款收取：银行允许正常期款先收
# ---------------------------------------------------------------------------
def receive_installment(
    repayment_id: int,
    *,
    receipt_no: str,
    operator: str,
    paid_date: str | None = None,
) -> tuple[dict[str, Any] | None, str]:
    """收取一期普通期款并关联银行回单；重复回单只记一次。"""
    inst = _store().find("repayment", repayment_id)
    if inst is None:
        return None, f"还款记录 {repayment_id} 不存在或已归档"
    if inst.get("期次类型", "普通期次") != "普通期次":
        return None, "该记录不是普通期次，不能按普通期款收取"

    receipt_no = str(receipt_no).strip()
    duplicate = next(
        (row for row in _rows("bank_receipt") if str(row.get("回单编号")) == receipt_no),
        None,
    )
    if duplicate is not None:
        return None, (
            f"回单{receipt_no}已登记（关联{duplicate.get('关联类型')}"
            f"{duplicate.get('关联凭据')}），同一回单只记一次"
        )

    if inst.get("期次处理状态") == INSTALLMENT_PAID:
        return None, f"第{inst.get('期次序号')}期已实还，不能重复确认实收"
    if inst.get("期次处理状态") == INSTALLMENT_LOCKED:
        settle = _active_settle(str(inst.get("关联合同")))
        ref = f"提前结清单#{settle['id']}" if settle else "生效中的提前结清单"
        return None, (
            f"第{inst.get('期次序号')}期在{ref}处理中，期款暂不可收；"
            "客户撤销提前结清后即可正常缴纳"
        )

    principal = _to_float(inst.get("本期本金") or inst.get("应还金额"))
    paid_date = paid_date or _today()
    inst["期次处理状态"] = INSTALLMENT_PAID
    inst["status"] = "已结清"
    inst["pending"] = False
    inst["abnormal"] = False
    inst["实还日期"] = paid_date
    inst["实还金额"] = principal
    inst["已实收本金"] = principal
    inst["收款凭据"] = receipt_no
    inst["备注说明"] = f"第{inst['期次序号']}期普通期款已实收，回单{receipt_no}"

    receipt, _ = register_bank_receipt(
        receipt_no=receipt_no,
        contract_no=str(inst.get("关联合同")),
        amount=principal,
        direction="客户来款",
        link_type="普通期次",
        link_ref=f"还款记录#{repayment_id}",
        operator=operator,
        remark=f"第{inst['期次序号']}期期款",
    )
    _close_matching_installment_todos(str(inst.get("关联合同")), int(inst["期次序号"]))
    return inst, f"第{inst['期次序号']}期已实收{principal:.2f}元，回单{receipt_no}已关联普通期次"


def _close_matching_installment_todos(contract_no: str, seq: int) -> None:
    suffix = f"-第{seq}期"
    for row in _rows("repayment_todo"):
        if (
            row.get("关联合同") == contract_no
            and row.get("待办类型") == "普通期款收取"
            and str(row.get("来源单据", "")).endswith(suffix)
            and row.get("待办状态") == "待处理"
        ):
            row["待办状态"] = "已完成"
            row["status"] = "已完成"
            row["pending"] = False


# ---------------------------------------------------------------------------
# 迟到的结清款到账：未用于归还本金的部分原路退回
# ---------------------------------------------------------------------------
def receive_late_settlement(
    settle_id: int,
    *,
    receipt_no: str,
    operator: str,
    arrival_amount: float | None = None,
    refund_receipt_no: str | None = None,
) -> tuple[dict[str, Any] | None, str]:
    """银行收到撤销后迟到的结清款，分流处理并逐笔留痕。

    规则：
      - 同一回单重复提交只记一次；
      - 结清款只能冲抵当前「待还款」且已到期可收的期次本金，
        已实还期次不得二次确认实收；
      - 未用于归还本金的部分原路退回，退款凭据关联提前结清单。
    """
    settle = _store().find("early_settle", settle_id)
    if settle is None:
        return None, f"提前还款单 {settle_id} 不存在或已归档"
    if settle.get("status") != SETTLE_REVOKED_STATUS:
        return None, f"提前还款单 {settle_id} 未撤销，迟到结清款分流仅适用于已撤销单据"

    receipt_no = str(receipt_no).strip()
    duplicate = next(
        (row for row in _rows("bank_receipt") if str(row.get("回单编号")) == receipt_no),
        None,
    )
    if duplicate is not None:
        return None, (
            f"回单{receipt_no}已登记（关联{duplicate.get('关联类型')}"
            f"{duplicate.get('关联凭据')}），同一回单只记一次"
        )

    contract_no = str(settle.get("关联合同"))
    arrival = _to_float(arrival_amount if arrival_amount is not None else settle.get("在途结清款"))
    if arrival <= 0:
        return None, "到账结清款金额必须大于0"

    receipt, _ = register_bank_receipt(
        receipt_no=receipt_no,
        contract_no=contract_no,
        amount=arrival,
        direction="客户来款",
        link_type="提前结清单",
        link_ref=f"提前结清单#{settle_id}",
        operator=operator,
        remark="撤销后迟到的结清款",
    )

    # 可冲抵范围：撤销后处于待还款、且已到应还日期（当日到期即可收）的期次。
    applied = 0.0
    applied_seq: list[int] = []
    remaining = arrival
    for inst in _installments(contract_no):
        if remaining <= 0:
            break
        if inst.get("期次处理状态") != INSTALLMENT_COLLECTABLE:
            continue
        if str(inst.get("应还日期")) > _today():
            continue
        principal = _to_float(inst.get("本期本金") or inst.get("应还金额"))
        use = min(principal, remaining)
        inst["期次处理状态"] = INSTALLMENT_PAID
        inst["status"] = "已结清"
        inst["pending"] = False
        inst["实还日期"] = _today()
        inst["实还金额"] = use
        inst["已实收本金"] = use
        inst["收款凭据"] = receipt_no
        inst["备注说明"] = f"第{inst['期次序号']}期由迟到结清款冲抵本金{use:.2f}元，回单{receipt_no}"
        applied += use
        remaining = round(remaining - use, 2)
        applied_seq.append(int(inst["期次序号"]))
        _close_matching_installment_todos(contract_no, int(inst["期次序号"]))

    refund = round(arrival - applied, 2)
    settle["实收结清款"] = applied
    settle["实退余款"] = refund
    settle["结清款状态"] = "已到账分流"
    settle["银行回单"] = receipt_no
    settle["待确认回单号"] = "—"
    settle["处理状态"] = SETTLE_REVOKED_STATUS

    if refund > 0:
        refund_no = refund_receipt_no or f"RFND-{receipt_no}"
        refund_receipt, _ = register_bank_receipt(
            receipt_no=refund_no,
            contract_no=contract_no,
            amount=refund,
            direction="原路退款",
            link_type="提前结清单",
            link_ref=f"提前结清单#{settle_id}",
            operator=operator,
            remark=f"迟到结清款未用于本金部分原路退回（来款回单{receipt_no}）",
        )
        settle["退款凭据"] = refund_no
        _add_todo(
            contract_no=contract_no,
            todo_type="余款退还",
            source_ref=refund_no,
            amount=refund,
            operator=operator,
            detail=f"提前结清单#{settle_id}原路退款{refund:.2f}元，退款凭据{refund_no}",
        )

    _close_todos(receipt_no, "在途结清款确认")
    # 撤销时按申报回单号挂的待办，也一并关闭。
    pending_no = str(settle.get("待确认回单号"))
    if pending_no not in ("—", "", "None") and pending_no != receipt_no:
        _close_todos(pending_no, "在途结清款确认")
    # 兜底：该结清单下任何残留的在途确认待办都视为已分流办结。
    for row in _rows("repayment_todo"):
        if (
            row.get("关联合同") == contract_no
            and row.get("待办类型") == "在途结清款确认"
            and row.get("待办状态") == "待处理"
            and f"#{settle_id}" in str(row.get("备注说明", "")) + str(row.get("来源单据", ""))
        ):
            row["待办状态"] = "已完成"
            row["status"] = "已完成"
            row["pending"] = False

    parts = [f"迟到结清款到账{arrival:.2f}元"]
    if applied_seq:
        parts.append(f"冲抵第{'、'.join(str(seq) for seq in applied_seq)}期本金{applied:.2f}元")
    else:
        parts.append("无可冲抵的到期期次，未确认任何本金实收")
    if refund > 0:
        parts.append(f"原路退回{refund:.2f}元（凭据{settle['退款凭据']}）")
    return settle, "；".join(parts)


# ---------------------------------------------------------------------------
# 经办核对：可收性、实收本金、实退余款、下一可收款时间
# ---------------------------------------------------------------------------
def next_collectable(contract_no: str) -> dict[str, Any] | None:
    """返回下一张可以办理的期款（待还款且未被结清锁定）。"""
    for inst in _installments(contract_no):
        if inst.get("期次处理状态") == INSTALLMENT_COLLECTABLE:
            return inst
    return None


def collectability_guide(repayment_id: int) -> dict[str, Any]:
    """经办答复客户：本期现在能否缴、怎么查尾款及余款。"""
    inst = _store().find("repayment", repayment_id)
    if inst is None:
        return {"ok": False, "message": f"还款记录 {repayment_id} 不存在或已归档"}
    contract_no = str(inst.get("关联合同"))
    seq = inst.get("期次序号")
    state = inst.get("期次处理状态")
    principal = _to_float(inst.get("本期本金") or inst.get("应还金额"))
    paid_principal = _to_float(inst.get("已实收本金"))

    if state == INSTALLMENT_PAID:
        can_collect = False
        advice = f"第{seq}期已实还{paid_principal:.2f}元，原收款凭据{inst.get('收款凭据')}，无需再缴"
    elif state == INSTALLMENT_LOCKED:
        settle = _active_settle(contract_no)
        can_collect = False
        advice = (
            f"第{seq}期在提前结清单#{settle['id'] if settle else '?'}处理中，现在不能缴；"
            "客户撤销提前结清后本期待还款恢复，即可正常缴纳"
        )
    else:
        can_collect = True
        advice = f"第{seq}期现在可以缴纳，应还本金{principal:.2f}元，缴费后回单关联本普通期次"

    snapshot = contract_reconciliation(contract_no)
    next_one = next_collectable(contract_no)
    return {
        "ok": True,
        "repayment_id": repayment_id,
        "期次序号": seq,
        "本期是否可收": can_collect,
        "本期本金": principal,
        "本期已实收本金": paid_principal,
        "经办提示": advice,
        "尾款查询": {
            "合同剩余本金": snapshot["剩余待还本金"],
            "已实收本金合计": snapshot["已实收本金合计"],
            "在途结清款": snapshot["在途结清款合计"],
            "实退余款合计": snapshot["实退余款合计"],
        },
        "下一张可办理期款": (
            None if next_one is None
            else {
                "还款记录id": next_one["id"],
                "期次序号": next_one["期次序号"],
                "可收款日期": next_one["应还日期"],
                "待收本金": _to_float(next_one.get("本期本金")),
            }
        ),
    }


def contract_reconciliation(contract_no: str) -> dict[str, Any]:
    """逐笔对账：期次本金、实收、在途结清款、退款与待办。"""
    installments = _installments(contract_no)
    total_principal = round(sum(_to_float(i.get("本期本金") or i.get("应还金额")) for i in installments), 2)
    paid_principal = round(sum(_to_float(i.get("已实收本金")) for i in installments), 2)
    outstanding = round(total_principal - paid_principal, 2)

    settles = [row for row in _rows("early_settle") if row.get("关联合同") == contract_no]
    in_transit = round(
        sum(
            _to_float(row.get("在途结清款"))
            for row in settles
            if row.get("结清款状态") in ("银行在途", "撤销待银行确认", "未提交银行")
        ),
        2,
    )
    settled_received = round(sum(_to_float(row.get("实收结清款")) for row in settles), 2)
    refunded = round(sum(_to_float(row.get("实退余款")) for row in settles), 2)

    receipts = [row for row in _rows("bank_receipt") if row.get("关联合同") == contract_no]
    receipt_in = round(sum(_to_float(r.get("回单金额")) for r in receipts if r.get("回单类型") == "客户来款"), 2)
    receipt_out = round(sum(_to_float(r.get("回单金额")) for r in receipts if r.get("回单类型") == "原路退款"), 2)

    todos = [
        row for row in _rows("repayment_todo")
        if row.get("关联合同") == contract_no and row.get("待办状态") == "待处理"
    ]
    next_one = next_collectable(contract_no)

    # 不变量：任何一笔本金只能被确认一次实收。
    no_double_count = paid_principal <= total_principal + 0.001 and all(
        _to_float(i.get("已实收本金")) <= _to_float(i.get("本期本金") or i.get("应还金额")) + 0.001
        for i in installments
    )
    # 回单收支平衡：来款 = 已确认实收本金 + 已原路退款 + 仍在途待分流的结清款。
    receipt_balanced = abs(receipt_in - (paid_principal + refunded + in_transit)) <= 0.01

    return {
        "合同编号": contract_no,
        "期次本金合计": total_principal,
        "已实收本金合计": paid_principal,
        "剩余待还本金": outstanding,
        "在途结清款合计": in_transit,
        "结清款冲抵本金合计": settled_received,
        "实退余款合计": refunded,
        "回单来款合计": receipt_in,
        "回单退款合计": receipt_out,
        "无重复实收": no_double_count,
        "回单收支平衡": receipt_balanced,
        "期次明细": [
            {
                "还款记录id": i["id"],
                "期次序号": i.get("期次序号"),
                "应还日期": i.get("应还日期"),
                "本期本金": _to_float(i.get("本期本金") or i.get("应还金额")),
                "已实收本金": _to_float(i.get("已实收本金")),
                "期次处理状态": i.get("期次处理状态"),
                "收款凭据": i.get("收款凭据"),
            }
            for i in installments
        ],
        "待办": [
            {
                "待办类型": t.get("待办类型"),
                "来源单据": t.get("来源单据"),
                "待办金额": t.get("待办金额"),
                "可办理日期": t.get("可办理日期"),
                "待办状态": t.get("待办状态"),
            }
            for t in todos
        ],
        "下一张可办理期款": (
            None if next_one is None
            else {
                "还款记录id": next_one["id"],
                "期次序号": next_one["期次序号"],
                "可收款日期": next_one["应还日期"],
                "待收本金": _to_float(next_one.get("本期本金")),
            }
        ),
    }
