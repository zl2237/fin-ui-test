<template>
  <el-dialog v-model="visible" title="AI 生成用例" width="640px" :close-on-click-modal="false" @closed="onClosed">
    <el-tabs v-model="tab">
      <!-- 发起生成 -->
      <el-tab-pane label="发起生成" name="create">
    <!-- 模型配置（项目级）：唯一服务对象就是 AI 生成，收进弹窗不再设独立页面。
         未配置时自动展开；已配置时收起，点「模型配置」可再展开修改 -->
    <div class="cfg-head">
      <el-tag v-if="llmChecked && hasLlm" type="success" size="small" effect="plain">
        {{ cfg.model_name || '已配置' }}
      </el-tag>
      <el-tag v-else-if="llmChecked" type="warning" size="small" effect="plain">未配置模型</el-tag>
      <el-button link type="primary" size="small" @click="cfgOpen = !cfgOpen">
        {{ cfgOpen ? '收起配置' : '模型配置' }}
      </el-button>
    </div>
    <el-collapse-transition>
      <div v-show="cfgOpen" class="cfg-panel">
        <el-alert type="info" :closable="false" class="mb12"
                  title="browser-use Agent 需要大模型驱动。Key 仅保存到平台数据库，接口回显一律脱敏。" />
        <el-form v-loading="cfgLoading" label-position="top" class="cfg-form">
          <el-form-item label="服务商">
            <el-select v-model="cfg.provider" style="width: 100%">
              <el-option label="DeepSeek" value="deepseek" />
              <el-option label="OpenAI 兼容端点" value="openai_compatible" />
            </el-select>
          </el-form-item>
          <el-form-item label="模型名">
            <el-input v-model="cfg.model_name" placeholder="deepseek-chat / deepseek-reasoner" />
          </el-form-item>
          <el-form-item label="API 地址">
            <el-input v-model="cfg.base_url" placeholder="https://api.deepseek.com/v1" />
          </el-form-item>
          <el-form-item label="API Key">
            <el-input v-model="cfg.api_key" type="password" show-password
                      :placeholder="keyMasked ? `已保存（${keyMasked}），重新输入可更换` : 'sk-...'" />
          </el-form-item>
          <el-form-item label="启用">
            <el-switch v-model="cfg.enabled" />
          </el-form-item>
          <el-button type="primary" :loading="cfgSaving" @click="saveCfg">保存配置</el-button>
        </el-form>
      </div>
    </el-collapse-transition>

    <!-- 模式切换：探索 = AI 操控浏览器自主探索；转化 = 本地 codegen 录制脚本交 AI 转化 -->
    <el-radio-group v-if="llmChecked" v-model="form.mode" class="mode-switch">
      <el-radio-button value="codegen">脚本转化（推荐）</el-radio-button>
      <el-radio-button value="explore">AI 探索</el-radio-button>
    </el-radio-group>

    <template v-if="llmChecked && form.mode === 'codegen'">
      <div class="codegen-steps">
        <div class="codegen-step">
          <span class="step-no">1</span>
          <div class="step-body">
            <div class="step-title">本地录制操作脚本</div>
            <div class="cmd-line">
              <code>{{ codegenCmd }}</code>
              <el-button link type="primary" size="small" @click="copyCmd">复制</el-button>
            </div>
            <div class="step-hint">本机需已安装 playwright；录制时正常登录，关闭窗口自动保存脚本文件。</div>
          </div>
        </div>
        <div class="codegen-step">
          <span class="step-no">2</span>
          <div class="step-body">
            <div class="step-title">上传或粘贴脚本，AI 转化为平台用例</div>
            <el-upload drag :auto-upload="false" :show-file-list="false" accept=".py"
                       @change="onScriptFile">
              <div class="upload-hint">拖拽 .py 文件到此处，或<em>点击选择</em>；也可直接在下方粘贴</div>
            </el-upload>
            <el-input v-model="form.script" type="textarea" :rows="6" class="script-input"
                      placeholder="粘贴 playwright codegen 录制的脚本全文（async def 形态）" />
            <div class="step-hint">密码会在上传时自动脱敏；登录步骤转化时自动剔除（执行时注入登录态）。</div>
          </div>
        </div>
      </div>
      <el-form label-position="top">
        <el-form-item label="执行环境" required>
          <el-select v-model="form.env_id" placeholder="选择环境（用于划分页面域 + 转化后自动试跑）" style="width: 100%">
            <el-option v-for="e in envs" :key="e.id" :label="e.name" :value="e.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="用例名（可选，缺省由 AI 命名）">
          <el-input v-model="form.case_name" maxlength="200" placeholder="如：订单费用编辑流程" />
        </el-form-item>
        <el-alert type="info" :closable="false">
          <template #title>
            脚本是真实发生过的操作，AI 只做格式转化（语义化定位 + 数据驱动拆分）。转化成功后立即自动试跑一次，生成记录页可直接看结果。
          </template>
        </el-alert>
      </el-form>
    </template>

    <el-form v-else-if="llmChecked" label-position="top">
      <el-form-item label="测试任务（自然语言）" required>
        <el-input v-model="form.task" type="textarea" :rows="4" maxlength="2000" show-word-limit
                  placeholder="例：测试登录功能：用正确账号登录，验证跳转到工作台首页并截图" />
      </el-form-item>
      <el-form-item label="探索入口环境" required>
        <el-select v-model="form.env_id" placeholder="选择环境（取其 base_url 作为首页）" style="width: 100%">
          <el-option v-for="e in envs" :key="e.id" :label="e.name" :value="e.id" />
        </el-select>
      </el-form-item>
      <el-form-item label="用例名（可选，缺省由 AI 命名）">
        <el-input v-model="form.case_name" maxlength="200" placeholder="如：登录功能冒烟" />
      </el-form-item>
      <el-alert type="info" :closable="false">
        <template #title>
          AI 将真实操控浏览器探索后生成草稿用例（含元素库与数据集），人工转正前不可执行；每次生成消耗少量 token。
        </template>
      </el-alert>
    </el-form>

    <!-- 生成进行中/结果态 -->
    <div v-if="record">
      <el-descriptions :column="2" border size="small" class="mb12">
        <el-descriptions-item label="状态">
          <el-tag :type="statusTagType(record.status)">{{ statusText(record.status) }}</el-tag>
        </el-descriptions-item>
        <el-descriptions-item label="耗时">{{ record.duration_s ? `${record.duration_s}s` : '—' }}</el-descriptions-item>
      </el-descriptions>
      <el-alert v-if="record.status === 'failed'" type="error" :closable="false">
        <template #title>生成失败：{{ record.error || '未知错误' }}</template>
      </el-alert>
      <el-alert v-if="record.status === 'success'" type="success" :closable="false" class="mb12">
        <template #title>
          已生成草稿用例「{{ record.case_name }}」（{{ record.result?.steps?.length || 0 }} 步，含元素库与数据集）{{ record.mode === 'codegen' ? '，已自动试跑一次，可在「执行记录」查看结果' : '' }}
        </template>
      </el-alert>
      <el-input v-if="record.status === 'success'" type="textarea" :rows="6" readonly :model-value="stepsPreview" />
    </div>
      </el-tab-pane>

      <!-- 生成记录：弹窗关闭/接口下发的任务也能跟踪、取消、转正 -->
      <el-tab-pane name="records">
        <template #label>
          生成记录
          <el-badge v-if="aiRunningCount" :value="aiRunningCount" type="warning" class="rec-badge" />
        </template>
        <div class="rec-head">
          <span v-if="aiRunningCount" class="rec-running">
            <el-icon class="is-loading"><Loading /></el-icon>
            {{ aiRunningCount }} 个任务进行中（每 5 秒自动刷新）
          </span>
          <el-radio-group v-model="modeFilter" size="small" class="rec-filter">
            <el-radio-button value="all">全部</el-radio-button>
            <el-radio-button value="codegen">脚本转化</el-radio-button>
            <el-radio-button value="explore">AI 探索</el-radio-button>
          </el-radio-group>
          <el-button link size="small" @click="loadRecords">刷新</el-button>
        </div>
        <!-- max-height 必须走 prop：CSS max-height 会截断 el-table 且内部滚动区不重算，
             展开行内容超出可视高度后永远滚不到（见 trace 滚动兜底） -->
        <el-table :data="filteredRecords" size="small" class="rec-table" max-height="380" empty-text="暂无生成记录">
          <el-table-column type="expand">
            <template #default="{ row }">
              <div class="trace">
                <template v-if="traceSteps(row).length">
                  <div v-for="(s, i) in traceSteps(row)" :key="i"
                       class="trace-step" :class="{ fail: !s.ok }">
                    <span class="trace-no">{{ s.step ?? i + 1 }}</span>
                    <span class="trace-ok" :class="s.ok ? 'ok' : 'bad'">{{ s.ok ? '✓' : '✗' }}</span>
                    <span class="trace-goal">{{ s.goal || '（无目标描述）' }}</span>
                    <span v-if="s.action" class="trace-act">{{ s.action }}</span>
                    <EllipsisTip v-if="s.error" class="trace-err" :text="s.error" :max-lines="2" />
                  </div>
                </template>
                <div v-else class="rec-hint">
                  {{ row.status === 'running' ? '任务进行中，完成后可查看逐步轨迹' : '该记录无轨迹（脚本转化模式或早期任务）' }}
                </div>
              </div>
            </template>
          </el-table-column>
          <el-table-column label="时间" width="88">
            <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
          </el-table-column>
          <el-table-column label="任务 / 用例" min-width="150">
            <template #default="{ row }">
              <el-link v-if="row.case_id" type="primary"
                       @click="openCase(row.case_id)">{{ row.case_name }}</el-link>
              <EllipsisTip v-else :text="row.task" :max-lines="1" />
            </template>
          </el-table-column>
          <el-table-column label="模式" width="84">
            <template #default="{ row }">
              <el-tag size="small" effect="plain" :type="row.mode === 'codegen' ? 'primary' : 'info'">
                {{ row.mode === 'codegen' ? '脚本转化' : 'AI 探索' }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="状态" width="96">
            <template #default="{ row }">
              <el-tag :type="statusTagType(row.status)" size="small" effect="plain">{{ statusText(row.status) }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="步骤/耗时" width="90">
            <template #default="{ row }">
              {{ row.steps_used != null ? `${row.steps_used} 步` : '' }}
              {{ row.duration_s != null ? `/${row.duration_s}s` : '' }}
              <span v-if="row.steps_used == null && row.duration_s == null">—</span>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="96" align="center">
            <template #default="{ row }">
              <el-button v-if="row.status === 'running'" link type="danger" size="small" @click="onCancelAi(row)">取消</el-button>
              <el-tag v-else-if="row.status === 'success' && row.case_id && row.case_confirmed"
                      type="success" size="small" effect="plain">已转正</el-tag>
              <el-button v-else-if="row.status === 'success' && row.case_id"
                         link type="primary" size="small" @click="onConfirmAi(row)">转正</el-button>
              <EllipsisTip v-else-if="row.status === 'failed'" :text="row.error || '探索失败'" :max-lines="1" />
              <span v-else-if="row.status === 'cancelled'" class="rec-hint">已取消</span>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>
    </el-tabs>

    <template #footer>
      <el-button @click="visible = false">关闭</el-button>
      <el-button v-if="tab === 'create' && !record" type="primary" :loading="submitting" :disabled="!hasLlm || !canSubmit" @click="submit">
        {{ form.mode === 'codegen' ? '开始转化' : '开始生成' }}
      </el-button>
      <el-button v-if="tab === 'create' && record?.status === 'success'" type="warning" :disabled="confirmed" @click="confirmCase">
        {{ confirmed ? '已转正' : '转正该用例' }}
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Loading } from '@element-plus/icons-vue'
import { aiGenerationApi, envApi, llmConfigApi, type AiGeneration, type Environment } from '@/api'
import { useAppStore } from '@/stores'
import { formatTime } from '@/utils/format'
import { copyText } from '@/utils/clipboard'
import EllipsisTip from '@/components/EllipsisTip.vue'

const emit = defineEmits<{ (e: 'generated', caseId: number): void }>()
const visible = defineModel<boolean>({ default: false })
const store = useAppStore()
const router = useRouter()

const tab = ref<'create' | 'records'>('create')
const llmChecked = ref(false)
const hasLlm = ref(false)
const envs = ref<Environment[]>([])
const form = ref({
  mode: 'codegen' as 'explore' | 'codegen',
  task: '',
  script: '',
  env_id: undefined as number | undefined,
  case_name: '',
})
const submitting = ref(false)
const record = ref<AiGeneration | null>(null)
const confirmed = ref(false)
let pollTimer: ReturnType<typeof setTimeout> | null = null

// 提交前置校验：codegen 必须有脚本，explore 必须有任务描述（与后端校验同口径的前端防线）
const canSubmit = computed(() =>
  form.value.mode === 'codegen' ? !!form.value.script.trim() : !!form.value.task.trim(),
)

// ===== codegen 录制命令模板（按选中环境实时刷新） =====
const codegenCmd = ref('')
async function loadCodegenCmd() {
  const envId = form.value.env_id
  if (!envId) { codegenCmd.value = ''; return }
  try {
    codegenCmd.value = (await aiGenerationApi.codegenCommand(envId)).message
  } catch {
    codegenCmd.value = 'playwright codegen --target python -o recorded.py <环境地址>'
  }
}
watch(() => form.value.env_id, () => { if (form.value.mode === 'codegen') void loadCodegenCmd() })

async function copyCmd() {
  // 线上以 http://IP 访问时 navigator.clipboard 不存在，走带降级的统一复制入口
  await copyText(codegenCmd.value, '已复制录制命令')
}

/** 上传 .py 文件读入粘贴框（不真正上传：脚本随创建请求一并提交） */
function onScriptFile(uploadFile: { raw?: File }) {
  const raw = uploadFile.raw
  if (!raw) return
  const reader = new FileReader()
  reader.onload = () => { form.value.script = String(reader.result || '') }
  reader.readAsText(raw)
}

// ===== 模型配置（收进弹窗的项目级配置） =====
const cfgOpen = ref(false)
const cfgLoading = ref(false)
const cfgSaving = ref(false)
const keyMasked = ref('')
const cfg = reactive({
  provider: 'deepseek',
  model_name: 'deepseek-chat',
  base_url: 'https://api.deepseek.com/v1',
  api_key: '',
  enabled: true,
})

async function loadCfg() {
  const pid = store.currentProjectId
  if (!pid) return
  cfgLoading.value = true
  try {
    const saved = await llmConfigApi.get(pid)
    if (saved) {
      cfg.provider = saved.provider
      cfg.model_name = saved.model_name
      cfg.base_url = saved.base_url
      cfg.enabled = saved.enabled
      keyMasked.value = saved.api_key_masked || ''
    } else {
      keyMasked.value = ''
    }
  } catch (e: any) {
    ElMessage.error(e.message || '模型配置加载失败')
  } finally {
    cfgLoading.value = false
  }
}

async function saveCfg() {
  const pid = store.currentProjectId
  if (!pid) return
  if (!cfg.api_key.trim() && !keyMasked.value) {
    ElMessage.warning('请填写 API Key')
    return
  }
  cfgSaving.value = true
  try {
    const saved = await llmConfigApi.save(pid, {
      project_id: pid,
      provider: cfg.provider,
      model_name: cfg.model_name.trim() || 'deepseek-chat',
      base_url: cfg.base_url.trim() || 'https://api.deepseek.com/v1',
      // 未重新输入 key 时提交掩码占位会被后端拒绝；这里按「重置 Key」语义提交（保存即覆盖）
      api_key: cfg.api_key.trim() || `${keyMasked.value}`,
      enabled: cfg.enabled,
    })
    keyMasked.value = saved.api_key_masked || ''
    cfg.api_key = ''
    hasLlm.value = !!saved.enabled
    ElMessage.success('已保存')
    cfgOpen.value = false
  } catch (e: any) {
    ElMessage.error(e.message || '保存失败')
  } finally {
    cfgSaving.value = false
  }
}

watch(visible, (v) => {
  if (!v) return
  record.value = null
  confirmed.value = false
  tab.value = 'create'
  void loadBase()
  void loadRecords()
})

// ===== 生成记录：进度跟踪 + 取消 + 转正 + 模式筛选 =====
const aiRecords = ref<AiGeneration[]>([])
const modeFilter = ref<'all' | 'explore' | 'codegen'>('all')
const filteredRecords = computed(() =>
  modeFilter.value === 'all' ? aiRecords.value : aiRecords.value.filter(r => (r.mode || 'explore') === modeFilter.value),
)
const aiRunningCount = computed(() => aiRecords.value.filter(r => r.status === 'running').length)
let recTimer: ReturnType<typeof setInterval> | null = null

async function loadRecords() {
  const pid = store.currentProjectId
  if (!pid) return
  try {
    aiRecords.value = await aiGenerationApi.list(pid)
  } catch {
    // 记录加载失败不打断弹窗主流程
  } finally {
    if (recTimer) { clearInterval(recTimer); recTimer = null }
    if (aiRecords.value.some(r => r.status === 'running')) {
      recTimer = setInterval(loadRecords, 5000)  // 有探索进行中时 5s 轮询
    }
  }
}

async function onCancelAi(row: AiGeneration) {
  try {
    await ElMessageBox.confirm(
      '确定终止这次浏览器探索吗？正在消耗的 token 会立即停止，草稿不会生成。',
      '终止 AI 探索',
      { confirmButtonText: '终止', cancelButtonText: '继续探索', type: 'warning' },
    )
  } catch {
    return
  }
  try {
    const res = await aiGenerationApi.cancel(row.id)
    ElMessage.success(res.message)
    loadRecords()
  } catch (e: any) {
    ElMessage.warning(e.message || '取消失败')
  }
}

async function onConfirmAi(row: AiGeneration) {
  try {
    const res = await aiGenerationApi.confirm(row.id)
    row.case_confirmed = true  // 本地即时反馈，不等下一次轮询
    ElMessage.success(res.message)
    emit('generated', res.case_id)  // 让用例列表刷新
    loadRecords()
  } catch (e: any) {
    // 状态不同步时的兜底：后端判已转正 → 本地按钮态同步，提示而非报错
    if (String(e?.message || '').includes('已转正')) {
      row.case_confirmed = true
      ElMessage.info('该用例已转正')
    } else {
      ElMessage.warning(e.message || '转正失败')
    }
  }
}

function openCase(caseId: number) {
  visible.value = false
  router.push(`/cases/designer/${caseId}`)
}

/** 探索轨迹 → 展示行：每步（成功/失败、目标、动作、错误）；失败记录也能逐步回放定位 */
function traceSteps(row: AiGeneration) {
  const steps = row.trace_json?.steps ?? []
  return steps.map((s, i) => {
    const results = s.results ?? []
    const ok = results.length > 0 && results.every((r) => r.success !== false)
    const firstErr = results.find((r) => r.error)?.error ?? null
    const acts = (s.actions ?? []).map((a) => {
      try {
        const obj = JSON.parse(a) as Record<string, unknown>
        return Object.keys(obj)[0] ?? ''
      } catch {
        return a.slice(0, 30)
      }
    }).filter(Boolean).join(' + ')
    return { step: s.step ?? i + 1, ok, goal: s.goal ?? '', action: acts, error: firstErr }
  })
}

function onClosed() {
  if (pollTimer) { clearTimeout(pollTimer); pollTimer = null }
  if (recTimer) { clearInterval(recTimer); recTimer = null }
}

async function loadBase() {
  const pid = store.currentProjectId
  if (!pid) return
  llmChecked.value = false
  try {
    const [saved, envList] = await Promise.all([
      llmConfigApi.get(pid),
      envApi.list(pid),
    ])
    hasLlm.value = !!(saved && saved.enabled)
    if (saved) {
      cfg.provider = saved.provider
      cfg.model_name = saved.model_name
      cfg.base_url = saved.base_url
      cfg.enabled = saved.enabled
      keyMasked.value = saved.api_key_masked || ''
    } else {
      keyMasked.value = ''
    }
    // 未配置：就地展开配置区，动线最短
    cfgOpen.value = !hasLlm.value
    envs.value = envList
    if (envList.length && form.value.env_id === undefined) {
      form.value.env_id = envList[0].id
    }
    void loadCodegenCmd()
  } catch (e: any) {
    ElMessage.error(e.message || '加载配置失败')
  } finally {
    llmChecked.value = true
  }
}

async function submit() {
  const pid = store.currentProjectId
  if (!pid || !form.value.env_id || !canSubmit.value) {
    ElMessage.warning(form.value.mode === 'codegen' ? '请粘贴脚本并选择环境' : '请填写任务并选择环境')
    return
  }
  submitting.value = true
  try {
    record.value = await aiGenerationApi.create(pid, {
      task: form.value.mode === 'codegen' ? `codegen 脚本转化：${form.value.case_name.trim() || '未命名流程'}` : form.value.task.trim(),
      env_id: form.value.env_id,
      case_name: form.value.case_name.trim() || undefined,
      mode: form.value.mode,
      script: form.value.mode === 'codegen' ? form.value.script.trim() : undefined,
    })
    record.value.mode = form.value.mode
    poll()
  } catch (e: any) {
    ElMessage.error(e.message || '发起失败')
  } finally {
    submitting.value = false
  }
}

function poll() {
  if (pollTimer) clearTimeout(pollTimer)
  pollTimer = setTimeout(async () => {
    if (!record.value || !visible.value) return
    try {
      record.value = await aiGenerationApi.get(record.value.id)
      // 转正态以后端为准（用例列表/别处转正后，footer 按钮同步置灰）
      if (record.value.case_confirmed) confirmed.value = true
      if (record.value.status === 'running') poll()
    } catch {
      poll()
    }
  }, 2500)
}

async function confirmCase() {
  if (!record.value) return
  try {
    await aiGenerationApi.confirm(record.value.id)
    confirmed.value = true
    ElMessage.success('已转正，可在用例列表查看')
    emit('generated', record.value.case_id as number)
  } catch (e: any) {
    // 状态不同步时的兜底：后端判已转正 → 本地按钮置灰，提示而非报错
    if (String(e?.message || '').includes('已转正')) {
      confirmed.value = true
      ElMessage.info('该用例已转正')
    } else {
      ElMessage.error(e.message || '转正失败')
    }
  }
}

const stepsPreview = computed(() => {
  const steps = record.value?.result?.steps || []
  return steps
    .map((s, i) => `${i + 1}. [${s.action}] ${s.description}${s.data_field ? `（数据字段: ${s.data_field}）` : ''}`)
    .join('\n') || '（无步骤）'
})

function statusTagType(s: string) {
  return s === 'success' ? 'success' : s === 'failed' ? 'danger' : 'warning'
}
function statusText(s: string, mode?: string) {
  if (s === 'success') return '生成成功'
  if (s === 'failed') return '生成失败'
  if (s === 'cancelled') return '已取消'
  return mode === 'codegen' ? 'AI 转化中…' : 'AI 探索中…'
}
</script>

<style scoped>
.mb12 { margin-bottom: 12px; }
.mode-switch { margin-bottom: 12px; }
/* codegen 引导步骤：编号 + 内容两栏 */
.codegen-steps { display: flex; flex-direction: column; gap: 12px; margin-bottom: 16px; }
.codegen-step { display: flex; gap: 8px; }
.step-no {
  flex: none; width: 20px; height: 20px; border-radius: 50%;
  display: inline-flex; align-items: center; justify-content: center;
  background: var(--el-color-primary); color: #fff;
  font-size: var(--fs-xs, 12px); font-weight: 600;
}
.step-body { flex: 1; min-width: 0; }
.step-title { font-size: var(--fs-sm, 13px); font-weight: 600; margin-bottom: 6px; }
.step-hint { font-size: var(--fs-xs, 12px); color: var(--app-text-secondary, #909399); margin-top: 4px; }
.cmd-line {
  display: flex; align-items: center; gap: 8px;
  padding: 6px 10px; border-radius: var(--app-radius-md, 8px);
  background: var(--app-bg, #f5f7fa);
}
.cmd-line code { flex: 1; font-size: var(--fs-xs, 12px); word-break: break-all; }
.upload-hint { font-size: var(--fs-xs, 12px); color: var(--app-text-secondary, #909399); padding: 12px 0; }
.upload-hint em { color: var(--el-color-primary); font-style: normal; }
.script-input { margin-top: 8px; }
.rec-filter { margin-left: auto; margin-right: 8px; }
.cfg-head {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 8px;
  margin-bottom: 8px;
}
.cfg-panel {
  border: 1px solid var(--app-border);
  border-radius: var(--app-radius-md, 8px);
  padding: 12px 16px 16px;
  margin-bottom: 12px;
}
.cfg-form { max-width: 100%; }
.rec-badge { margin-left: 4px; vertical-align: middle; }
.rec-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 8px;
}
.rec-running {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: var(--fs-xs, 12px);
  color: var(--app-warning, #e6a23c);
}
.rec-hint { font-size: var(--fs-xs, 12px); color: var(--app-text-secondary, #909399); }
/* 探索轨迹展开区：超高内容内部滚动兜底（主滚动在表格 body，双保险防长轨迹撑破弹窗） */
.trace { padding: 4px 8px; max-height: 320px; overflow-y: auto; }
.trace-step {
  display: flex;
  align-items: baseline;
  gap: 8px;
  padding: 3px 0;
  font-size: var(--fs-xs, 12px);
  line-height: 1.5;
}
.trace-step.fail .trace-goal { color: var(--app-danger, #f56c6c); }
.trace-no { min-width: 26px; text-align: right; color: var(--app-text-secondary, #909399); font-variant-numeric: tabular-nums; }
.trace-ok { font-weight: 600; }
.trace-ok.ok { color: var(--app-success, #67c23a); }
.trace-ok.bad { color: var(--app-danger, #f56c6c); }
.trace-goal { flex: 1; color: var(--app-text); }
.trace-act { color: var(--app-text-secondary, #909399); }
.trace-err { max-width: 200px; color: var(--app-danger, #f56c6c); }
</style>
