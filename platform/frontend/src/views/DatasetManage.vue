<template>
  <div class="page">
    <div class="page-head">
      <div class="head-left">
        <span class="page-title">数据集</span>
      </div>
      <div class="head-right">
        <span class="head-tip">每个数据集是一个工作簿，行=具名 sheet；执行面板可选 sheet，缺省取第 1 个。多场景 = 复制后改值</span>
      </div>
    </div>

    <!-- 左用例分组树 + 右该用例数据集（用例维度，数据集互相隔离） -->
    <div v-loading="loading" class="group-layout">
      <aside class="group-side">
        <template v-for="row in sideRows" :key="row.kind === 'group' ? `g${row.id}` : `c${row.id}`">
          <!-- 分组节点：折叠/展开组内用例 -->
          <div
            v-if="row.kind === 'group'"
            class="side-node"
            :style="{ paddingLeft: 10 + row.depth * 14 + 'px' }"
            @click="toggleGroup(row.id)"
          >
            <el-icon v-if="groupHasContent(row.id)" class="expand-icon" :class="{ expanded: isExpanded(row.id) }"><CaretRight /></el-icon>
            <span v-else class="expand-spacer" />
            <EllipsisTip class="side-name" :text="row.name" />
            <span class="side-cnt">{{ groupDatasetCount(row.id) }}</span>
          </div>
          <!-- 用例节点：选中查看其数据集 -->
          <div
            v-else
            class="side-node"
            :class="{ on: currentCase?.id === row.id }"
            :style="{ paddingLeft: 10 + row.depth * 14 + 'px' }"
            @click="selectCaseById(row.id)"
          >
            <span class="expand-spacer" />
            <el-icon class="case-icon"><Document /></el-icon>
            <EllipsisTip class="side-name" :text="row.name" />
            <span class="side-cnt">{{ caseDatasetCount(row.id) }}</span>
          </div>
        </template>
        <EmptyState v-if="!loading && !cases.length" description="当前项目暂无用例" :image-size="60" />
      </aside>

      <div class="group-main">
        <div v-if="loadError" class="app-load-error">
          <el-icon><WarningFilled /></el-icon>
          <span>{{ loadError }}</span>
          <el-button size="small" @click="load()">重试</el-button>
        </div>

        <EmptyState v-else-if="!loading && !currentCase" description="选择左侧用例查看其数据集" />

        <template v-else-if="currentCase">
          <!-- 该用例的数据集切换条（chip 可拖拽排序，顺序按用户记忆） -->
          <div class="ds-bar">
            <div
              v-for="d in orderedCaseDatasets"
              :key="d.id"
              class="ds-chip"
              :class="{
                on: current?.id === d.id,
                dragging: dragId === d.id,
                'drop-before': overId === d.id && overPos === 'before',
                'drop-after': overId === d.id && overPos === 'after',
              }"
              draggable="true"
              @click="select(d)"
              @dragstart="onDragStart(d, $event)"
              @dragover.prevent="onDragOver(d, $event)"
              @drop.prevent="onDrop(d)"
              @dragend="resetDrag"
            >
              <span class="ds-name">{{ d.name }}</span>
              <span v-if="d.bound" class="ds-bound">使用中</span>
              <span class="ds-cnt">{{ d.rows.length }} sheet</span>
            </div>
            <el-button size="small" class="ds-add" :icon="Plus" @click="createDataset()">新建数据集</el-button>
          </div>

          <EmptyState
            v-if="!caseDatasets.length"
            description="该用例暂无数据集。点「新建数据集」建立一套 sheet 数据"
          />

          <template v-else-if="current">
            <div class="main-head">
              <span class="main-title">{{ current.name }}</span>
              <span class="row-count">{{ current.rows.length }} 个 sheet · {{ current.bound ? '已绑定（缺省执行含全部 sheet）' : '未绑定' }}</span>
              <div class="main-actions">
                <el-button v-if="!current.bound" size="small" type="success" plain
                           @click="bindDataset(current)">加入绑定</el-button>
                <el-button v-else size="small" plain @click="bindDataset(current)">取消绑定</el-button>
                <el-tooltip content="每个 sheet 行一个 worksheet（说明|字段|值），往右加列即可多套录入" placement="top">
                  <el-button size="small" type="primary" plain @click="openExportExcel">导出 Excel</el-button>
                </el-tooltip>
                <el-dropdown trigger="click" @command="onMoreAction">
                  <el-button size="small">
                    更多<el-icon class="more-arrow"><ArrowDown /></el-icon>
                  </el-button>
                  <template #dropdown>
                    <el-dropdown-menu>
                      <el-dropdown-item command="import">导入 Excel</el-dropdown-item>
                      <el-dropdown-item command="batch-import">批量导入（粘贴）</el-dropdown-item>
                      <el-dropdown-item command="copy">复制数据集</el-dropdown-item>
                      <el-dropdown-item command="rename">改名</el-dropdown-item>
                      <el-dropdown-item command="delete" divided>
                        <span class="danger-item">删除</span>
                      </el-dropdown-item>
                    </el-dropdown-menu>
                  </template>
                </el-dropdown>
              </div>
            </div>

            <DatasetSheetsEditor
              :dataset-id="current.id"
              :rows="current.rows"
              class="ds-editor"
              @saved="onRowsSaved"
            />
          </template>
        </template>
      </div>
    </div>

    <!-- 批量导入：粘贴一批数据（Excel 复制/CSV/单列）→ 每行一个 sheet -->
    <ImportSheetsDialog
      v-model:visible="importVisible"
      :dataset-id="current?.id ?? null"
      :existing-rows="current?.rows ?? []"
      @imported="onRowsSaved"
    />

    <!-- 导出 Excel：可自选导出字段（全不勾 = 全部平铺字段） -->
    <el-dialog v-model="exportVisible" title="导出 Excel" width="420px" align-center :close-on-click-modal="false">
      <div class="excel-tip">每个 sheet 行一个 worksheet（字段 | 值 | 说明）。勾选要导出的字段（全不勾 = 全部）：</div>
      <el-checkbox-group v-model="exportFields">
        <el-checkbox v-for="f in exportFieldOptions" :key="f" :value="f">{{ f }}</el-checkbox>
      </el-checkbox-group>
      <template #footer>
        <el-button @click="exportVisible = false">取消</el-button>
        <el-button type="primary" :loading="exportLoading" @click="onExportExcel">
          {{ exportFields.length ? '导出' : '全部导出' }}
        </el-button>
      </template>
    </el-dialog>

    <!-- 导入 Excel：每个数据列生成一个数据集并自动绑定 -->
    <input
      ref="excelInput"
      class="excel-input"
      type="file"
      accept=".xlsx"
      @change="onImportExcel"
    >
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { ArrowDown, CaretRight, Document, Plus, WarningFilled } from '@element-plus/icons-vue'
import { caseApi, caseGroupApi, datasetApi, type CaseGroup, type DataSetManage, type TestCase } from '@/api'
import { useGroupTree, type GroupTreeNode } from '@/composables/useGroupTree'
import { useAppStore } from '@/stores'
import EllipsisTip from '@/components/EllipsisTip.vue'
import EmptyState from '@/components/EmptyState.vue'
import DatasetSheetsEditor from '@/components/DatasetSheetsEditor.vue'
import ImportSheetsDialog from '@/components/ImportSheetsDialog.vue'

/**
 * 数据集管理页（数据集编辑的唯一入口，参考 API 测试平台同名页）：左用例分组树（带数据集计数）
 * → 右该用例数据集切换条（使用中标记）→ sheet 编辑（DatasetSheetsEditor）。
 * 用例列表只做绑定切换，编辑都在本页；上次访问记忆（按项目）。
 */
const store = useAppStore()
const cases = ref<TestCase[]>([])
const groups = ref<CaseGroup[]>([])
const datasets = ref<DataSetManage[]>([])
const currentCase = ref<TestCase | null>(null)
const currentId = ref<number | null>(null)
const loading = ref(false)
const loadError = ref('')
const importVisible = ref(false) // 批量导入弹窗（作用于当前数据集）

const caseDatasets = computed(() => datasets.value.filter((d) => d.case_id === currentCase.value?.id))
const current = computed(() => caseDatasets.value.find((d) => d.id === currentId.value)
  || caseDatasets.value[0] || null)

// ----- 数据集条拖拽排序（用户级记忆：按 用户|项目|用例 存展示顺序，与 LAST_KEY 同走 localStorage） -----
const ORDER_KEY = 'fin_ui_ds_order'
const savedDsOrder = ref<number[]>([]) // 原始记忆 id 序列（含已删除也无妨，匹配不上自然沉底）
const dragId = ref<number | null>(null)
const overId = ref<number | null>(null)
const overPos = ref<'before' | 'after'>('before')

function dsOrderStorageKey(): string {
  return `${store.user?.username ?? ''}|${store.currentProjectId}|${currentCase.value?.id ?? ''}`
}

function readDsOrder() {
  savedDsOrder.value = []
  try {
    const raw = JSON.parse(localStorage.getItem(ORDER_KEY) || '{}')
    const ids = raw?.[dsOrderStorageKey()]
    if (Array.isArray(ids)) savedDsOrder.value = ids.filter((id) => typeof id === 'number')
  } catch { /* 损坏数据忽略，按默认序展示 */ }
}

function writeDsOrder() {
  try {
    const raw = JSON.parse(localStorage.getItem(ORDER_KEY) || '{}')
    raw[dsOrderStorageKey()] = savedDsOrder.value
    localStorage.setItem(ORDER_KEY, JSON.stringify(raw))
  } catch { /* 存储失败忽略 */ }
}

/** 展示顺序 = 记忆序在前，未记忆（新建）的按后端返回序稳定续尾 */
const orderedCaseDatasets = computed(() => {
  const rank = new Map(savedDsOrder.value.map((id, i) => [id, i]))
  return [...caseDatasets.value].sort((a, b) => (rank.get(a.id) ?? Infinity) - (rank.get(b.id) ?? Infinity))
})

watch(() => currentCase.value?.id, readDsOrder, { immediate: true })

function onDragStart(d: DataSetManage, e: DragEvent) {
  if (!e.dataTransfer) return
  dragId.value = d.id
  e.dataTransfer.effectAllowed = 'move'
  e.dataTransfer.setData('text/plain', String(d.id)) // Firefox 必需：无 payload 不启动拖拽
}

/** 悬停定位：按鼠标在目标 chip 左/右半侧决定插前/插后 */
function onDragOver(d: DataSetManage, e: DragEvent) {
  if (dragId.value === null || d.id === dragId.value) return
  overId.value = d.id
  const rect = (e.currentTarget as HTMLElement).getBoundingClientRect()
  overPos.value = e.clientX < rect.left + rect.width / 2 ? 'before' : 'after'
}

function onDrop(d: DataSetManage) {
  const from = dragId.value
  if (from === null || from === d.id) { resetDrag(); return }
  const ids = orderedCaseDatasets.value.map((x) => x.id).filter((id) => id !== from)
  const at = ids.indexOf(d.id)
  ids.splice(overPos.value === 'before' ? at : at + 1, 0, from)
  savedDsOrder.value = ids
  writeDsOrder()
  resetDrag()
}

function resetDrag() {
  dragId.value = null
  overId.value = null
}

// ===== 左侧用例分组树 =====
const UNGROUPED_ID = -1
const {
  tree: groupTree,
  isExpanded,
  toggleExpand: toggleGroup,
  expandedIds,
} = useGroupTree(groups, computed(() => store.currentProjectId), 'datasetManage')

function casesOfGroup(gid: number | null) {
  return cases.value.filter((c) => (c.group_id ?? null) === gid)
}

/** 分组可展开：有子分组或组内直接有用例 */
function groupHasContent(id: number) {
  if (id === UNGROUPED_ID) return casesOfGroup(null).length > 0
  return groups.value.some((g) => g.parent_id === id) || casesOfGroup(id).length > 0
}

/** 分组节点计数：组内直接用例 + 全部子孙分组用例的数据集合计 */
function groupDatasetCount(id: number) {
  const sum = (gid: number | null) =>
    casesOfGroup(gid).reduce((n, c) => n + caseDatasetCount(c.id), 0)
  if (id === UNGROUPED_ID) return sum(null)
  const ids: number[] = [id]
  for (let i = 0; i < ids.length; i++) {
    for (const g of groups.value) {
      if (g.parent_id === ids[i] && !ids.includes(g.id)) ids.push(g.id)
    }
  }
  return ids.reduce((n, gid) => n + sum(gid), 0)
}

function caseDatasetCount(caseId: number) {
  return datasets.value.filter((d) => d.case_id === caseId).length
}

interface SideRow { kind: 'group' | 'case'; id: number; name: string; depth: number }

const sideRows = computed<SideRow[]>(() => {
  const out: SideRow[] = []
  const walk = (nodes: GroupTreeNode[], depth: number) => {
    for (const n of nodes) {
      out.push({ kind: 'group', id: n.id, name: n.label, depth })
      if (isExpanded(n.id)) {
        casesOfGroup(n.id).forEach((c) => out.push({ kind: 'case', id: c.id, name: c.name, depth: depth + 1 }))
        walk(n.children, depth + 1)
      }
    }
  }
  walk(groupTree.value, 0)
  out.push({ kind: 'group', id: UNGROUPED_ID, name: '未分组', depth: 0 })
  if (isExpanded(UNGROUPED_ID)) {
    casesOfGroup(null).forEach((c) => out.push({ kind: 'case', id: c.id, name: c.name, depth: 1 }))
  }
  return out
})

// ----- 上次访问记忆（按 用户|项目 分槽，槽内再按用例嵌套）-----
// 结构演进：v1 顶层单槽（projectId 字段）→ v2 槽内扁平 {caseId, datasetId}
// → v3 槽内按用例嵌套 {caseId, cases: {caseId: {datasetId}}}。
// v3 动因（2026-10-29 与 API 平台同源同修）：v2 整槽只存一份数据集，切到别的
// 用例即被覆盖，切回时槽内 id 不属于本用例 → 回落列表首项（记忆丢失）。
const LAST_KEY = 'fin_ui_ds_last'
type CaseMem = { datasetId?: number }
type SlotMem = { caseId?: number; cases?: Record<string, CaseMem> }

function lastSlotKey(): string {
  return `${store.user?.username ?? ''}|${store.currentProjectId ?? ''}`
}
/** v2 扁平槽（整槽一份）折叠成 v3 按用例嵌套；v3 原样放行 */
function foldSlot(slot: unknown): SlotMem {
  if (!slot || typeof slot !== 'object') return {}
  const s = slot as Record<string, unknown>
  if (s.cases && typeof s.cases === 'object') return s as SlotMem
  if (typeof s.caseId !== 'number') return {}
  if (s.datasetId === undefined) return { caseId: s.caseId }
  return { caseId: s.caseId, cases: { [String(s.caseId)]: { datasetId: s.datasetId as number } } }
}
function readSlot(): SlotMem {
  try {
    const raw = JSON.parse(localStorage.getItem(LAST_KEY) || '{}')
    if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return {}
    // v1 顶层单槽迁移读取：仅当项目匹配时沿用
    if (raw.projectId !== undefined) {
      return raw.projectId === store.currentProjectId ? foldSlot(raw) : {}
    }
    return foldSlot(raw.slots?.[lastSlotKey()])
  } catch { return {} }
}
/** 某用例的上次访问数据集记忆，跨用例互不覆盖 */
function caseMemOf(caseId: number | null | undefined): CaseMem {
  if (!caseId) return {}
  const mem = readSlot().cases?.[String(caseId)]
  return mem && typeof mem === 'object' ? mem : {}
}
function writeLast() {
  try {
    const raw = JSON.parse(localStorage.getItem(LAST_KEY) || '{}')
    const slots = raw?.slots && typeof raw.slots === 'object' ? raw.slots : {}
    const prev = foldSlot(slots[lastSlotKey()])
    const cid = currentCase.value?.id
    const cases: Record<string, CaseMem> = { ...(prev.cases || {}) }
    if (cid !== undefined) {
      cases[String(cid)] = { datasetId: currentId.value ?? undefined }
    }
    slots[lastSlotKey()] = { caseId: cid, cases }
    localStorage.setItem(LAST_KEY, JSON.stringify({ slots }))
  } catch { /* 存储失败忽略 */ }
}

// ===== 加载 =====
async function load(keepCase = true) {
  if (!store.currentProjectId) return
  loading.value = true
  loadError.value = ''
  try {
    const [cs, gs, ds] = await Promise.all([
      caseApi.list(store.currentProjectId),
      caseGroupApi.list(store.currentProjectId).catch(() => [] as CaseGroup[]),
      datasetApi.list({ project_id: store.currentProjectId }),
    ])
    cases.value = cs
    groups.value = gs
    datasets.value = ds
    // 首次（无展开记忆）默认全展开（含未分组虚拟节点）
    if (localStorage.getItem(`fin_group_expand_datasetManage_${store.currentProjectId}`) === null) {
      expandedIds.value = [...gs.map((g) => g.id), UNGROUPED_ID]
    }
    if (keepCase && currentCase.value) {
      currentCase.value = cases.value.find((c) => c.id === currentCase.value!.id) || null
    }
    if (!currentCase.value && cases.value.length) {
      currentCase.value = cases.value.find((c) => c.id === readSlot().caseId) || cases.value[0]
    }
    if (currentCase.value && !caseDatasets.value.some((d) => d.id === currentId.value)) {
      // 该用例自己的上次访问数据集（按用例嵌套记忆，跨用例不串）
      const mem = caseMemOf(currentCase.value.id)
      currentId.value = caseDatasets.value.find((d) => d.id === mem.datasetId)?.id
        || caseDatasets.value[0]?.id || null
    }
    writeLast()
  } catch (e: any) {
    loadError.value = e.message || '加载失败'
  } finally {
    loading.value = false
  }
}

function selectCaseById(id: number) {
  const c = cases.value.find((x) => x.id === id)
  if (!c) return
  currentCase.value = c
  // 该用例自己的上次访问数据集（无记忆才回落列表首项）
  const mem = caseMemOf(c.id)
  currentId.value = caseDatasets.value.find((d) => d.id === mem.datasetId)?.id
    || caseDatasets.value[0]?.id || null
  writeLast()
}

function select(d: DataSetManage) {
  currentId.value = d.id
  writeLast()
}

// ===== 数据集级操作（本页是数据集编辑的唯一入口；用例列表只做绑定切换） =====
async function createDataset() {
  if (!currentCase.value) return
  let name: string
  try {
    const r = await ElMessageBox.prompt('新数据集名称', '新建数据集', {
      inputValue: `场景${caseDatasets.value.length + 1}`,
      inputPattern: /\S+/, inputErrorMessage: '名称不能为空',
    })
    name = r.value.trim()
  } catch { return }
  try {
    const ds = await datasetApi.create({ case_id: currentCase.value.id, name })
    ElMessage.success(`已创建「${ds.name}」`)
    currentId.value = ds.id
    await load()
    writeLast()
  } catch (e: any) {
    ElMessage.error(e.message || '创建失败')
  }
}

async function renameDataset() {
  if (!current.value) return
  try {
    const r = await ElMessageBox.prompt('数据集新名称', '改名', {
      inputValue: current.value.name, inputPattern: /\S+/, inputErrorMessage: '名称不能为空',
    })
    await datasetApi.update(current.value.id, { name: r.value.trim() })
    await load()
  } catch (e: any) {
    if (e !== 'cancel' && e?.message) ElMessage.error(e.message)
  }
}

async function copyDataset() {
  if (!current.value) return
  try {
    const ds = await datasetApi.copy(current.value.id)
    ElMessage.success(`已复制为「${ds.name}」`)
    currentId.value = ds.id
    await load()
    writeLast()
  } catch (e: any) {
    ElMessage.error(e.message || '复制失败')
  }
}

async function removeDataset() {
  if (!current.value) return
  try {
    await ElMessageBox.confirm(
      `确认删除数据集「${current.value.name}」（${current.value.rows.length} 个 sheet 一并删除）？`, '删除数据集',
      { type: 'warning' })
  } catch { return }
  try {
    await datasetApi.remove(current.value.id)
    ElMessage.success('已删除')
    currentId.value = null
    await load()
  } catch (e: any) {
    ElMessage.error(e.message || '删除失败（被绑定时先解绑）')
  }
}

/** 绑定切换（B3 多选）：目标数据集加入/移出用例 bound 集（setDatasetBinding 整组替换） */
async function bindDataset(ds: DataSetManage | null) {
  if (!currentCase.value || !ds) return
  try {
    const cur = currentCase.value.bound_dataset_ids || []
    const removing = cur.includes(ds.id)
    const next = removing ? cur.filter((id) => id !== ds.id) : [...cur, ds.id]
    const updated = await caseApi.setDatasetBinding(currentCase.value.id, next)
    currentCase.value.bound_dataset_ids = updated.bound_dataset_ids ?? next
    ElMessage.success(removing
      ? `已将「${ds.name}」移出绑定`
      : `已将「${ds.name}」加入绑定（缺省执行含其全部 sheet）`)
    await load()
  } catch (e: any) {
    ElMessage.error(e.message || '绑定失败')
  }
}

/** 行编辑保存完成：重载（行数徽标/计数） */
async function onRowsSaved() {
  await load()
}

// ===== Excel 导出 / 导入（每个数据列一套数据集；与 API 平台同款交互） =====
const exportVisible = ref(false)
const exportFields = ref<string[]>([])
const exportLoading = ref(false)
const excelInput = ref<HTMLInputElement | null>(null)
const importing = ref(false)

/** 当前数据集全部 sheet 的字段并集（排除 nodes；field_order 引导 + 余键续尾） */
const exportFieldOptions = computed(() => {
  const seen = new Set<string>()
  for (const r of current.value?.rows ?? []) {
    const data = r.data || {}
    for (const k of (r.field_order || [])) if (k in data && k !== 'nodes') seen.add(k)
    for (const k of Object.keys(data)) if (k !== 'nodes') seen.add(k)
  }
  return [...seen]
})

function openExportExcel() {
  if (!current.value) return
  exportFields.value = [...exportFieldOptions.value] // 每次打开默认全选
  exportVisible.value = true
}

async function onExportExcel() {
  if (!current.value) return
  exportLoading.value = true
  try {
    // 全选 = 缺省全量；部分勾选 = selected 按 sheet 名圈定该 sheet 拥有的字段
    const all = exportFieldOptions.value
    const picked = new Set(exportFields.value)
    let selected: Record<string, string[]> | undefined
    if (all.length && picked.size && picked.size !== all.length) {
      selected = {}
      for (const r of current.value.rows ?? []) {
        const fs = Object.keys(r.data || {}).filter((k) => k !== 'nodes' && picked.has(k))
        if (fs.length) selected[r.label] = fs
      }
      if (!Object.keys(selected).length) selected = undefined
    }
    const blob = await datasetApi.exportExcel(current.value.id, selected)
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = `${current.value.name}.xlsx`
    link.click()
    URL.revokeObjectURL(url)
    exportVisible.value = false
    ElMessage.success('已导出 Excel（往右加列即可多套录入）')
  } catch (e: any) {
    ElMessage.error(e.message || '导出失败')
  } finally {
    exportLoading.value = false
  }
}

function triggerImportExcel() {
  if (!currentCase.value) return
  excelInput.value?.click()
}

/** 「更多」下拉动作分发：低频操作收进菜单，主区只留绑定/导出两个主按钮 */
function onMoreAction(cmd: string) {
  if (cmd === 'import') triggerImportExcel()
  else if (cmd === 'batch-import') importVisible.value = true
  else if (cmd === 'copy') copyDataset()
  else if (cmd === 'rename') renameDataset()
  else if (cmd === 'delete') removeDataset()
}

async function onImportExcel(e: Event) {
  const input = e.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = '' // 允许重复选择同一文件
  if (!file || !currentCase.value) return
  importing.value = true
  try {
    const ds = await datasetApi.importExcel(currentCase.value.id, file)
    ElMessage.success(`已从「${file.name}」导入数据集「${ds.name}」并自动绑定`)
    currentId.value = ds.id
    await load()
    writeLast()
  } catch (e: any) {
    ElMessage.error(e.message || '导入失败')
  } finally {
    importing.value = false
  }
}

onMounted(load)
watch(() => store.currentProjectId, () => {
  currentCase.value = null
  currentId.value = null
  load(false)
})
</script>

<style scoped>
.head-tip {
  font-size: var(--fs-sm);
  color: var(--app-text-muted);
}
.case-icon {
  font-size: var(--fs-md);
  color: var(--app-text-faint);
}
.side-node.on .case-icon {
  color: var(--app-primary);
}
/* 数据集切换条：单行横向滚动 */
.ds-bar {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: nowrap;
  overflow-x: auto;
  margin-bottom: 12px;
}
.ds-bar .ds-chip,
.ds-bar .ds-add {
  flex-shrink: 0;
}
.ds-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 5px 12px;
  border: 1px solid var(--app-border);
  border-radius: var(--app-radius);
  background: var(--app-card);
  cursor: pointer;
  max-width: 280px;
  font-size: var(--fs-base);
  color: var(--app-text-muted);
}
.ds-chip:hover {
  border-color: var(--app-primary);
  background: var(--app-hover);
}
/* 拖拽排序反馈：被拖项半透明，插入位置以 2px 竖线指示 */
.ds-chip.dragging {
  opacity: 0.35;
}
.ds-chip.drop-before {
  box-shadow: -2px 0 0 0 var(--app-primary);
}
.ds-chip.drop-after {
  box-shadow: 2px 0 0 0 var(--app-primary);
}
.ds-chip.on {
  border-color: var(--app-primary);
  color: var(--app-primary);
  background: var(--app-active);
}
.ds-name {
  max-width: 180px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.ds-bound {
  font-size: var(--fs-xs);
  padding: 0 6px;
  border-radius: var(--app-radius-sm);
  background: var(--app-active);
  color: var(--app-primary);
}
.ds-chip.on .ds-bound {
  background: var(--app-primary);
  color: var(--app-text-inverse);
}
.ds-cnt {
  font-size: var(--fs-xs);
  font-family: var(--app-font-mono);
  font-variant-numeric: tabular-nums;
  color: var(--app-text-faint);
}
.ds-chip.on .ds-cnt {
  color: var(--app-primary);
}
.ds-add {
  border-style: dashed;
}
/* 隐藏的原生文件选择（点「导入 Excel」触发） */
.excel-input {
  display: none;
}
.excel-tip {
  font-size: var(--fs-sm);
  color: var(--app-text-muted);
  margin-bottom: 10px;
}
.main-head {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 10px;
}
.main-title {
  font-size: var(--fs-md);
  font-weight: 600;
}
.row-count {
  font-size: var(--fs-sm);
  font-family: var(--app-font-mono);
  font-variant-numeric: tabular-nums;
  color: var(--app-text-faint);
}
.main-actions {
  margin-left: auto;
  display: flex;
  gap: 4px;
}
.more-arrow { margin-left: 4px; font-size: 12px; }
.danger-item { color: var(--el-color-danger); }
/* 高度链闭环：.page 定高（全站列表页同款）→ group-layout/group-main 限高，
   行编辑区在自身内部滚动（DatasetSheetsEditor 自带 flex:1 + overflow），
   顶部数据集切换条与 main-head 常驻不随行滚动滚走 */
</style>
