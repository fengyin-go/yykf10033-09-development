"""提前结清撤销办理端到端测试。

场景（与业务试办脚本一致）：
  四期贷款每期本金 500 元，前两期已实还；客户申请提前结清（结清款 1000 元在途），
  随后撤销；撤销当日第三期到期，客户实际尝试缴纳第三期；银行稍后收到迟到结清款。
断言覆盖：
  - 提前结清把申请覆盖期次锁为处理中，但已入账期次与原凭据不变；
  - 撤销后普通期次恢复办理，下一次入口给出可收款日期；
  - 在途结清款与第三、四期不会对同一笔本金确认两次实收；
  - 迟到结清款中未用于本金的部分原路退回，回单关联可追溯；
  - 重复提交同一回单只记一次；撤销结果落到还款待办。
"""
from __future__ import annotations

import importlib

import app.seed as seed_mod
import app.store as store_mod
from app.services import settle_flow


def _fresh_store():
    importlib.reload(seed_mod)
    importlib.reload(store_mod)
    import app.store as store
    return store.store


def _demo_ids(store):
    rows = sorted(
        [r for r in store.rows("repayment") if r.get("关联合同") == settle_flow.DEMO_CONTRACT],
        key=lambda r: int(r["期次序号"]),
    )
    return {int(r["期次序号"]): int(r["id"]) for r in rows}


def _settle_id(store):
    return store.rows("early_settle")[-1]["id"]


def test_full_revoke_workflow():
    store = _fresh_store()
    settle_flow.ensure_demo_contract()
    ids = _demo_ids(store)
    p1, p2, p3, p4 = (ids[1], ids[2], ids[3], ids[4])

    # ---- 0. 初始：前两期已实还，原凭据保留；第三期当日到期可收 ----
    guide0 = settle_flow.collectability_guide(p3)
    assert guide0["ok"] is True
    assert guide0["本期是否可收"] is True
    inst1 = store.find("repayment", p1)
    inst2 = store.find("repayment", p2)
    assert inst1["期次处理状态"] == "已实还"
    assert inst1["收款凭据"] == "RCPT-P1-001"
    assert inst1["已实收本金"] == 500.0
    assert inst2["收款凭据"] == "RCPT-P2-002"

    # ---- 1. 提交提前结清：1000 元结清款银行在途，第三、四期锁定 ----
    entry, msg = settle_flow.submit_early_settle(
        contract_no=settle_flow.DEMO_CONTRACT,
        settle_amount=1000.0,
        operator="客户经理A",
        receipt_no="RCPT-SETTLE-1000",
    )
    settle_id = entry["id"]
    assert entry["status"] == "待审批"
    assert store.find("repayment", p3)["期次处理状态"] == "处理中（结清锁定）"
    assert store.find("repayment", p4)["期次处理状态"] == "处理中（结清锁定）"
    # 已实还期次与凭据不受影响
    assert store.find("repayment", p1)["期次处理状态"] == "已实还"
    assert store.find("repayment", p1)["收款凭据"] == "RCPT-P1-001"
    assert store.find("repayment", p1)["已实收本金"] == 500.0

    # 处理中客户来缴第三期：必须被拦住
    blocked, block_msg = settle_flow.receive_installment(p3, receipt_no="RCPT-P3-X", operator="经办柜员")
    assert blocked is None
    assert "不能收" in block_msg or "暂不可收" in block_msg
    guide_locked = settle_flow.collectability_guide(p3)
    assert guide_locked["本期是否可收"] is False
    # 被拦截的回单不得留痕
    assert all(r["回单编号"] != "RCPT-P3-X" for r in store.rows("bank_receipt"))

    # ---- 2. 撤销提前结清：期次恢复，在途款不确认实收，待办落地 ----
    revoked, revoke_msg = settle_flow.revoke_early_settle(settle_id, operator="经办柜员")
    assert revoked["status"] == "已撤销"
    assert store.find("repayment", p3)["期次处理状态"] == "待还款"
    assert store.find("repayment", p4)["期次处理状态"] == "待还款"
    assert revoked["实收结清款"] == 0.0  # 在途款未确认本金
    assert "在途" in revoke_msg

    todos = store.rows("repayment_todo")
    assert any(t["待办类型"] == "在途结清款确认" and t["来源单据"] == "RCPT-SETTLE-1000" for t in todos)
    p3_todo = next(t for t in todos if t["待办类型"] == "普通期款收取" and str(t["来源单据"]).endswith("-第3期"))
    assert p3_todo["可办理日期"] == settle_flow.BUSINESS_DATE

    # 下一次入口必须说明何时可以收款
    guide_after = settle_flow.collectability_guide(p3)
    assert guide_after["本期是否可收"] is True
    assert guide_after["下一张可办理期款"]["期次序号"] == 3
    assert guide_after["下一张可办理期款"]["可收款日期"] == settle_flow.BUSINESS_DATE

    # ---- 3. 撤销后客户实际缴纳第三期 500 元 ----
    paid3, paid_msg = settle_flow.receive_installment(p3, receipt_no="RCPT-P3-003", operator="经办柜员")
    assert paid3 is not None
    assert paid3["已实收本金"] == 500.0
    assert paid3["收款凭据"] == "RCPT-P3-003"
    receipt3 = next(r for r in store.rows("bank_receipt") if r["回单编号"] == "RCPT-P3-003")
    assert receipt3["关联类型"] == "普通期次"
    assert receipt3["关联凭据"] == f"还款记录#{p3}"
    # 待办同步办结
    assert next(
        t for t in store.rows("repayment_todo") if str(t["来源单据"]).endswith("-第3期")
    )["待办状态"] == "已完成"

    # 重复提交同一回单只记一次
    again, again_msg = settle_flow.receive_installment(p3, receipt_no="RCPT-P3-003", operator="经办柜员")
    assert again is None
    assert "只记一次" in again_msg
    receipt_count = sum(1 for r in store.rows("bank_receipt") if r["回单编号"] == "RCPT-P3-003")
    assert receipt_count == 1
    # 第三期实收不被改变
    assert store.find("repayment", p3)["已实收本金"] == 500.0

    # ---- 4. 银行稍后收到迟到结清款 1000 元 ----
    late, late_msg = settle_flow.receive_late_settlement(
        settle_id, receipt_no="RCPT-SETTLE-LATE", operator="经办柜员",
    )
    assert late is not None
    # 第四期 2026-12-29 未到期，不能用结清款冲抵；1000 元全部原路退回
    assert late["实收结清款"] == 0.0
    assert late["实退余款"] == 1000.0
    refund_receipt = next(r for r in store.rows("bank_receipt") if r["回单编号"] == late["退款凭据"])
    assert refund_receipt["回单类型"] == "原路退款"
    assert refund_receipt["关联类型"] == "提前结清单"
    assert refund_receipt["关联凭据"] == f"提前结清单#{settle_id}"
    late_receipt = next(r for r in store.rows("bank_receipt") if r["回单编号"] == "RCPT-SETTLE-LATE")
    assert late_receipt["关联类型"] == "提前结清单"

    # 重复提交迟到回单同样只记一次
    dup, dup_msg = settle_flow.receive_late_settlement(
        settle_id, receipt_no="RCPT-SETTLE-LATE", operator="经办柜员",
    )
    assert dup is None
    assert "只记一次" in dup_msg

    # ---- 5. 逐笔对账：本金不重复确认、回单收支平衡、下一可办为第四期 ----
    recon = settle_flow.contract_reconciliation(settle_flow.DEMO_CONTRACT)
    assert recon["期次本金合计"] == 2000.0
    assert recon["已实收本金合计"] == 1500.0  # 前两期 + 第三期
    assert recon["剩余待还本金"] == 500.0     # 仅剩第四期
    assert recon["实退余款合计"] == 1000.0
    assert recon["无重复实收"] is True
    assert recon["回单收支平衡"] is True
    # 来款 = 前两期1000 + 第三期500 + 迟到结清款1000 = 2500；退款 1000；2500 = 1500 + 1000
    assert recon["回单来款合计"] == 2500.0
    assert recon["回单退款合计"] == 1000.0
    assert recon["下一张可办理期款"]["期次序号"] == 4
    assert recon["下一张可办理期款"]["可收款日期"] == "2026-12-29"
    # 在途结清款待办已关闭，余款退还待办已生成
    assert not any(
        t["待办类型"] == "在途结清款确认" and t["待办状态"] == "待处理"
        for t in recon["待办"]
    )
    assert any(t["待办类型"] == "余款退还" for t in recon["待办"])

    # 第四期仍欠、恢复办理，且没有被任何在途/迟到资金二次确认
    inst4 = store.find("repayment", p4)
    assert inst4["期次处理状态"] == "待还款"
    assert inst4["已实收本金"] == 0.0


def test_late_settlement_can_offset_due_installment():
    """边界：撤销时第三期仍未缴，迟到结清款可冲抵当日到期本金，余款退回。"""
    store = _fresh_store()
    settle_flow.ensure_demo_contract()
    ids = _demo_ids(store)
    p3, p4 = ids[3], ids[4]

    entry, _ = settle_flow.submit_early_settle(
        contract_no=settle_flow.DEMO_CONTRACT,
        settle_amount=1000.0,
        operator="客户经理A",
        receipt_no="RCPT-SETTLE-1000",
    )
    settle_id = entry["id"]
    settle_flow.revoke_early_settle(settle_id, operator="经办柜员")

    # 客户未缴第三期，银行直接收到迟到结清款
    late, msg = settle_flow.receive_late_settlement(
        settle_id, receipt_no="RCPT-SETTLE-LATE", operator="经办柜员",
    )
    assert late["实收结清款"] == 500.0       # 冲抵第三期本金
    assert late["实退余款"] == 500.0         # 剩余原路退回
    assert store.find("repayment", p3)["期次处理状态"] == "已实还"
    assert store.find("repayment", p3)["已实收本金"] == 500.0
    assert store.find("repayment", p4)["期次处理状态"] == "待还款"  # 未到期不动
    recon = settle_flow.contract_reconciliation(settle_flow.DEMO_CONTRACT)
    assert recon["无重复实收"] is True
    assert recon["回单收支平衡"] is True
    assert recon["下一张可办理期款"]["期次序号"] == 4


def test_revoke_without_in_transit_receipt():
    """边界：撤销时没有在途回单，不生成在途待办，期次照常恢复。"""
    store = _fresh_store()
    settle_flow.ensure_demo_contract()
    entry, _ = settle_flow.submit_early_settle(
        contract_no=settle_flow.DEMO_CONTRACT,
        settle_amount=1000.0,
        operator="客户经理A",
    )
    settle_id = entry["id"]
    revoked, msg = settle_flow.revoke_early_settle(settle_id, operator="经办柜员")
    assert revoked["status"] == "已撤销"
    assert revoked["结清款状态"] == "无在途款"
    assert not any(t["待办类型"] == "在途结清款确认" for t in store.rows("repayment_todo"))
    # 重复撤销被拒绝
    again, again_msg = settle_flow.revoke_early_settle(settle_id, operator="经办柜员")
    assert again is None
    assert "已撤销" in again_msg


def test_paid_installments_keep_original_evidence_throughout():
    """已确认入账的前两期在提交、撤销、迟到款全流程后保持已实还与原凭据。"""
    store = _fresh_store()
    settle_flow.ensure_demo_contract()
    ids = _demo_ids(store)
    p1, p2 = ids[1], ids[2]
    entry, _ = settle_flow.submit_early_settle(
        contract_no=settle_flow.DEMO_CONTRACT,
        settle_amount=1000.0,
        operator="客户经理A",
        receipt_no="RCPT-SETTLE-1000",
    )
    settle_id = entry["id"]
    settle_flow.revoke_early_settle(settle_id, operator="经办柜员")
    settle_flow.receive_late_settlement(
        settle_id, receipt_no="RCPT-SETTLE-LATE", operator="经办柜员",
    )
    for pid, receipt_no in ((p1, "RCPT-P1-001"), (p2, "RCPT-P2-002")):
        inst = store.find("repayment", pid)
        assert inst["期次处理状态"] == "已实还"
        assert inst["已实收本金"] == 500.0
        assert inst["收款凭据"] == receipt_no
    # 历史回单仍关联普通期次
    assert any(
        r["回单编号"] == "RCPT-P1-001" and r["关联类型"] == "普通期次"
        for r in store.rows("bank_receipt")
    )


def test_bank_receipt_service_rejects_duplicate_and_bad_link():
    """通用登记入口同样保证回单唯一且关联类型合法。"""
    _fresh_store()
    from app.services import service_for
    svc = service_for("bank_receipt")
    payload = {
        "回单编号": "RCPT-UNIQUE-1",
        "关联合同": "CONT-X",
        "回单类型": "客户来款",
        "回单金额": 100.0,
        "关联类型": "普通期次",
        "关联凭据": "还款记录#99",
        "经办人员": "经办柜员",
        "登记日期": "2026-11-29",
        "回单状态": "已登记",
        "备注说明": "",
    }
    created, missing = svc.create_entry(dict(payload))
    assert created is not None and missing == []
    again, missing2 = svc.create_entry(dict(payload))
    assert again is None and any("只记一次" in m for m in missing2)
    bad = dict(payload, 回单编号="RCPT-UNIQUE-2", 关联类型="不明单据")
    none_entry, missing3 = svc.create_entry(bad)
    assert none_entry is None and any("提前结清单" in m for m in missing3)


def test_early_settle_service_revoke_action_and_terminal_pending():
    """通用动作入口的「撤销办理」落到领域流程，撤销后不再挂待办。"""
    store = _fresh_store()
    settle_flow.ensure_demo_contract()
    entry, _ = settle_flow.submit_early_settle(
        contract_no=settle_flow.DEMO_CONTRACT,
        settle_amount=1000.0,
        operator="客户经理A",
        receipt_no="RCPT-SETTLE-1000",
    )
    settle_id = entry["id"]
    from app.services import service_for
    svc = service_for("early_settle")
    result, msg = svc.run_action(settle_id, "撤销办理")
    assert result is not None and result["status"] == "已撤销"
    assert result["pending"] is False
    # 已结清同样是终态，不挂待办（修复旧逻辑把已结清当 pending 的缺陷）
    entry2, _ = settle_flow.submit_early_settle(
        contract_no=settle_flow.DEMO_CONTRACT,
        settle_amount=500.0,
        operator="客户经理A",
    )
    done, _ = svc.run_action(entry2["id"], "审批结清")
    assert done["status"] == "已结清" and done["pending"] is False
