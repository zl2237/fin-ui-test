/**
 * 执行轮询深模块：单点管理「执行是异步资源，轮询到终态并反馈 UI」的全部机制——
 * 定时器注册表、卸载清理、间隔/上限策略、favicon 三态、结果提示。
 *
 * 此前 5 份实现（CaseList runCase/pollOne、CaseDesigner onRun、ReportDetail
 * schedulePollIfRunning、Execution startAutoRefresh）各自维护定时器数组与
 * 魔法数（2s/3s、150/300），节奏与超时策略漂移且无法单点治理。
 *
 * 接口（窄）：
 * - runWithFeedback：单用例完整体验（执行→进度消息→轮询→三态 favicon→结果提示）
 * - pollUntilDone：纯轮询到终态（批量/数据驱动的 Promise.all 汇总用）
 * - refreshWhileRunning：running 态自刷新循环（列表/详情页）；fetcher 返回 false
 *   即停（抛错不算停，连续失败到上限才停）；返回 stop() 供主动终止
 */
import { onUnmounted } from 'vue'
import { ElMessage } from 'element-plus'
import { caseApi, execApi, planApi, type ExecutionRecord, type ExecutionSummary, type SheetSelectionIn } from '@/api'
import { useFaviconStatus } from '@/composables/useFaviconStatus'

export interface ExecRecordLike {
  id: number
  status: string
  summary?: ExecutionSummary
}

export interface PollOptions {
  /** 轮询间隔（ms），缺省 2000 */
  interval?: number
  /** 最大轮询次数，缺省 300（2s 间隔约 10 分钟） */
  maxPolls?: number
  /** 自刷新连续失败几次后停（refreshWhileRunning），缺省 5 */
  maxFailures?: number
}

export function useExecutionRunner() {
  const favicon = useFaviconStatus()
  const timers: ReturnType<typeof setTimeout>[] = []
  const track = (t: ReturnType<typeof setTimeout>) => {
    timers.push(t)
    return t
  }
  const clearAll = () => {
    timers.forEach(clearTimeout)
    timers.length = 0
  }
  // 组件卸载统一清理：调用方不必再各自维护 pollTimers 数组
  onUnmounted(clearAll)

  /**
   * 轮询执行记录直到终态或达上限。超限不抛错——resolve 最后一次记录
   * （status 仍为 running），由调用方按「超时」语义处理。
   */
  function pollUntilDone(execId: number, opts: PollOptions = {}): Promise<ExecRecordLike> {
    const interval = opts.interval ?? 2000
    const maxPolls = opts.maxPolls ?? 300
    return new Promise((resolve, reject) => {
      let count = 0
      const poll = async () => {
        count++
        try {
          const cur: ExecRecordLike = await execApi.get(execId, true)
          if (cur.status === 'running' && count < maxPolls) {
            track(setTimeout(poll, interval))
          } else {
            resolve(cur)
          }
        } catch (e) {
          reject(e)
        }
      }
      track(setTimeout(poll, interval))
    })
  }

  /**
   * 单用例执行完整反馈：execute → 进度消息（不自动关）→ 逐条轮询 → favicon 三态
   * + 结果提示。execute 返回「选中/绑定数据集 × sheet」展开的全部记录，逐条
   * 轮询到终态后按记录数聚合提示（单条保留步骤级 n/m 明细，多条按记录级 n/m 聚合）。
   * 返回最终记录数组（超时项 status 为 running）；execute 失败或轮询网络错误在
   * 关闭进度消息、复位 favicon 后原样抛出。
   * 环境严格绑定：执行环境=用例绑定环境，此处不再接收 envId。
   * datasetId：临时换数据集（该数据集全部 sheet 各一条）；+rowIndex 单发指定 sheet；
   * sheetSelection：按「哪几个数据集的哪几个 sheet」多选圈定（执行弹窗）；
   * 三者全缺省 = 用例全部 bound 数据集全 sheet 展开。
   */
  async function runWithFeedback(
    caseId: number,
    opts: PollOptions & {
      runningMsg?: string
      datasetId?: number
      rowIndex?: number
      sheetSelection?: SheetSelectionIn[]
    } = {},
  ): Promise<ExecRecordLike[]> {
    const started: ExecutionRecord[] = await caseApi.execute(caseId, {
      datasetId: opts.datasetId,
      rowIndex: opts.rowIndex,
      sheetSelection: opts.sheetSelection,
    })
    favicon.running()
    const msg = ElMessage({ message: opts.runningMsg ?? '执行中...', type: 'info', duration: 0 })
    try {
      const finals = await Promise.all(started.map((r) => pollUntilDone(r.id, opts)))
      msg.close()
      const passed = finals.filter((r) => r.status === 'success').length
      const running = finals.filter((r) => r.status === 'running').length
      if (finals.length === 1) {
        const cur = finals[0]
        if (cur.status === 'success') {
          favicon.success()
          ElMessage.success(`执行通过：${cur.summary?.passed ?? 0}/${cur.summary?.total ?? 0}`)
        } else if (cur.status === 'running') {
          favicon.reset()
          ElMessage.warning('执行超时，请到执行记录查看结果')
        } else {
          favicon.failed()
          // 登录失败/环境异常等执行级错误直接带原因，用户无需进报告页排查
          const reason = cur.summary?.error ? `（${cur.summary.error}）` : ''
          ElMessage.warning(`执行失败：${cur.summary?.failed ?? 0} 项未通过${reason}`)
        }
      } else if (running > 0) {
        favicon.reset()
        ElMessage.warning(`执行超时：${passed}/${finals.length} 通过，其余请到执行记录查看`)
      } else if (passed === finals.length) {
        favicon.success()
        ElMessage.success(`执行通过：${passed}/${finals.length}`)
      } else {
        favicon.failed()
        ElMessage.warning(`执行完成：${passed}/${finals.length} 通过，${finals.length - passed} 未通过`)
      }
      return finals
    } catch (e) {
      msg.close()
      favicon.reset()
      throw e
    }
  }

  /**
   * 方案一键执行完整反馈：execute → 批量轮询（execApi.list 按 plan_id 一页取回，
   * 不逐条轮询防成员多时定时器泛滥）→ 聚合提示 n/m 通过。
   * 本次运行按「基线 id」圈定：id ≥ execute 返回的最小 id——旧轮次 id 更小被排除，
   * 执行中陆续创建的成员行（id 恒大于基线）自动纳入。
   * 返回本次全部记录终态（超时含 running）；execute 失败（预检 400）原样抛出。
   */
  async function runPlanWithFeedback(
    planId: number,
    name: string,
    opts: PollOptions = {},
  ): Promise<ExecRecordLike[]> {
    const started: ExecutionRecord[] = await planApi.execute(planId)
    favicon.running()
    const msg = ElMessage({ message: `方案「${name}」执行中...`, type: 'info', duration: 0 })
    const baseline = Math.min(...started.map((r) => r.id))
    const interval = opts.interval ?? 2000
    const maxPolls = opts.maxPolls ?? 300
    try {
      let polls = 0
      for (;;) {
        // eslint-disable-next-line no-await-in-loop -- 轮询本身就是顺序重试
        await new Promise<void>((r) => track(setTimeout(r, interval)))
        polls++
        const page = await execApi.list({ plan_id: planId, limit: 500, sort_by: 'id', order: 'desc' })
        const cur = page.items.filter((r) => r.id >= baseline)
        const running = cur.filter((r) => r.status === 'running').length
        if (running === 0 || polls >= maxPolls) {
          msg.close()
          const passed = cur.filter((r) => r.status === 'success').length
          if (running > 0) {
            favicon.reset()
            ElMessage.warning('执行超时，请到执行记录查看结果')
          } else if (passed === cur.length) {
            favicon.success()
            ElMessage.success(`方案「${name}」执行通过：${passed}/${cur.length}`)
          } else {
            favicon.failed()
            ElMessage.warning(`方案「${name}」执行完成：${passed}/${cur.length} 通过，${cur.length - passed} 未通过`)
          }
          return cur
        }
      }
    } catch (e) {
      msg.close()
      favicon.reset()
      throw e
    }
  }

  /**
   * running 态自刷新循环：每隔 interval 执行一次 fetcher；fetcher 返回 false 即停。
   * 返回 stop()。「还要不要继续」由调用方的 fetcher 决定（应基于 isExecutionActive）。
   *
   * fetcher 抛错不算停：服务重启的那几秒接口会连不上，一次失败就停的话，页面会一直
   * 停在「执行中」，再也刷不到重启之后的终态。失败的那一拍保留已有数据，
   * 下一拍再试；连续失败到 maxFailures（缺省 5 次）才停，之后靠用户手动刷新。
   */
  function refreshWhileRunning(fetcher: () => Promise<boolean>, opts: PollOptions = {}): () => void {
    let stopped = false
    let timer: ReturnType<typeof setTimeout> | null = null
    let failures = 0
    const tick = async () => {
      if (stopped) return
      let still = false
      try {
        still = await fetcher()
        failures = 0
      } catch {
        failures += 1
        still = failures < (opts.maxFailures ?? 5)
      }
      if (!stopped && still) timer = track(setTimeout(tick, opts.interval ?? 3000))
    }
    timer = track(setTimeout(tick, opts.interval ?? 3000))
    return () => {
      stopped = true
      if (timer) clearTimeout(timer)
    }
  }

  return { runWithFeedback, runPlanWithFeedback, pollUntilDone, refreshWhileRunning, clearAllPolls: clearAll }
}
