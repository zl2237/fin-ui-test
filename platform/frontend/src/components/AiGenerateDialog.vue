<template>
  <el-dialog v-model="visible" title="AI 生成用例" width="640px" :close-on-click-modal="false" @closed="onClosed">
    <!-- 未配置 LLM：引导先去配置 -->
    <el-alert v-if="llmChecked && !hasLlm" type="warning" :closable="false" class="mb12">
      <template #title>
        本项目尚未配置 LLM（AI 探索需要大模型驱动）
        <el-button type="primary" link @click="goLlmConfig">去配置</el-button>
      </template>
    </el-alert>

    <el-form v-else label-position="top">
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
          已生成草稿用例「{{ record.case_name }}」（{{ record.result?.steps?.length || 0 }} 步，含元素库与数据集）
        </template>
      </el-alert>
      <el-input v-if="record.status === 'success'" type="textarea" :rows="6" readonly :model-value="stepsPreview" />
    </div>

    <template #footer>
      <el-button @click="visible = false">关闭</el-button>
      <el-button v-if="!record" type="primary" :loading="submitting" :disabled="!hasLlm" @click="submit">开始生成</el-button>
      <el-button v-if="record?.status === 'success'" type="warning" :disabled="confirmed" @click="confirmCase">
        {{ confirmed ? '已转正' : '转正该用例' }}
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { aiGenerationApi, envApi, llmConfigApi, type AiGeneration, type Environment } from '@/api'
import { useAppStore } from '@/stores'

const emit = defineEmits<{ (e: 'generated', caseId: number): void }>()
const visible = defineModel<boolean>({ default: false })
const store = useAppStore()
const router = useRouter()

const llmChecked = ref(false)
const hasLlm = ref(false)
const envs = ref<Environment[]>([])
const form = ref({ task: '', env_id: undefined as number | undefined, case_name: '' })
const submitting = ref(false)
const record = ref<AiGeneration | null>(null)
const confirmed = ref(false)
let pollTimer: ReturnType<typeof setTimeout> | null = null

watch(visible, (v) => {
  if (!v) return
  record.value = null
  confirmed.value = false
  void loadBase()
})

async function loadBase() {
  const pid = store.currentProjectId
  if (!pid) return
  llmChecked.value = false
  try {
    const [cfg, envList] = await Promise.all([
      llmConfigApi.get(pid),
      envApi.list(pid),
    ])
    hasLlm.value = !!(cfg && cfg.enabled)
    envs.value = envList
    if (envList.length && form.value.env_id === undefined) {
      form.value.env_id = envList[0].id
    }
  } catch (e: any) {
    ElMessage.error(e.message || '加载配置失败')
  } finally {
    llmChecked.value = true
  }
}

async function submit() {
  const pid = store.currentProjectId
  if (!pid || !form.value.task.trim() || !form.value.env_id) {
    ElMessage.warning('请填写任务并选择环境')
    return
  }
  submitting.value = true
  try {
    record.value = await aiGenerationApi.create(pid, {
      task: form.value.task.trim(),
      env_id: form.value.env_id,
      case_name: form.value.case_name.trim() || undefined,
    })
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
    ElMessage.error(e.message || '转正失败')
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
function statusText(s: string) {
  return s === 'success' ? '生成成功' : s === 'failed' ? '生成失败' : 'AI 探索中…'
}

function goLlmConfig() {
  visible.value = false
  router.push('/llm-config')
}

function onClosed() {
  if (pollTimer) { clearTimeout(pollTimer); pollTimer = null }
}
</script>

<style scoped>
.mb12 { margin-bottom: 12px; }
</style>
