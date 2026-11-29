"""提前结清撤销办理：端到端 HTTP 试办脚本（四期 × 500 元合同）。

流程对应业务剧本：
  1. 准备四期合同（前两期已实还，第三期当日到期）；
  2. 提交提前结清 1000 元，银行在途，第三、四期锁定；
  3. 处理中客户尝试缴第三期，被拦截，经办告知不能缴及原因；
  4. 客户撤销提前结清，期次恢复、待办落地；
  5. 客户实际缴纳第三期 500 元成功，重复回单被拒；
  6. 银行稍后收到迟到结清款 1000 元，未用于本金部分原路退回；
  7. 逐笔对账并核对下一张可办理期款（第四期）。
"""
from __future__ import annotations

import json
import urllib.parse
import urllib.request

BASE = "http://127.0.0.1:8000/api"


def call(method: str, path: str, payload: dict | None = None) -> dict:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req) as resp:
        return json.loads(resp.read().decode("utf-8"))


def get_list(module: str, filters: dict) -> list:
    query = urllib.parse.urlencode(filters)
    return call("GET", f"/{module}?{query}")["items"]


def line(title: str) -> None:
    print(f"\n{'=' * 72}\n{title}\n{'=' * 72}")


def main() -> None:
    line("步骤1 准备四期试办合同（每期本金500元，前两期已实还，第三期今日到期）")
    print(call("POST", "/settle/demo-contract", {"operator": "客户经理A"})["message"])
    installments = sorted(
        get_list("repayment", {"关联合同": "CONT-CXL-01"}),
        key=lambda r: int(r["期次序号"]),
    )
    ids_by_seq = {int(r["期次序号"]): int(r["id"]) for r in installments}
    for r in installments:
        print(
            f" 第{r['期次序号']}期 应还{r['应还日期']} 本金{r['本期本金']:.0f} "
            f"实收{r['已实收本金']:.0f} 状态={r['期次处理状态']} 凭据={r['收款凭据']}"
        )

    line("步骤2 提交提前结清：结清款1000元银行在途")
    submitted = call("POST", "/settle/contracts/CONT-CXL-01/submit", {
        "settle_amount": 1000.0,
        "operator": "客户经理A",
        "receipt_no": "RCPT-SETTLE-1000",
        "remark": "客户申请提前结清",
    })
    settle_id = int(submitted["entry"]["id"])
    print(submitted["message"])
    print(f" 结清单#{settle_id} 状态={submitted['entry']['status']} "
          f"结清款={submitted['entry']['结清款状态']} 覆盖={submitted['entry']['覆盖期次']}")
    for r in get_list("repayment", {"关联合同": "CONT-CXL-01"}):
        print(f" 第{r['期次序号']}期 -> {r['期次处理状态']}（锁定来源：{r['锁定来源']}）")

    line("步骤3 处理中客户实际尝试缴纳第三期500元（预期拦截）")
    blocked = call("POST", f"/settle/installments/{ids_by_seq[3]}/receive", {
        "receipt_no": "RCPT-P3-BLOCK", "operator": "经办柜员",
    })
    print(f" ok={blocked['ok']} 提示：{blocked['message']}")
    guide = call("GET", f"/settle/installments/{ids_by_seq[3]}/collectability")
    print(f" 经办核对：本期可收={guide['本期是否可收']}")
    print(f" 答复口径：{guide['经办提示']}")
    print(f" 尾款查询：{json.dumps(guide['尾款查询'], ensure_ascii=False)}")

    line("步骤4 客户撤销提前结清（原银行提交仍在途）")
    revoked = call("POST", f"/settle/early-settles/{settle_id}/revoke", {
        "operator": "经办柜员", "reason": "客户改变主意，申请撤销提前结清",
    })
    print(revoked["message"])
    print(f" 结清单状态={revoked['entry']['status']} 结清款状态={revoked['entry']['结清款状态']} "
          f"实收结清款={revoked['entry']['实收结清款']:.0f}")
    for todo in get_list("repayment_todo", {"关联合同": "CONT-CXL-01"}):
        print(f" 待办：{todo['待办类型']} 金额={todo['待办金额']:.0f} "
              f"可办理日期={todo['可办理日期']} 状态={todo['待办状态']} 来源={todo['来源单据']}")

    line("步骤5 撤销后客户实际缴纳第三期500元")
    paid = call("POST", f"/settle/installments/{ids_by_seq[3]}/receive", {
        "receipt_no": "RCPT-P3-003", "operator": "经办柜员",
    })
    print(paid["message"])
    dup = call("POST", f"/settle/installments/{ids_by_seq[3]}/receive", {
        "receipt_no": "RCPT-P3-003", "operator": "经办柜员",
    })
    print(f" 重复提交同一回单：ok={dup['ok']} 提示：{dup['message']}")
    guide2 = call("GET", f"/settle/installments/{ids_by_seq[3]}/collectability")
    print(f" 第三期复核：{guide2['经办提示']}")

    line("步骤6 模拟银行稍后收到迟到结清款1000元")
    late = call("POST", f"/settle/early-settles/{settle_id}/late-receipt", {
        "receipt_no": "RCPT-SETTLE-LATE", "operator": "银行对接柜员",
    })
    print(late["message"])
    print(f" 实收结清款={late['entry']['实收结清款']:.0f} 实退余款={late['entry']['实退余款']:.0f} "
          f"退款凭据={late['entry']['退款凭据']}")
    for r in get_list("bank_receipt", {"关联合同": "CONT-CXL-01"}):
        print(f" 回单{r['回单编号']} {r['回单类型']} {r['回单金额']:.0f} "
              f"关联={r['关联类型']}/{r['关联凭据']}")

    line("步骤7 逐笔对账与下一张可办理期款")
    recon = call("GET", "/settle/contracts/CONT-CXL-01/reconciliation")
    for key in (
        "期次本金合计", "已实收本金合计", "剩余待还本金", "在途结清款合计",
        "结清款冲抵本金合计", "实退余款合计", "回单来款合计", "回单退款合计",
        "无重复实收", "回单收支平衡",
    ):
        print(f" {key}: {recon[key]}")
    print(" 期次明细：")
    for item in recon["期次明细"]:
        print(f"  第{item['期次序号']}期 本金{item['本期本金']:.0f} "
              f"实收{item['已实收本金']:.0f} {item['期次处理状态']} 凭据={item['收款凭据']}")
    print(" 剩余待办：")
    for todo in recon["待办"]:
        print(f"  {todo['待办类型']} {todo['待办金额']:.0f} 来源={todo['来源单据']}")
    nxt = recon["下一张可办理期款"]
    print(f" 下一张可办理期款：第{nxt['期次序号']}期 可收款日期={nxt['可收款日期']} "
          f"待收本金={nxt['待收本金']:.0f}")


if __name__ == "__main__":
    main()
