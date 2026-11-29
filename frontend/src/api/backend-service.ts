import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type { ActionResult, EntryRow, OverviewResult, PageResult } from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}?${query}`)
  if (!response.ok) throw new Error('业务数据读取失败')
  return await response.json()
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function runAction(
  key: string,
  id: number,
  action: string,
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action }),
  })
  return await response.json()
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}/export?${query}`)
  if (!response.ok) throw new Error('业务数据导出失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${key}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}

// ---- 提前结清撤销办理专用接口 ----

export type SettleActionResult = {
  ok: boolean
  message: string
  entry?: EntryRow | null
  [key: string]: unknown
}

async function settlePost(path: string, body: Record<string, unknown>): Promise<SettleActionResult> {
  const response = await request(`/api/settle${path}`, {
    method: 'POST',
    body: JSON.stringify(body),
  })
  return await response.json()
}

async function settleGet(path: string): Promise<Record<string, unknown>> {
  const response = await request(`/api/settle${path}`)
  if (!response.ok) throw new Error('撤销办理数据读取失败')
  return await response.json()
}

export function buildDemoContract(operator = '客户经理A'): Promise<SettleActionResult> {
  return settlePost('/demo-contract', { operator })
}

export function revokeSettlement(
  id: number,
  operator: string,
  reason: string,
): Promise<SettleActionResult> {
  return settlePost(`/early-settles/${id}/revoke`, { operator, reason })
}

export function receiveInstallment(
  repaymentId: number,
  receiptNo: string,
  operator: string,
): Promise<SettleActionResult> {
  return settlePost(`/installments/${repaymentId}/receive`, { receipt_no: receiptNo, operator })
}

export function receiveLateSettlement(
  settleId: number,
  receiptNo: string,
  operator: string,
): Promise<SettleActionResult> {
  return settlePost(`/early-settles/${settleId}/late-receipt`, { receipt_no: receiptNo, operator })
}

export function fetchCollectability(repaymentId: number): Promise<Record<string, unknown>> {
  return settleGet(`/installments/${repaymentId}/collectability`)
}

export function fetchReconciliation(contractNo: string): Promise<Record<string, unknown>> {
  return settleGet(`/contracts/${encodeURIComponent(contractNo)}/reconciliation`)
}
