<template>
  <div class="designer" v-loading="loading" element-loading-text="加载用例编排数据中...">
    <div v-if="loadError" class="app-load-error">
      <el-icon><WarningFilled /></el-icon>
      <span>{{ loadError }}</span>
      <el-button size="small" @click="initialLoad">重试</el-button>
    </div>
    <template v-else>
    <!-- 左侧组件面板：页面域树（编排改造——画布节点即页面域，动作在节点内编排；
         2026-11-04 与元素库左侧同款：page_scope 按 / 分层 + 展开记忆 + 元素行仅显示 key） -->
    <div class="api-panel">
      <div class="panel-title">
        <span class="title-text">页面域</span>
        <!-- 语义配置入口：与元素库页同一弹窗（树状全层级可设中文） -->
        <button type="button" class="panel-title-btn" title="配置页面域中文语义" @click="scopeLabelDialogVisible = true">
          <el-icon><EditPen /></el-icon>
        </button>
        <span class="panel-count">{{ scopeCount }} 域 · {{ uiElements.length }} 元素</span>
      </div>
      <div class="panel-search">
        <el-input v-model="scopeFilter" size="small" clearable placeholder="搜索页面域 / 元素">
          <template #prefix><el-icon><Search /></el-icon></template>
        </el-input>
      </div>
      <div class="api-list">
        <!-- v-if 数据就绪后挂载：default-expanded-keys 才能在建树时生效（与元素库页同法） -->
        <el-tree
          v-if="scopeTree.length"
          ref="scopeTreeRef"
          :data="scopeTree"
          node-key="path"
          :props="{ label: 'label', children: 'children' }"
          :default-expanded-keys="expandedScopePaths"
          :filter-node-method="filterScopeNode"
          :expand-on-click-node="false"
          @node-expand="onScopeNodeExpand"
          @node-collapse="onScopeNodeCollapse"
        >
          <template #default="{ data }">
            <span v-if="data.kind === 'scope'" class="tree-scope">
              <!-- 有中文只显中文（悬浮看英文全路径），无中文拿段名兜底，不再中英拼接 -->
              <span class="scope-name" :title="data.zh ? `${data.zh}（${data.scope}）` : data.scope">{{ data.zh || data.label }}</span>
              <span v-if="data.count" class="scope-count">{{ data.count }}</span>
              <button
                v-if="data.count"
                type="button"
                class="scope-add"
                :title="`添加「${data.zh || data.scope}」页面域节点到画布`"
                @click.stop="onAddUiNode(data)"
              >＋</button>
            </span>
            <!-- 元素行：仅显示 key（描述曾致面板高度膨胀），hover title 按需查看 -->
            <span
              v-else
              class="tree-element"
              :title="data.el.description ? `${data.el.element_key}（${data.el.description}）` : data.el.element_key"
            >{{ data.el.element_key }}</span>
          </template>
        </el-tree>
        <p v-else class="scope-empty">元素库为空：先在「元素库」页导入</p>
        <p class="ui-panel-tip">点 ＋ 将页面域添加为画布节点；节点内编排多个动作，动作只能操作本域元素。</p>
      </div>
    </div>

    <!-- 中央画布 -->
    <div class="canvas-wrap">
      <div class="canvas-toolbar">
        <div class="toolbar-left">
          <el-button link @click="onBack">
            <el-icon><ArrowLeft /></el-icon>返回列表
          </el-button>
          <el-input v-model="caseData.name" style="width: 260px" placeholder="用例名称" />
          <el-input v-model="caseData.description" style="width: 260px" placeholder="用例描述（可选）" />
        </div>
        <div class="toolbar-right">
          <span class="dirty-tip">{{ dirty ? '有未保存改动' : '已保存' }}</span>
          <!-- 执行环境=用例绑定属性（严格绑定）：只读展示，改绑在用例列表行内。
               原全局环境选择器与执行解耦后成误导（选了 A 环境实际跑绑定环境），已移除 -->
          <EnvBadge v-if="caseData.env_id" :name="caseData.env_name" :id="caseData.env_id" />
          <el-tag v-else size="small" type="danger" effect="plain">环境未绑定</el-tag>
          <!-- dirty 圆点提示：抽屉「应用配置」只写内存，此处按钮才是持久化（双层保存语义可视化） -->
          <el-button type="primary" :class="{ 'save-dirty': dirty }" :loading="saving" @click="onSave">
            保存用例<span v-if="dirty" class="dirty-dot" aria-hidden="true" /><DrawCheck v-if="justSaved" :size="13" class="save-check" />
          </el-button>
          <el-button type="success" :loading="running" @click="onRun">执行</el-button>
        </div>
      </div>
      <!-- 画布本体层：浮动工具条的定位基准（顶栏不参与，避免 top 偏移压住执行按钮） -->
      <div class="canvas-body">
        <DagCanvas
          ref="canvasRef"
          v-model:nodes="nodes"
          v-model:edges="edges"
          :config-summary="configSummary"
          @node-open="onNodeOpen"
          @nodes-pasted="onNodesPasted"
          @link-mode-change="onLinkModeChange"
        />
        <!-- 画布浮动工具条：自动布局/连线/拆分（44e6d3b 样式与逻辑已在，此处补录遗漏的 DOM） -->
        <div class="canvas-float-bar" role="toolbar" aria-label="画布工具">
          <el-tooltip content="自动布局：整理节点与连线走向" popper-class="app-tip" placement="left" :show-after="300">
            <button type="button" class="float-btn" aria-label="自动布局" @click="onAutoLayout">
              <el-icon><Grid /></el-icon>
            </button>
          </el-tooltip>
          <el-tooltip
            :content="linkMode ? linkHint : '连线模式：依次点击源节点和目标节点'"
            popper-class="app-tip"
            placement="left"
            :show-after="300"
          >
            <button
              type="button"
              :class="['float-btn', { active: linkMode }]"
              :aria-pressed="linkMode"
              aria-label="连线模式"
              @click="onToggleLinkMode"
            >
              <el-icon><Share /></el-icon>
            </button>
          </el-tooltip>
          <el-tooltip content="拆分选中节点为独立用例（子流程）" popper-class="app-tip" placement="left" :show-after="300">
            <button
              type="button"
              class="float-btn"
              :disabled="!caseData.id || splitScanning"
              aria-label="拆分选中节点"
              @click="onSplit"
            >
              <el-icon v-if="splitScanning" class="spin"><Loading /></el-icon>
              <el-icon v-else><Scissor /></el-icon>
            </button>
          </el-tooltip>
        </div>
        <div class="canvas-hint">
          提示：点左侧页面域的 ＋ 添加节点；单击选中、双击或 Enter 打开配置；Delete 删除选中节点；Ctrl+C/V 复制粘贴；Ctrl+S 保存用例；双击连线删除。
        </div>
      </div>
    </div>

    <!-- 节点配置抽屉（case-id/bound-dataset-ids 供 UI 动作值的 ${sheet.字段} 插入器取绑定数据集） -->
    <NodeConfigDrawer
      v-model:visible="drawerVisible"
      :config="currentConfig"
      :ref-groups="refGroups"
      :case-id="caseData.id || undefined"
      :bound-dataset-ids="caseData.bound_dataset_ids || []"
      @save="onConfigSave"
    />

    <!-- 页面域语义配置（与元素库页共用：树状全层级可设中文） -->
    <ScopeLabelDialog v-model:visible="scopeLabelDialogVisible" @saved="reloadScopeLabels" />

    <!-- 拆分确认弹窗：选中节点抽离 + 跨界变量清单 -->
    <el-dialog v-model="splitVisible" title="拆分用例" width="min(580px, 92vw)" align-center :close-on-click-modal="false">
      <div class="split-tip">
        将把选中的 {{ splitNodeIds.length }} 个节点抽离为新用例（复制其配置与内部连线），原用例保留其余节点；
        两侧之间的连线会被移除。
      </div>
      <div class="split-nodes">
        <el-tag v-for="id in splitNodeIds" :key="id" size="small" class="split-tag">{{ nodeLabel(id) }}</el-tag>
      </div>
      <template v-if="splitScan && (splitScan.outgoing.length || splitScan.incoming.length)">
        <el-alert
          type="warning"
          :closable="false"
          show-icon
          title="检测到跨界变量引用"
          description="以下变量在两侧用例间传递。拆分后配置原样保留，但两侧各自运行时需先执行提取方，另一侧才能取到值。"
        />
        <div class="split-vars">
          <div v-for="v in splitScan.outgoing" :key="'o-' + v.var + v.consumer" class="split-var-row">
            <el-tag size="small" type="warning">{{ nodeLabel(v.var) }}</el-tag>
            <span>该节点产出被留驻节点「{{ nodeLabel(v.consumer) }}」引用 → 拆分后原用例将取不到</span>
          </div>
          <div v-for="v in splitScan.incoming" :key="'i-' + v.var + v.consumer" class="split-var-row">
            <el-tag size="small" type="warning">{{ nodeLabel(v.var) }}</el-tag>
            <span>该节点（留驻侧）产出被抽离节点「{{ nodeLabel(v.consumer) }}」引用 → 拆分后新用例将取不到</span>
          </div>
        </div>
      </template>
      <el-alert
        v-else
        type="success"
        :closable="false"
        show-icon
        title="未检测到跨界变量引用，可安全拆分"
      />
      <el-form :model="splitForm" label-width="90px" style="margin-top: 14px">
        <el-form-item label="新用例名" required>
          <el-input v-model="splitForm.new_name" placeholder="如：付款段" maxlength="200" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="splitVisible = false">取消</el-button>
        <el-button type="primary" :loading="splitLoading" @click="confirmSplit">确认拆分</el-button>
      </template>
    </el-dialog>
    </template>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted, watch, nextTick } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { ArrowLeft, Grid, Share, Scissor, Loading, WarningFilled, Search, EditPen } from '@element-plus/icons-vue'
import DagCanvas from '@/components/DagCanvas.vue'
import DrawCheck from '@/components/DrawCheck.vue'
import EnvBadge from '@/components/EnvBadge.vue'
import NodeConfigDrawer from '@/components/NodeConfigDrawer.vue'
import ScopeLabelDialog from '@/components/ScopeLabelDialog.vue'
import { expandStorageKey } from '@/composables/useGroupTree'
import { useTransientFlag } from '@/composables/useTransientFlag'
import { caseApi, elementApi, scopeLabelApi, type TestCase, type NodeConfig, type UiParams, type UiStep, type UiElement, type SplitVar } from '@/api'
import { useAppStore } from '@/stores'
import { useTabStore } from '@/stores/tabs'
import { buildRefGroups, type RefGraphCtx } from '@/composables/useRefGroups'
import type { RefVarGroup } from '@/components/VarRefSelect.vue'
import { useExecutionRunner } from '@/composables/useExecutionRunner'

const route = useRoute()
const router = useRouter()
const store = useAppStore()
const tabStore = useTabStore()

// 执行轮询统一走 useExecutionRunner（定时器注册/卸载清理/超时策略单点管理）
const runner = useExecutionRunner()

const caseData = ref<TestCase>(emptyCase())
const nodes = ref<any[]>([])
const edges = ref<any[]>([])
const configs = ref<NodeConfig[]>([])

/** 节点配置摘要：断言/提取计数与执行后等待（画布接线卡徽标行渲染用）。
 *  纯渲染层只读派生，不写入 node.data，因此不会进入持久化 payload */
const configSummary = computed<Record<string, { assertions: number; extracts: number; waitMs: number }>>(() => {
  const map: Record<string, { assertions: number; extracts: number; waitMs: number }> = {}
  for (const c of configs.value) {
    map[c.node_id] = {
      assertions: c.assertions?.length ?? 0,
      extracts: c.post_extract?.length ?? 0,
      waitMs: c.wait_after_ms ?? 0,
    }
  }
  return map
})
const canvasRef = ref<any>(null)
const drawerVisible = ref(false)
const selectedNodeId = ref<string | null>(null)
const saving = ref(false)
const running = ref(false)
const dirty = ref(false)
/** 保存成功就地反馈：按钮内对勾按笔画绘制 1.5s（替代全局 toast，画布视线不被拉走） */
const { active: justSaved, trigger: pulseSaved } = useTransientFlag(1500)
const loading = ref(false)
// 页面级加载失败（接口/用例编排数据拉取失败）：内联错误块 + 重试，不让画布静默空壳
const loadError = ref('')

// ===== 左侧页面域树（编排改造：节点=页面域；与元素库左侧同款 / 分层树 + 展开记忆） =====
const uiElements = ref<UiElement[]>([])
const scopeLabels = ref<Record<string, string>>({})
const scopeFilter = ref('')
/** 已加载面板的项目号（幂等守卫）：同项目不重拉；冷加载竞速/切项目由 watch 补拉 */
let scopePanelProject: number | null = null

async function loadScopePanel() {
  if (!store.currentProjectId || scopePanelProject === store.currentProjectId) return
  try {
    const [els, labels] = await Promise.all([
      elementApi.list(store.currentProjectId),
      scopeLabelApi.getMap(store.currentProjectId),
    ])
    uiElements.value = els
    scopeLabels.value = labels
    scopePanelProject = store.currentProjectId
  } catch (e: any) {
    ElMessage.warning(`元素库加载失败：${e?.message || '请稍后重试'}（无法添加页面域节点）`)
  }
}

// 冷加载竞速兜底：直接刷新编排页时 MainLayout 的 loadProjects 未完成、
// currentProjectId 仍空，onMounted 首调静默早退——项目号到位后补拉；
// 会话中切项目同样重拉（元素按项目隔离）
watch(() => store.currentProjectId, () => { loadScopePanel() })

// ===== 页面域语义编辑（共享弹窗；保存后只刷语义 map，左树 computed 自动重算） =====
const scopeLabelDialogVisible = ref(false)
async function reloadScopeLabels() {
  if (!store.currentProjectId) return
  try {
    scopeLabels.value = await scopeLabelApi.getMap(store.currentProjectId)
  } catch {
    // 语义刷新失败不影响编排（树回退英文段名展示）
  }
}

/** 面板树节点：scope=按 / 分层的域节点（count=本域直属元素数），element=域下元素行（仅展示 key） */
interface ScopePanelNode {
  kind: 'scope' | 'element'
  path: string
  label: string
  scope?: string
  zh?: string
  count?: number
  el?: UiElement
  children?: ScopePanelNode[]
}

const scopeCount = computed(() => new Set(uiElements.value.map((e) => e.page_scope)).size)

/** 域树数据：元素按 page_scope 分组后按 / 段分层（同元素库页）；元素行挂在所属域下 */
const scopeTree = computed<ScopePanelNode[]>(() => {
  const byScope = new Map<string, UiElement[]>()
  for (const e of uiElements.value) {
    const arr = byScope.get(e.page_scope) || []
    arr.push(e)
    byScope.set(e.page_scope, arr)
  }
  const root: ScopePanelNode[] = []
  for (const scope of [...byScope.keys()].sort()) {
    const els = byScope.get(scope)!
    const segs = scope.split('/').filter(Boolean)
    let level = root
    let path = ''
    segs.forEach((seg, i) => {
      path = path ? `${path}/${seg}` : seg
      let node = level.find((n) => n.kind === 'scope' && n.path === path)
      if (!node) {
        node = { kind: 'scope', path, label: seg, scope: path, zh: scopeLabels.value[path], count: 0, children: [] }
        level.push(node)
      }
      if (i === segs.length - 1) {
        node.count = els.length
        node.children!.push(...els.map((el) => ({ kind: 'element' as const, path: `el-${el.id}`, label: el.element_key, el })))
      } else {
        level = node.children!
      }
    })
  }
  // 层内排序：域节点在前（按名），元素行按 key
  const sortRec = (ns: ScopePanelNode[]) => {
    ns.sort((a, b) => (a.kind === b.kind
      ? a.label.localeCompare(b.label)
      : a.kind === 'scope' ? -1 : 1))
    for (const n of ns) if (n.children?.length) sortRec(n.children)
  }
  sortRec(root)
  return root
})

// 树过滤：域节点按 中文名/scope 路径，元素行按 key/描述（祖先含命中子孙自动保留）
const scopeTreeRef = ref<any>(null)
function filterScopeNode(value: string, data: any): boolean {
  const kw = String(value || '').trim().toLowerCase()
  if (!kw) return true
  if (data.kind === 'scope') {
    return `${data.zh || ''} ${data.scope || ''}`.toLowerCase().includes(kw)
  }
  return `${data.el?.element_key || ''} ${data.el?.description || ''}`.toLowerCase().includes(kw)
}
watch(scopeFilter, (v) => scopeTreeRef.value?.filter?.(v))

// 展开记忆：与元素库页同约定（fin_group_expand_{scope}_{projectId}）；无记忆默认全收起
const SCOPE_EXPAND_SCOPE = 'caseDesigner'
const expandedScopePaths = ref<string[]>([])

function loadScopeExpandMemory() {
  try {
    const saved = localStorage.getItem(expandStorageKey(SCOPE_EXPAND_SCOPE, store.currentProjectId))
    expandedScopePaths.value = saved ? JSON.parse(saved) : []
  } catch {
    expandedScopePaths.value = []
  }
}

function persistScopeExpand() {
  if (!store.currentProjectId) return
  try {
    localStorage.setItem(
      expandStorageKey(SCOPE_EXPAND_SCOPE, store.currentProjectId),
      JSON.stringify(expandedScopePaths.value),
    )
  } catch {
    // 忽略写入失败
  }
}

function onScopeNodeExpand(data: ScopePanelNode) {
  if (!expandedScopePaths.value.includes(data.path)) {
    expandedScopePaths.value.push(data.path)
    persistScopeExpand()
  }
}

function onScopeNodeCollapse(data: ScopePanelNode) {
  const i = expandedScopePaths.value.indexOf(data.path)
  if (i >= 0) {
    expandedScopePaths.value.splice(i, 1)
    persistScopeExpand()
  }
}

watch(() => store.currentProjectId, loadScopeExpandMemory, { immediate: true })

async function initialLoad() {
  const id = Number(route.params.id)
  loading.value = !!id
  loadError.value = ''
  try {
    if (id) await loadCase(id)
  } catch (e: any) {
    loadError.value = e?.message || '加载用例编排数据失败'
  } finally {
    loading.value = false
  }
}
const linkMode = ref(false)
const linkSourceSelected = ref(false)

function emptyCase(): TestCase {
  return {
    id: 0,
    project_id: store.currentProjectId || 0,
    name: '',
    description: '',
    dag_config: { nodes: [], edges: [] },
    node_configs: [],
  }
}

const linkHint = computed(() => {
  if (!linkSourceSelected.value) return '连线模式：点击源节点'
  return '连线模式：点击目标节点'
})

const currentConfig = computed<NodeConfig>(() => {
  if (!selectedNodeId.value) {
    return { node_id: '', api_id: null, post_extract: [], assertions: [], wait_after_ms: 0 }
  }
  const found = configs.value.find((c) => c.node_id === selectedNodeId.value)
  if (found) return found
  // UI 节点兜底：画布节点 data 已携带 step_type/ui_action/scope，配置缺失时按其初始化（统一动作组形态）
  const nodeData = nodes.value.find((n) => n.id === selectedNodeId.value)?.data || {}
  const fresh: NodeConfig = {
    node_id: selectedNodeId.value,
    api_id: null,
    ...(nodeData.step_type === 'ui' ? {
      step_type: 'ui',
      ui_params: {
        ...(nodeData.scope ? { scope: nodeData.scope as string } : {}),
        steps: [{ action: (nodeData.ui_action && nodeData.ui_action !== 'steps' ? nodeData.ui_action : 'goto') as UiStep['action'] }],
      },
    } : {}),
    pre_process: [],
    post_extract: [],
    assertions: [],
    wait_after_ms: 0,
  }
  configs.value.push(fresh)
  return fresh
})

async function loadCase(id: number) {
  const c = await caseApi.get(id)
  caseData.value = c
  nodes.value = (c.dag_config?.nodes || []).map((n: any) => ({ ...n }))
  edges.value = (c.dag_config?.edges || []).map((e: any) => ({ ...e }))
  configs.value = (c.node_configs || []).map((nc: NodeConfig) => ({ ...nc }))
  // deep watch(nodes/edges) 是异步批处理：同步置 false 会被随后触发的回调翻回 true，
  // 导致「打开即脏」误弹未保存提示。须等 watch 回调跑完（nextTick 后）再复位（与 EnvEdit 同法）
  await nextTick()
  dirty.value = false
}

function onBack() {
  router.push('/cases')
}

// ===== 拆分（选中节点抽离成新用例：先扫描跨界变量 → 弹窗确认 → 执行）=====
const splitVisible = ref(false)
const splitScanning = ref(false)
const splitLoading = ref(false)
const splitNodeIds = ref<string[]>([])
const splitScan = ref<{ outgoing: SplitVar[]; incoming: SplitVar[] } | null>(null)
const splitForm = ref<{ new_name: string; new_group_id: number | null }>({ new_name: '', new_group_id: null })

// 节点 id → 显示名（画布节点存了接口名）
function nodeLabel(id: string): string {
  const n = nodes.value.find((x) => x.id === id)
  return n?.data?.label || n?.label || id
}

// ===== 引用选择器数据源：产出 = 本节点/上游节点的提取名（数据集面已裁撤，UI 步骤值走 ${} 表达式） =====
/** 节点静态产出变量（与后端 validation._productions 对齐）：节点配置的提取名 */
function nodeProductions(nid: string): string[] {
  const out = new Set<string>()
  const cfg = configs.value.find((c) => c.node_id === nid)
  for (const r of cfg?.post_extract || []) {
    if (r?.name) out.add(r.name)
  }
  return [...out]
}

/** 反向 BFS 与上游/本节点分组构建已收敛至 composables/useRefGroups */
const refGraphCtx: RefGraphCtx = {
  orderedIds: () => nodes.value.map((n) => n.id),
  labelOf: nodeLabel,
  edges: () => edges.value,
  productionsOf: nodeProductions,
  selfBodyOf: () => undefined,
  selfLabel: '本节点参数值（请求后可引用）',
  // 本节点提取变量：提取按配置顺序逐行注册，后面的行可 {{本节点.提取名}} 引用前面的行
  extraGroups: (nid) => {
    const selfExtracts = ((configs.value.find((c) => c.node_id === nid)?.post_extract || [])
      .map((r: any) => r?.name).filter(Boolean)) as string[]
    if (!selfExtracts.length) return []
    return [{
      key: 'self-extract',
      label: '本节点提取变量（前面的行可引用）',
      items: [{ node_id: nid, node_label: `${nodeLabel(nid)}（本节点）`, vars: selfExtracts.map((p) => ({ path: p })) }],
    }]
  },
}

/** 当前选中节点的引用分组（供 VarRefSelect / 断言与提取的 SQL 引用） */
const refGroups = computed<RefVarGroup[]>(() => {
  const nid = selectedNodeId.value
  if (!nid) return []
  return buildRefGroups(nid, refGraphCtx)
})

async function onSplit() {
  if (!caseData.value.id) return ElMessage.warning('请先保存用例后再拆分')
  if (dirty.value) return ElMessage.warning('画布有未保存改动，请先保存再拆分')
  const selected = canvasRef.value?.getSelectedNodes?.() || []
  if (!selected.length) return ElMessage.warning('请先在画布选中要抽离的节点（框选或 Shift 多选）')
  if (selected.length >= nodes.value.length) return ElMessage.warning('至少要保留一个节点在原用例')

  splitNodeIds.value = selected.map((n: any) => n.id)
  splitScanning.value = true
  try {
    splitScan.value = await caseApi.scanSplit(caseData.value.id, splitNodeIds.value)
    // 新用例默认沿用原用例分组，列表里可再移动
    splitForm.value = { new_name: `${caseData.value.name}-拆分`, new_group_id: caseData.value.group_id ?? null }
    splitVisible.value = true
  } catch (e: any) {
    ElMessage.error(e.message || '拆分扫描失败')
  } finally {
    splitScanning.value = false
  }
}

async function confirmSplit() {
  if (!splitForm.value.new_name?.trim()) return ElMessage.warning('请输入新用例名称')
  splitLoading.value = true
  try {
    const res = await caseApi.split(caseData.value.id, {
      node_ids: splitNodeIds.value,
      new_name: splitForm.value.new_name.trim(),
      new_group_id: splitForm.value.new_group_id,
    })
    ElMessage.success(res.message)
    splitVisible.value = false
    // 原用例已收缩：重载画布（loadCase 会复位 dirty）
    await loadCase(caseData.value.id)
    ElMessageBox.confirm(
      `新用例「${res.new_case.name}」（${res.new_case.dag_config?.nodes?.length || 0} 节点）已生成，是否前往编排？`,
      '拆分完成',
      { type: 'success', confirmButtonText: '前往新用例', cancelButtonText: '留在本页' },
    ).then(() => {
      router.push(`/cases/designer/${res.new_case.id}`)
    }).catch(() => {})
  } catch (e: any) {
    ElMessage.error(e.message || '拆分失败')
  } finally {
    splitLoading.value = false
  }
}

// ===== 未保存改动防丢失（浏览器标签模型）：切换标签不弹窗不关签（多开并行编辑），
// dirty 上报全局登记；关闭标签（X/右键/批量）时由 MainLayout 统一弹未保存确认。
// 刷新/关闭浏览器仍由 beforeunload 原生拦截。
watch(dirty, (v) => tabStore.setDirty(route.path, v ? '用例编排' : null), { immediate: true })

const onBeforeUnload = (e: BeforeUnloadEvent) => {
  if (dirty.value) {
    e.preventDefault()
    e.returnValue = ''
  }
}
onMounted(() => window.addEventListener('beforeunload', onBeforeUnload))
onUnmounted(() => window.removeEventListener('beforeunload', onBeforeUnload))

/** 添加页面域节点：画布节点即页面域（首步 goto 进域页面，节点内再编排动作）。
 *  画布名 = 域中文语义优先，无语义用完整 scope 编码 */
function onAddUiNode(g: { scope?: string; zh?: string; label?: string }) {
  if (!g.scope) return
  const displayName = g.zh || g.scope
  const id = `node_${Date.now()}`
  const position = canvasRef.value?.findFreePosition?.() ?? { x: 80, y: 60 }
  const node = {
    id,
    position,
    data: { label: displayName, step_type: 'ui', scope: g.scope, ui_action: 'steps', ui_steps_len: 1 },
    label: displayName,
  }
  nodes.value.push(node)
  canvasRef.value?.addNode(node)
  configs.value.push({
    node_id: id,
    api_id: null,
    step_type: 'ui',
    ui_params: { scope: g.scope, steps: [{ action: 'goto' as UiStep['action'] }] },
    pre_process: [],
    post_extract: [],
    assertions: [],
    wait_after_ms: 0,
  })
  dirty.value = true
}

/** 双击/回车打开节点配置抽屉 */
function onNodeOpen(id: string) {
  if (linkMode.value) return
  selectedNodeId.value = id
  drawerVisible.value = true
}

/** 粘贴节点：克隆对应 config（深拷贝 post_extract/assertions 避免共享引用） */
function onNodesPasted(mapping: { oldId: string; newId: string }[]) {
  for (const { oldId, newId } of mapping) {
    const src = configs.value.find((c) => c.node_id === oldId)
    if (src) {
      configs.value.push(JSON.parse(JSON.stringify({
        ...src,
        node_id: newId,
      })))
    }
  }
  dirty.value = true
}

function onConfigSave(_config: NodeConfig) {
  const idx = configs.value.findIndex((c) => c.node_id === _config.node_id)
  if (idx >= 0) configs.value[idx] = { ..._config }
  const nd = nodes.value.find((n) => n.id === _config.node_id)
  if (nd && _config.step_type === 'ui' && _config.ui_params?.steps?.length) {
    // UI 组节点：同步画布徽标（N 动作）与页面域（旧节点在抽屉里首次补设域时回写）
    nd.data.ui_action = 'steps'
    nd.data.ui_steps_len = _config.ui_params.steps.length
    const scope = _config.ui_params.scope
    if (scope) {
      nd.data.scope = scope
      const zh = scopeLabels.value[scope] || scope
      if (nd.data.label !== zh) nd.data.label = zh
    }
  }
  dirty.value = true
}

function onAutoLayout() {
  canvasRef.value?.autoLayout()
  dirty.value = true
}

function onToggleLinkMode() {
  const newMode = canvasRef.value?.toggleLinkMode()
  linkMode.value = newMode
  linkSourceSelected.value = false
  if (newMode) {
    ElMessage.info('连线模式已开启：依次点击源节点和目标节点')
    // 监听源节点选择状态
    watch(
      () => canvasRef.value?.linkSourceId,
      (v) => { linkSourceSelected.value = !!v },
      { immediate: true }
    )
  } else {
    ElMessage.info('连线模式已关闭')
  }
}

// DagCanvas 内部 Esc 退出 linkMode 时同步本组件状态
function onLinkModeChange(active: boolean) {
  linkMode.value = active
  if (!active) {
    linkSourceSelected.value = false
  }
}

// 画布变更同步
watch(nodes, () => { dirty.value = true }, { deep: true })
watch(edges, () => { dirty.value = true }, { deep: true })

async function onSave(): Promise<boolean> {
  if (!caseData.value.id) {
    ElMessage.warning('请从用例管理进入编排')
    return false
  }
  saving.value = true
  try {
    // 保存前 trim 后置提取的字符串字段，防止前后空格导致后续注入失败
    const cleanedConfigs = configs.value.map((c: NodeConfig) => ({
      ...c,
      post_extract: (c.post_extract || []).map((r: any) => ({
        ...r,
        name: typeof r.name === 'string' ? r.name.trim() : r.name,
        json_path: typeof r.json_path === 'string' ? r.json_path.trim() : r.json_path,
        sql: typeof r.sql === 'string' ? r.sql.trim() : r.sql,
        field: typeof r.field === 'string' ? r.field.trim() : r.field,
      })),
    }))
    const payloadNodes = nodes.value.map((n: any) => ({
      id: n.id,
      position: n.position,
      data: n.data,
      label: n.label,
    }))
    await caseApi.update(caseData.value.id, {
      name: caseData.value.name,
      description: caseData.value.description || '',
      dag_config: { nodes: payloadNodes, edges: edges.value },
      node_configs: cleanedConfigs,
    })
    // 同步回本地，保持 UI 与已保存数据一致
    configs.value = cleanedConfigs
    dirty.value = false
    pulseSaved()
    return true
  } catch (e: any) {
    ElMessage.error(e.message)
    return false
  } finally {
    saving.value = false
  }
}

async function onRun() {
  if (!caseData.value.id) return ElMessage.warning('请先保存用例')
  // 整用例执行走用例绑定环境；保存失败即中断：避免「跑的是旧数据」
  const saved = await onSave()
  if (!saved) return
  running.value = true
  try {
    // 执行→进度消息→轮询→三态 favicon→结果提示；finally 复位 running（含成功/失败/超时）
    // 多记录（bound 数据集 × sheet 展开）跳首条报告，其余在执行记录列表查看
    const recs = await runner.runWithFeedback(caseData.value.id)
    if (recs[0]) router.push(`/reports/${recs[0].id}`)
  } catch (e: any) {
    ElMessage.error(e.message || '轮询执行状态失败')
  } finally {
    running.value = false
  }
}

onMounted(async () => {
  await initialLoad()
  loadScopePanel()
  window.addEventListener('keydown', onKeydown)
})
onUnmounted(() => {
  window.removeEventListener('keydown', onKeydown)
  // 执行轮询定时器由 useExecutionRunner 统一清理
})

function onKeydown(e: KeyboardEvent) {
  if ((e.ctrlKey || e.metaKey) && e.key === 's') {
    e.preventDefault()
    onSave()
  }
}
</script>

<style scoped>
.designer {
  display: flex;
  gap: var(--sp-3);
  height: calc(100vh - 100px);
}
/* 加载失败块：根容器是横向 flex，独占一行撑满宽（否则被压成窄条） */
.designer > .app-load-error {
  width: 100%;
  align-self: center;
  margin: 0 20px;
}
.api-panel {
  width: 280px;
  background: var(--app-card);
  border: 1px solid var(--app-border);
  border-radius: var(--app-radius);
  display: flex;
  flex-direction: column;
  overflow: hidden;
}
/* 面板头：--fs-sm/600 条，底部发丝线 */
.panel-title {
  display: flex;
  align-items: center;
  gap: var(--sp-2);
  padding: 10px 14px;
  font-weight: 600;
  font-size: var(--fs-sm);
  border-bottom: 1px solid var(--app-border);
}
.title-text {
  flex: 1;
}
.panel-search {
  margin: 8px 10px 0;
}
.api-list {
  flex: 1;
  overflow: auto;
  padding: 4px 6px;
}
/* ===== 页面域树（与元素库左侧同款） ===== */
.panel-count {
  font-size: 11px;
  font-weight: 400;
  color: var(--app-text-faint);
  flex-shrink: 0;
}
/* 标题行语义配置按钮：与树内 ＋ 同款图标按钮视觉 */
.panel-title-btn {
  flex-shrink: 0;
  width: 22px;
  height: 22px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border: none;
  border-radius: var(--app-radius-sm);
  background: transparent;
  color: var(--app-text-muted);
  font-size: 14px;
  cursor: pointer;
  transition: background 0.15s, color 0.15s;
}
.panel-title-btn:hover {
  background: color-mix(in srgb, var(--app-primary) 14%, transparent);
  color: var(--app-primary);
}
.api-panel :deep(.el-tree) {
  --el-tree-node-content-height: 32px;
  background: transparent;
  --el-tree-expand-icon-color: var(--app-text-muted);
}
.api-panel :deep(.el-tree-node__content) {
  border-radius: 6px;
  transition: background 0.15s var(--app-ease);
}
.api-panel :deep(.el-tree-node__content:hover) {
  background: var(--app-hover);
}
/* 域节点行：中文名主显（无中文拿段名兜底，悬浮看英文全路径）+ 元素数 + 加号 */
.tree-scope {
  display: flex;
  align-items: center;
  gap: 6px;
  flex: 1;
  min-width: 0;
  font-size: var(--fs-base);
}
.scope-name {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.scope-count {
  font-size: var(--fs-xs);
  font-variant-numeric: tabular-nums;
  color: var(--app-text-faint);
  flex-shrink: 0;
}
.scope-add {
  flex-shrink: 0;
  width: 22px;
  height: 22px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border: none;
  border-radius: var(--app-radius-sm);
  background: transparent;
  color: var(--app-text-muted);
  font-size: 14px;
  cursor: pointer;
  transition: background 0.15s, color 0.15s;
}
.scope-add:hover {
  background: color-mix(in srgb, var(--app-primary) 14%, transparent);
  color: var(--app-primary);
}
.scope-add:focus-visible {
  outline: 2px solid var(--app-primary);
  outline-offset: -2px;
}
/* 元素行：仅 key（mono 单行省略；描述 hover title 按需查看，曾致面板高度膨胀） */
.tree-element {
  flex: 1;
  min-width: 0;
  font-family: var(--app-font-mono);
  font-size: 12px;
  color: var(--app-text-muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  cursor: default;
}
.scope-empty {
  padding: 8px 12px;
  font-size: 11px;
  color: var(--app-text-faint);
}
.ui-panel-tip {
  margin: 10px 6px;
  font-size: 11px;
  color: var(--app-text-faint);
  line-height: 1.6;
}
.canvas-wrap {
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: var(--sp-2);
  min-width: 0;
}
/* 画布本体层：顶栏之外的部分（画布 + 浮动工具条 + 快捷键提示）。
   relative 交给本层——浮动工具条 top 偏移从画布顶部起算，
   不再覆盖到顶栏右侧的执行/保存按钮 */
.canvas-body {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: var(--sp-2);
  position: relative; /* 浮动工具条定位基准 */
}
/* 画布浮动工具条：贴画布右上角（自动布局/连线/拆分），顶栏因此只留主流程四件。
   浮在画布之上，是唯一保留轻投影的面板 */
.canvas-float-bar {
  position: absolute;
  top: var(--sp-3);
  right: var(--sp-3);
  z-index: 6; /* 画布内容之上；低于节点配置抽屉/弹窗 */
  display: flex;
  gap: 2px;
  padding: 3px;
  background: var(--app-card);
  border: 1px solid var(--app-border);
  border-radius: var(--app-radius-md);
  box-shadow: var(--app-shadow-sm);
}
.float-btn {
  width: 28px;
  height: 28px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border: none;
  background: transparent;
  color: var(--app-text-muted);
  border-radius: var(--app-radius-sm);
  cursor: pointer;
  font-size: var(--fs-md);
}
.float-btn:hover {
  background: color-mix(in srgb, var(--app-primary) 12%, transparent);
  color: var(--app-primary);
}
/* 连线模式激活：琥珀语义（沿用原 warning 按钮含义），文字色加深保对比度 */
.float-btn.active {
  background: color-mix(in srgb, var(--app-warn-accent) 20%, transparent);
  color: color-mix(in srgb, var(--app-warn-text) 80%, black);
}
.float-btn:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}
.float-btn:focus-visible {
  outline: 2px solid var(--app-primary);
  outline-offset: -2px;
}
.float-btn .spin {
  animation: float-spin 1s linear infinite;
}
@keyframes float-spin {
  to { transform: rotate(360deg); }
}
@media (prefers-reduced-motion: reduce) {
  .float-btn .spin { animation: none; }
}
/* 画布工具栏：40px 条带，实底 + 底部发丝线，标签 --fs-sm */
.canvas-toolbar {
  display: flex;
  flex-wrap: wrap; /* 平板窄视口：左右两组换行而非溢出裁剪 */
  align-items: center;
  justify-content: space-between;
  gap: 8px 12px;
  min-height: 40px;
  background: var(--app-card);
  border: 1px solid var(--app-border);
  border-bottom-color: var(--app-border);
  border-radius: var(--app-radius);
  padding: 6px 14px;
  font-size: var(--fs-sm);
}
.toolbar-left {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--sp-3);
}
/* 允许收缩（覆盖模板内联 260px 的刚性），窄屏降至 min-width */
.toolbar-left :deep(.el-input) {
  flex: 0 1 260px;
  min-width: 140px;
}
.toolbar-right {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
}
.toolbar-right :deep(.el-select) {
  flex: 0 1 160px;
  min-width: 128px;
}
.dirty-tip {
  white-space: nowrap;
}
/* 保存按钮成功对勾：墨绿主按钮底上成功绿无对比度，随按钮文字色（白）走；
   loading/禁用态文字色变化也一并继承，始终可读 */
.save-check {
  margin-left: 4px;
  color: inherit;
}
.dirty-tip {
  font-size: var(--fs-sm);
  color: var(--app-text-muted);
}
.canvas-hint {
  font-size: 12px;
  color: var(--app-text-muted);
  padding: 0 4px;
  /* 快捷键提示降噪折衷：0.85（纯辅助信息，hover 全亮；0.55 版本有效对比过低） */
  opacity: 0.85;
  transition: opacity 0.15s ease;
}
.canvas-hint:hover {
  opacity: 1;
}
/* 保存按钮未保存标记：呼吸圆点 + 轻微描边强调，保存完成即消失 */
.dirty-dot {
  display: inline-block;
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--app-card);
  margin-left: 6px;
  animation: dirty-pulse 1.2s ease-in-out infinite;
}
.save-dirty {
  box-shadow: 0 0 0 2px color-mix(in srgb, var(--el-color-warning) 45%, transparent);
}
@keyframes dirty-pulse {
  0%, 100% { opacity: 0.35; }
  50% { opacity: 1; }
}
@media (prefers-reduced-motion: reduce) {
  .dirty-dot { animation: none; opacity: 1; }
  .group-header,
  .api-item,
  .expand-icon {
    transition: none;
  }
}
:deep(.canvas-wrap .dag-canvas) {
  flex: 1;
  border: 1px solid var(--app-border);
}
/* ===== 拆分确认弹窗 ===== */
.split-tip {
  font-size: var(--fs-sm);
  color: var(--app-text-muted);
  line-height: var(--lh-sm);
  margin-bottom: 10px;
}
.split-nodes {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: var(--sp-3);
}
.split-vars {
  margin-top: 10px;
  display: flex;
  flex-direction: column;
  gap: var(--sp-2);
  max-height: 200px;
  overflow-y: auto;
}
.split-var-row {
  display: flex;
  align-items: baseline;
  gap: var(--sp-2);
  font-size: var(--fs-sm);
  line-height: var(--lh-sm);
}
.split-var-row .el-tag {
  flex-shrink: 0;
}
</style>
