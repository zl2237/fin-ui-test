<template>
  <el-dialog
    :model-value="visible"
    :title="title"
    width="420px"
    align-center
    :close-on-click-modal="false"
    @update:model-value="(v: boolean) => emit('update:visible', v)"
  >
    <div class="field-tip">基础列（序号 / 步骤名称 / 方法 / 路径 / 状态码 / 耗时 / 状态）恒在导出，勾选补充要素：</div>
    <el-checkbox-group v-model="picked">
      <el-checkbox v-for="f in REPORT_EXPORT_FIELDS" :key="f.key" :value="f.key">{{ f.label }}</el-checkbox>
    </el-checkbox-group>
    <template #footer>
      <el-button @click="emit('update:visible', false)">取消</el-button>
      <el-button type="primary" :loading="loading" @click="onConfirm">
        {{ picked.length ? '导出' : '全量导出' }}
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { ref, watch } from 'vue'
import { REPORT_EXPORT_FIELDS, type ReportExportField } from '@/api'

/**
 * 报告导出要素自选弹窗（单条 CSV 与批量 Excel 共用）：勾选补充要素列，
 * 全不勾 = 全量导出（与后端 fields 缺省语义一致）。
 */
const props = defineProps<{
  visible: boolean
  title: string
  loading?: boolean
}>()

const emit = defineEmits<{
  (e: 'update:visible', v: boolean): void
  (e: 'confirm', fields: ReportExportField[] | undefined): void
}>()

const picked = ref<ReportExportField[]>([])

watch(() => props.visible, (v) => {
  if (v) picked.value = [...REPORT_EXPORT_FIELDS.map((f) => f.key)] // 每次打开重置为全选
})

function onConfirm() {
  emit('confirm', picked.value.length === REPORT_EXPORT_FIELDS.length ? undefined
    : picked.value.length ? [...picked.value] : undefined)
}
</script>

<style scoped>
.field-tip {
  font-size: var(--fs-sm);
  color: var(--app-text-muted);
  margin-bottom: 10px;
}
</style>
