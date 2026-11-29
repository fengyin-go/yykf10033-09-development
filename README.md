# 信贷审批协作台

客户经理、风控专员和审批主管协同受理贷款申请、执行风险评估、多层审批放款并跟踪贷后管理。

这是一个前后端分离的管理平台：前端 Vue 3 + Vite + TypeScript，后端 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 贷款申请 | `application` | 申请单 | 申请人、身份证号、贷款金额 |
| 风险评估 | `risk_assess` | 评估单 | 关联申请、信用评分、收入负债比 |
| 审批流程 | `approval` | 审批单 | 关联申请、审批节点、审批人员 |
| 合同签订 | `contract` | 合同 | 关联申请、合同编号、借款金额 |
| 放款管理 | `disburse` | 放款单 | 关联合同、放款金额、收款账户 |
| 还款记录 | `repayment` | 还款记录 | 关联合同、应还日期、应还金额、期次处理状态、已实收本金、收款凭据 |
| 还款待办 | `repayment_todo` | 还款待办 | 待办类型、来源单据、待办金额、可办理日期 |
| 银行回单 | `bank_receipt` | 银行回单 | 回单编号、回单类型、回单金额、关联类型（提前结清单/普通期次） |
| 催收管理 | `collection` | 催收单 | 关联合同、逾期金额、逾期天数 |
| 抵押物管理 | `collateral` | 抵押物 | 关联申请、抵押物类型、评估价值 |
| 客户档案 | `customer_profile` | 客户 | 客户姓名、身份证号、联系电话 |
| 授信额度 | `credit_line` | 额度单 | 关联客户、授信金额、已用额度 |
| 贷后检查 | `review_report` | 检查单 | 关联合同、检查类型、检查结论 |
| 费用管理 | `fee_mgmt` | 费用单 | 关联合同、费用类型、费用金额 |
| 担保管理 | `guarantee` | 担保单 | 关联申请、担保人、担保方式 |
| 渠道管理 | `channel_mgmt` | 渠道单 | 渠道名称、合作类型、引流数量 |
| 产品配置 | `product` | 产品单 | 产品名称、利率区间、期限范围 |
| 提前还款 | `early_settle` | 提前还款单 | 关联合同、剩余本金、在途结清款、实收结清款、实退余款、撤销状态 |
| 罚息管理 | `overdue_penalty` | 罚息单 | 关联合同、逾期本金、罚息天数 |
| 黑名单管理 | `blacklist` | 黑名单 | 人员姓名、身份证号、列入原因 |
| 报表统计 | `report` | 报表 | 报表名称、统计周期、放款总额 |
| 内审稽核 | `internal_audit` | 审计单 | 审计范围、审计日期、抽样笔数 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 每个模块仍保留独立`backend/app/services/<模块>.py`；纯前端保留
  `frontend/src/domain/<模块>.ts`，用于承载各模块的业务规则。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 提前结清撤销办理

针对「提前还款直接标已结清、撤销后普通期次无法恢复」的缺口，新增一条完整流转
（领域规则集中在 `backend/app/services/settle_flow.py`，专用路由在
`backend/app/routers/settle.py`）：

1. **提交提前结清**：覆盖范围内未实还期次锁为「处理中（结清锁定）」，期款暂不可收；
   已确认入账的期次保持「已实还」与原收款凭据不变。在途结清款只挂还款待办，
   银行回单未到前不登记、不确认实收。
2. **撤销办理**（提前还款单动作或 `POST /api/settle/early-settles/{id}/revoke`）：
   被锁期次恢复「待还款」，在途结清款转为「撤销待银行确认」，撤销结果落还款待办，
   待办注明下一张可办理期款的可收款日期。
3. **普通期款先收**（`POST /api/settle/installments/{id}/receive`）：撤销后银行允许
   正常期款先收，回单关联普通期次；处理中、已实还、重复回单都会被拦截，同一回单只记一次。
4. **迟到结清款分流**（`POST /api/settle/early-settles/{id}/late-receipt`）：银行收到
   迟到结清款时，仅冲抵已到期且待还款的期次本金，未用于本金的部分原路退回，
   退款凭据关联提前结清单；在途结清款与普通期次不会对同一笔本金确认两次实收。
5. **经办核对与对账**：`GET /api/settle/installments/{id}/collectability` 回答本期能否缴、
   尾款及余款怎么查；`GET /api/settle/contracts/{合同号}/reconciliation` 逐笔对账，
   含「无重复实收」「回单收支平衡」两个恒等校验。

试办剧本（四期各 500 元、前两期已实还、第三期当日到期）可直接运行：

```bash
cd backend
.venv/bin/python -m pytest tests/test_settle_revoke.py -v   # 规则级自动化测试
.venv/bin/python -I scripts/demo_settle_revoke.py           # 起服务后的 HTTP 端到端剧本
```
