/** 「一键执行」的两个轻入口——首页「快速执行」、报告页「重新执行」——共用的分流逻辑。
 *
 *  UI 平台的执行接口缺省即「全部绑定数据集 × 全部 sheet」展开（与 fin-api-test 的
 *  「单次执行必须显式指定数据集」不同，这里没有 400 问题），分流的价值在跳转目标：
 *  只产出一条记录 → 直达报告；多条（多套数据/多 sheet）→ 到该用例的执行记录里看结果。
 *  用例列表页有自己的数据集确认面板与轮询反馈，不走这里。
 */
import type { RouteLocationRaw } from 'vue-router'
import { caseApi } from '@/api'

export interface QuickRunResult {
  /** single = 单条记录（直达报告）；datasets = 多条记录（到执行记录看结果） */
  kind: 'single' | 'datasets'
  recordIds: number[]
  /** 仅 single：本次执行的记录 id，可直达报告 */
  reportId: number | null
}

export async function quickRun(caseId: number): Promise<QuickRunResult> {
  const records = await caseApi.execute(caseId)
  const single = records.length === 1
  return {
    kind: single ? 'single' : 'datasets',
    recordIds: records.map((r) => r.id),
    reportId: single ? records[0].id : null,
  }
}

/** 执行提交成功后的提示文案 */
export function quickRunMessage(result: QuickRunResult): string {
  if (result.kind === 'single') return '已开始执行，正在跳转报告'
  const n = result.recordIds.length
  return n > 1 ? `已开始执行（${n} 条记录并行），正在跳转执行记录` : '已开始执行，正在跳转执行记录'
}

/** 执行提交成功后的跳转目标：单条到报告，多条到该用例的执行记录 */
export function quickRunLocation(caseId: number, result: QuickRunResult): RouteLocationRaw {
  if (result.kind === 'single' && result.reportId !== null) return `/reports/${result.reportId}`
  return { path: '/executions', query: { case_id: String(caseId) } }
}
