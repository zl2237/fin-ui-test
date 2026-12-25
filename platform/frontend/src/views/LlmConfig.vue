<template>
  <div class="page">
    <el-card>
      <template #header>
        <div class="card-header">
          <span>AI 用例生成 · LLM 配置（项目级）</span>
        </div>
      </template>
      <el-alert type="info" :closable="false" class="mb12"
                title="browser-use Agent 需要大模型驱动。Key 仅保存到平台数据库，接口回显一律脱敏。" />

      <el-form v-loading="loading" label-position="top" style="max-width: 560px">
        <el-form-item label="服务商">
          <el-select v-model="form.provider" style="width: 100%">
            <el-option label="DeepSeek" value="deepseek" />
            <el-option label="OpenAI 兼容端点" value="openai_compatible" />
          </el-select>
        </el-form-item>
        <el-form-item label="模型名">
          <el-input v-model="form.model_name" placeholder="deepseek-chat / deepseek-reasoner" />
        </el-form-item>
        <el-form-item label="API 地址">
          <el-input v-model="form.base_url" placeholder="https://api.deepseek.com/v1" />
        </el-form-item>
        <el-form-item label="API Key">
          <el-input v-model="form.api_key" type="password" show-password
                    :placeholder="keyMasked ? `已保存（${keyMasked}），重新输入可更换` : 'sk-...'" />
        </el-form-item>
        <el-form-item label="启用">
          <el-switch v-model="form.enabled" />
        </el-form-item>
        <el-form-item>
          <el-button type="primary" :loading="saving" @click="save">保存</el-button>
        </el-form-item>
      </el-form>
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { llmConfigApi } from '@/api'
import { useAppStore } from '@/stores'

const store = useAppStore()
const loading = ref(false)
const saving = ref(false)
const keyMasked = ref('')
const form = ref({ provider: 'deepseek', model_name: 'deepseek-chat', base_url: 'https://api.deepseek.com/v1', api_key: '', enabled: true })

async function load() {
  const pid = store.currentProjectId
  if (!pid) return
  loading.value = true
  try {
    const cfg = await llmConfigApi.get(pid)
    if (cfg) {
      form.value.provider = cfg.provider
      form.value.model_name = cfg.model_name
      form.value.base_url = cfg.base_url
      form.value.enabled = cfg.enabled
      keyMasked.value = cfg.api_key_masked || ''
    } else {
      keyMasked.value = ''
    }
  } catch (e: any) {
    ElMessage.error(e.message || '加载失败')
  } finally {
    loading.value = false
  }
}

async function save() {
  const pid = store.currentProjectId
  if (!pid) return
  if (!form.value.api_key.trim() && !keyMasked.value) {
    ElMessage.warning('请填写 API Key')
    return
  }
  saving.value = true
  try {
    const saved = await llmConfigApi.save(pid, {
      project_id: pid,
      provider: form.value.provider,
      model_name: form.value.model_name.trim() || 'deepseek-chat',
      base_url: form.value.base_url.trim() || 'https://api.deepseek.com/v1',
      // 未重新输入 key 时后端要求必填——置占位会被拒绝，因此必须真实输入；
      // 这里以「重置 Key」语义提交（保存即覆盖）
      api_key: form.value.api_key.trim() || `${keyMasked.value}`,
      enabled: form.value.enabled,
    })
    keyMasked.value = saved.api_key_masked || ''
    form.value.api_key = ''
    ElMessage.success('已保存')
  } catch (e: any) {
    ElMessage.error(e.message || '保存失败')
  } finally {
    saving.value = false
  }
}

watch(() => store.currentProjectId, () => load())
onMounted(load)
</script>

<style scoped>
.page { padding: 16px; }
.card-header { font-weight: 600; }
.mb12 { margin-bottom: 12px; }
</style>
