"""Pydantic V2 schemas：请求/响应数据模型"""
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


# ============ 通用 ============
class ORMBase(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class MessageOut(BaseModel):
    """通用消息响应：删除/重置/触发等只回一句话的端点"""
    message: str


class ReorderResultOut(MessageOut):
    """reorder / batch-move 家族：消息 + 实际更新条数"""
    updated: int = 0


class CleanupResultOut(MessageOut):
    """清理类端点：消息 + 删除条数（+ 天数口径）"""
    deleted: int = 0
    days: int | None = None


class BatchImportResultOut(MessageOut):
    """批量导入类端点：消息 + 导入条数"""
    count: int = 0


class FileDeleteResultOut(MessageOut):
    """文件删除：消息 + 是否物理删除了磁盘文件"""
    physical_removed: bool = False


class AuditMixin(BaseModel):
    """审计字段单一事实来源：Out schema 混入即获得创建审计三字段。

    之前这组字段在 7 个 Out 类中逐字段重复声明，任何调整需改 7 处。
    updated_* 变体按需在各 Out 单独声明（并非所有实体都有更新人语义）。
    """
    created_at: datetime | None = None
    created_by: int | None = None
    created_by_name: str | None = None


# ============ User / Auth ============
class LoginRequest(BaseModel):
    username: str
    password: str


class RegisterRequest(BaseModel):
    username: str
    password: str
    name: str | None = None


class UserOut(ORMBase):
    id: int
    username: str
    name: str | None = None
    role: str = "member"
    must_change_password: bool = False
    has_avatar: bool = False
    phone: str | None = None
    email: str | None = None
    department: str | None = None
    created_at: datetime | None = None
    created_by: int | None = None
    created_by_name: str | None = None
    updated_by: int | None = None
    updated_by_name: str | None = None


class LoginResponse(BaseModel):
    token: str
    user: UserOut


class UserCreateRequest(BaseModel):
    username: str
    password: str
    name: str | None = None
    role: str = "member"
    department: str | None = Field(default=None, max_length=50)


class UserRoleUpdate(BaseModel):
    role: str


class UserInfoUpdate(BaseModel):
    """编辑用户整抽屉提交：用户名/显示名/手机号/邮箱/部门/角色一次保存"""
    username: str = Field(min_length=2, max_length=50)
    name: str | None = Field(default=None, max_length=50)
    phone: str | None = Field(default=None, max_length=20)
    email: str | None = Field(default=None, max_length=100)
    department: str | None = Field(default=None, max_length=50)
    role: str


class UserPasswordReset(BaseModel):
    password: str


class ChangePasswordRequest(BaseModel):
    """用户自助改密：当前密码（强制改密场景用户刚登录已验证身份，可不填）+ 新密码"""
    current_password: str | None = None
    new_password: str


class PasswordChangeOut(BaseModel):
    """改密成功响应：消息 + 新令牌（旧令牌已随令牌版本加一作废，前端要立刻换新）"""
    message: str
    token: str


class AvatarUpdate(BaseModel):
    """上传头像：前端 canvas 压缩后的 base64 data URL"""
    avatar: str = Field(..., description="data:image/(jpeg|png|webp);base64,xxx")


class OperationLogOut(ORMBase):
    id: int
    user_id: int | None = None
    username: str | None = None
    action: str
    target_type: str
    target_id: int | None = None
    target_name: str | None = None
    detail: str | None = None
    created_at: datetime | None = None


# ============ Project ============
class ProjectCreate(BaseModel):
    name: str
    description: str | None = None


class ProjectUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    # 移交归属：只有管理员能改（判断在路由）。和现在的归属相同则什么都不做
    owner_id: int | None = None


class ProjectReorderRequest(BaseModel):
    """批量重排序项目（拖拽排序）"""
    items: list[dict[str, Any]]


class ProjectOut(ORMBase, AuditMixin):
    id: int
    name: str
    description: str | None = None
    sort_order: int = 0
    owner_id: int | None = None  # 项目归属（与 can_manage_project 同口径——编辑里移交归属后列表立刻能对上）
    updated_by: int | None = None
    updated_by_name: str | None = None


# ============ Environment ============
class EnvironmentCreate(BaseModel):
    project_id: int
    name: str
    base_url: str
    db_config: dict[str, Any] = {}
    login_config: dict[str, Any] = {}
    notify_config: dict[str, Any] = {}
    common_headers: dict[str, Any] = {}
    browser_config: dict[str, Any] = {}
    success_codes: str = "200"
    timeout: int = 15
    node_retry_count: int = 0
    node_retry_interval: int = 1
    is_default: bool = False


class EnvironmentUpdate(BaseModel):
    name: str | None = None
    base_url: str | None = None
    db_config: dict[str, Any] | None = None
    login_config: dict[str, Any] | None = None
    notify_config: dict[str, Any] | None = None
    common_headers: dict[str, Any] | None = None
    browser_config: dict[str, Any] | None = None
    success_codes: str | None = None
    timeout: int | None = None
    node_retry_count: int | None = None
    node_retry_interval: int | None = None
    is_default: bool | None = None


class EnvironmentReorderRequest(BaseModel):
    """批量重排序环境（拖拽排序）"""
    items: list[dict[str, Any]]


class EnvironmentOut(ORMBase, AuditMixin):
    id: int
    project_id: int
    name: str
    base_url: str
    db_config: dict[str, Any] = {}
    login_config: dict[str, Any] = {}
    notify_config: dict[str, Any] = {}
    common_headers: dict[str, Any] = {}
    # 历史环境该列为 NULL（UI 集成前创建），响应必须容忍 None——否则环境列表 500
    browser_config: dict[str, Any] | None = None
    success_codes: str = "200"
    timeout: int = 15
    # 历史环境迁移前列为 NULL，响应容忍 None（getattr 侧引擎有兜底）
    node_retry_count: int | None = 0
    node_retry_interval: int | None = 1
    is_default: bool = False
    sort_order: int = 0
    updated_by: int | None = None
    updated_by_name: str | None = None


# ============ ApiGroup ============
class ApiGroupCreate(BaseModel):
    project_id: int
    parent_id: int | None = None
    name: str
    sort_order: int = 0


class ApiGroupUpdate(BaseModel):
    name: str | None = None
    parent_id: int | None = None
    sort_order: int | None = None


class ApiGroupOut(ORMBase):
    id: int
    project_id: int
    parent_id: int | None = None
    name: str
    sort_order: int = 0
    created_at: datetime | None = None


# ============ ApiField ============
class ApiFieldIn(BaseModel):
    key: str
    label: str | None = None
    field_type: str = "string"
    required: bool = False
    default_value: str | None = None
    remark: str | None = None
    sort_order: int = 0


class ApiFieldOut(ORMBase):
    id: int
    api_id: int
    key: str
    label: str | None = None
    field_type: str = "string"
    required: bool = False
    default_value: str | None = None
    remark: str | None = None
    sort_order: int = 0


# ============ ApiDefinition ============
class ApiCreate(BaseModel):
    project_id: int
    group_id: int | None = None
    name: str
    code: str
    category: str | None = None
    method: str = "POST"
    path: str
    description: str | None = None
    request_template: Any = {}
    headers_template: dict[str, Any] = {}
    fields: list[ApiFieldIn] = []


class ApiUpdate(BaseModel):
    group_id: int | None = None
    name: str | None = None
    code: str | None = None
    category: str | None = None
    method: str | None = None
    path: str | None = None
    description: str | None = None
    request_template: Any | None = None
    headers_template: dict[str, Any] | None = None
    fields: list[ApiFieldIn] | None = None


class ApiBatchMove(BaseModel):
    """批量移动接口到指定分组（group_id 为 null 表示移到未分组）"""
    api_ids: list[int]
    group_id: int | None = None


class ApiReorderItem(BaseModel):
    """重排序单项：接口ID + 新的 sort_order"""
    id: int
    sort_order: int


class ApiReorderRequest(BaseModel):
    """批量重排序接口（组内拖拽排序）"""
    items: list[ApiReorderItem]


class CaseReorderItem(BaseModel):
    id: int
    sort_order: int


class CaseReorderRequest(BaseModel):
    """批量重排序用例（组内拖拽排序）"""
    items: list[CaseReorderItem]


class ApiImportRequest(BaseModel):
    """Swagger/OpenAPI 接口导入请求"""
    project_id: int
    group_id: int | None = None
    spec: dict[str, Any]  # 完整的 Swagger/OpenAPI JSON


class ApiImportFieldsRequest(BaseModel):
    """用 Swagger 覆盖指定接口的字段：只解析返回字段列表，不落库。
    前端拿到字段后展示新旧对比，用户确认后再调 PUT /apis/{id} 覆盖。"""
    method: str  # 目标接口方法（GET/POST/...），用于定位 spec 中对应 operation
    path: str  # 目标接口路径，用于定位 spec 中对应 operation
    spec: dict[str, Any]  # 完整的 Swagger/OpenAPI JSON


class ApiImportFieldsResponse(BaseModel):
    """Swagger 解析后的字段列表 + 操作定位信息"""
    matched: bool  # spec 中是否找到 method+path 对应的 operation
    method: str
    path: str
    operation_summary: str | None = None  # operation 的 summary/operationId，便于确认匹配
    fields: list[ApiFieldIn] = []


class HarPreviewField(BaseModel):
    """HAR 预览中的单个字段"""
    key: str
    field_type: str = "string"
    default_value: str = ""
    in_: str = Field("body", alias="in")  # query/body
    required: bool = False
    model_config = ConfigDict(populate_by_name=True)


class HarPreviewItem(BaseModel):
    """HAR 解析后的单个接口预览"""
    method: str
    path: str
    url: str
    name: str
    field_count: int
    fields: list[dict[str, Any]] = []  # 原始字段 dict（前端展示用）
    is_array_body: bool = False
    content_type: str = ""


class HarPreviewResponse(BaseModel):
    """HAR 文件解析预览响应"""
    total: int  # 解析出的接口总数
    previews: list[HarPreviewItem] = []


class HarImportRequest(BaseModel):
    """HAR 导入请求：用户勾选的接口列表"""
    project_id: int
    group_id: int | None = None
    previews: list[dict[str, Any]]  # 用户勾选的预览项（含 method/path/name/fields/is_array_body）


class CurlPreviewRequest(BaseModel):
    """cURL 命令预览请求：粘贴一条或多条 cURL 命令文本"""
    text: str  # cURL 命令文本（多条以空行分隔）


class CurlPreviewResponse(BaseModel):
    """cURL 解析预览响应"""
    total: int  # 成功解析的接口总数
    previews: list[HarPreviewItem] = []  # 复用 HAR 预览结构
    errors: list[str] = []  # 解析失败的命令及原因


class CurlImportRequest(BaseModel):
    """cURL 导入请求：用户勾选的接口列表"""
    project_id: int
    group_id: int | None = None
    previews: list[dict[str, Any]]  # 用户勾选的预览项（结构与 HAR 一致）


class ApiDebugRequest(BaseModel):
    """单接口调试请求：指定环境执行一次接口，返回请求/响应详情"""
    env_id: int
    body_override: dict[str, Any] | None = None  # 覆盖字段默认值；为空则用 fields 组装


class ApiOut(ORMBase):
    id: int
    project_id: int
    group_id: int | None = None
    name: str
    code: str
    category: str | None = None
    method: str
    path: str
    description: str | None = None
    sort_order: int = 0  # 组内排序（拖拽手序）；前端分组表按此稳定排序
    request_template: Any = {}
    headers_template: dict[str, Any] = {}
    fields: list[ApiFieldOut] = []
    created_at: datetime | None = None
    created_by: int | None = None
    updated_by: int | None = None
    created_by_name: str | None = None
    updated_by_name: str | None = None


# ============ CaseGroup ============
class CaseGroupCreate(BaseModel):
    project_id: int
    parent_id: int | None = None
    name: str
    sort_order: int = 0


class CaseGroupUpdate(BaseModel):
    name: str | None = None
    parent_id: int | None = None
    sort_order: int | None = None


class CaseGroupOut(ORMBase):
    id: int
    project_id: int
    parent_id: int | None = None
    name: str
    sort_order: int = 0
    created_at: datetime | None = None


# ============ CaseNodeConfig ============
# 入参配置（params/前置动作）已收敛到数据集行（2026-09-30 定案），
# 节点配置只承载结构层：接口绑定 / 后置提取 / 断言 / 等待
class NodeConfigIn(BaseModel):
    node_id: str
    api_id: int | None = None
    step_type: str = "api"  # api 接口调用 / ui 浏览器操作
    ui_params: dict[str, Any] = {}  # UI 节点参数（step_type=ui 时使用）
    pre_process: list[dict[str, Any]] = []
    post_extract: list[dict[str, Any]] = []
    assertions: list[dict[str, Any]] = []
    wait_after_ms: int = 0


class NodeConfigOut(ORMBase):
    id: int
    case_id: int
    node_id: str
    api_id: int | None = None
    step_type: str = "api"
    # 历史用例（UI 集成前创建）该列为 NULL，响应必须容忍 None——否则用例列表 500
    ui_params: dict[str, Any] | None = None
    pre_process: list[dict[str, Any]] = []
    post_extract: list[dict[str, Any]] = []
    assertions: list[dict[str, Any]] = []
    wait_after_ms: int = 0


# ============ TestCase ============
class TestCaseCreate(BaseModel):
    project_id: int
    group_id: int | None = None
    name: str
    description: str | None = None
    env_id: int | None = None  # 绑定的执行环境（严格绑定；必填由路由校验）
    dag_config: dict[str, Any]
    node_configs: list[NodeConfigIn] = []


class TestCaseUpdate(BaseModel):
    group_id: int | None = None
    name: str | None = None
    description: str | None = None
    env_id: int | None = None  # 绑定的执行环境；显式传 null 解绑
    dag_config: dict[str, Any] | None = None
    node_configs: list[NodeConfigIn] | None = None


class DatasetBindingIn(BaseModel):
    """用例绑定数据集（多选整组替换，2026-11-12 B3 定案）：
    列表内置 bound，其余本用例数据集解绑；空列表 = 全部解绑（用例不可执行）"""
    dataset_ids: list[int] = []


class TestCaseOut(ORMBase):
    id: int
    project_id: int
    group_id: int | None = None
    name: str
    description: str | None = None
    env_id: int | None = None  # 绑定的执行环境（严格绑定）
    env_name: str | None = None  # 绑定环境名（冗余展示）
    sort_order: int = 0  # 组内排序（拖拽手序）
    dag_config: dict[str, Any]
    node_configs: list[NodeConfigOut] = []
    bound_dataset_ids: list[int] = []  # 绑定的数据集（多选，crud.fill_bound_datasets 填充）
    last_exec_at: datetime | None = None  # 最近一次执行开始时间（终结回写；NULL=从未执行）
    last_exec_status: str | None = None   # 最近一次执行终态：success/failed/terminated
    created_at: datetime | None = None
    updated_at: datetime | None = None
    created_by: int | None = None
    updated_by: int | None = None
    created_by_name: str | None = None
    updated_by_name: str | None = None





class CaseBatchMove(BaseModel):
    """批量移动用例到指定分组（group_id 为 null 表示移到未分组）"""
    case_ids: list[int]
    group_id: int | None = None


class CaseCombineRequest(BaseModel):
    """多用例组合（拼接成新用例），case_ids 顺序即拼接顺序"""
    case_ids: list[int]
    name: str
    group_id: int | None = None


class CaseSplitRequest(BaseModel):
    """用例拆分：抽离 node_ids 到新用例（scan-split 阶段只需 node_ids，执行阶段才要新用例名）"""
    node_ids: list[str]
    new_name: str | None = None
    new_group_id: int | None = None


class CaseImportRequest(BaseModel):
    """用例导入（导出 v2 迁移包）：payload 为导出 JSON 解析后的完整对象"""
    payload: dict[str, Any]
    project_id: int
    group_id: int | None = None  # 导入用例统一分组（None=未分组）
    env_id: int | None = None    # 统一环境绑定（None=不绑定，执行前需在编辑页配置）
    dry_run: bool = False        # 预演：只统计将创建/复用资产，不落库


# ============ ProjectVersion 项目版本快照 ============
class ProjectVersionCreate(BaseModel):
    """手动创建版本快照"""
    name: str
    description: str | None = None


class ProjectVersionOut(ORMBase):
    """项目版本输出（列表/详情通用，列表时 snapshot 可选省略）"""
    id: int
    project_id: int
    version_no: int
    name: str
    description: str | None = None
    snapshot: dict[str, Any] | None = None
    created_by: int | None = None
    created_by_name: str | None = None
    created_at: datetime | None = None


class ProjectVersionDiff(BaseModel):
    """两个项目版本对比结果：各类资源的 added/removed/modified"""
    base: ProjectVersionOut
    target: ProjectVersionOut
    diff: dict[str, Any]


# ============ Execution ============
class SheetPick(BaseModel):
    """执行时按 sheet 子集圈定（执行面板多选）：dataset_id 数据集内 row_indexes
    名单的 sheet 各一条记录；与 dataset_id/dataset_row_index 单发口径互斥"""
    dataset_id: int
    row_indexes: list[int]


class ExecutionCreate(BaseModel):
    case_id: int
    env_id: int | None = None  # 已废止：环境为用例属性（case.env_id），此处兼容旧客户端忽略
    dataset_id: int | None = None  # 执行时临时换数据集（不改用例绑定；不传=bound 集合全 sheet 展开）
    # 执行时临时选行（配合 dataset_id；值=数据行 row_index。执行面板单发：
    # dataset_id+dataset_row_index 一起传 = 单套单发一条记录；不传 dataset_id
    # = 绑定集内每个数据集的每个 sheet 各一条记录）
    dataset_row_index: int | None = None
    # 执行时按数据集×sheet 多选圈定（执行面板「按 sheet 选择执行」弹窗）：
    # 临时生效不改绑定；与 dataset_id/dataset_row_index 互斥
    sheet_selection: list[SheetPick] | None = None
    # 并发执行数：1=逐个串行（一个结束再下一个，避免并发问题），默认 4
    concurrency: int = 4


class StepReplayRequest(BaseModel):
    """报告页节点重放：body_override 为编辑后的请求体（null=用原快照请求体）"""
    body_override: Any = None


class BatchExecutionCreate(BaseModel):
    """批量执行：多个用例并行执行，并发数可配（1=串行，一个结束再下一个）"""
    case_ids: list[int]
    env_id: int | None = None  # 已废止：环境为用例属性（case.env_id），此处兼容旧客户端忽略
    # 每个用例的执行次数（与 case_ids 一一对应，缺省全部为 1）；如 A 跑 3 次、B 跑 1 次
    counts: list[int] | None = None
    # 并发执行数：1=逐个串行（避免并发问题）；>1 按需并行，默认 4
    concurrency: int = 4


class AssertionRecordOut(ORMBase):
    id: int
    step_id: int
    rule_type: str
    rule_config: dict[str, Any] | None = None
    result: bool | None = None
    actual_value: str | None = None
    expected_value: str | None = None
    message: str | None = None


class StepRecordOut(ORMBase):
    id: int
    execution_id: int
    node_id: str | None = None
    api_name: str | None = None
    api_path: str | None = None
    api_method: str | None = None
    request_headers: dict[str, Any] | None = None
    request_body: Any | None = None  # 兼容数组请求体 [{...}]
    response_status: int | None = None
    response_body: Any | None = None
    response_time_ms: int | None = None
    retry_count: int | None = None  # 失败自动重试实际次数（0/空=未重试）
    # 重试途中被顶替的失败尝试快照（重试成功后首次失败原因只在此；最终失败仍在主行）
    retry_history: list[dict[str, Any]] | None = None
    resumed: bool = False  # 断点续跑段产出的步骤（顶替旧失败记录）
    replay_passed_at: datetime | None = None  # 重放验证通过时间（「已重放通过」徽标）
    started_at: datetime | None = None
    ended_at: datetime | None = None
    status: str | None = None
    pre_process: list[dict[str, Any]] | None = None  # 前置处理快照（历史遗留：仅老报告回显，新步骤恒 null）
    post_extract: list[dict[str, Any]] | None = None  # 后置提取规则快照
    extracted_vars: dict[str, Any] | None = None  # 后置提取实际结果
    step_kind: str | None = None  # 步骤类型 api/ui（历史行 null 视为 api）
    screenshot_file_id: int | None = None  # UI 步骤截图文件ID（文件中心预览）
    assertions: list[AssertionRecordOut] = []


class ExecutionRecordOut(ORMBase):
    id: int
    case_id: int
    env_id: int | None = None
    case_name: str | None = None
    env_name: str | None = None
    project_id: int | None = None
    project_name: str | None = None
    status: str
    trigger_type: str = "manual"
    started_at: datetime | None = None
    ended_at: datetime | None = None
    summary: dict[str, Any] = {}
    dataset_id: int | None = None
    dataset_row: dict[str, Any] | None = None  # 数据驱动行快照 {row_index, data, label}
    plan_id: int | None = None  # 执行方案来源：非空=方案触发（一键/定时）
    plan_name: str | None = None  # 方案已删时为 None（溯源编号仍在）
    steps: list[StepRecordOut] = []
    created_by: int | None = None
    created_by_name: str | None = None


class ExecutionListOut(BaseModel):
    """执行记录分页信封：items 当前页数据 + total 过滤后总数（el-pagination 计算 total 用）"""
    items: list[ExecutionRecordOut]
    total: int


class ExecutionStatsOut(BaseModel):
    """近 N 天执行统计（工作台）：全量聚合口径，不受列表截断影响"""
    count: int
    passed: int
    rate: int | None = None  # 通过率（%）；无执行记录时为 null
    days: int


class HomeRecentExecOut(BaseModel):
    """工作台最近执行条目（轻量：列表页只用的字段，不带请求快照等重列）"""
    id: int
    case_id: int
    case_name: str | None = None
    env_id: int | None = None
    env_name: str | None = None
    status: str
    summary: dict[str, Any] | None = None
    started_at: datetime | None = None


class HomeRecentCaseOut(BaseModel):
    """快速执行候选：最近执行过的用例（按最近一次执行倒序去重）"""
    id: int
    name: str


class HomeSummaryOut(BaseModel):
    """工作台聚合（一次请求喂饱首页，替代 4 个重列表接口的全量拉取）"""
    element_count: int  # UI 元素库沉淀数（接口注册面已裁撤，原 api_count 随之废止）
    case_count: int
    stats: ExecutionStatsOut
    recent_execs: list[HomeRecentExecOut] = []
    recent_cases: list[HomeRecentCaseOut] = []


# ============ TestSchedule 定时任务 ============
class TestScheduleCreate(BaseModel):
    case_id: int
    env_id: int | None = None  # 已废止：环境为用例属性（case.env_id），兼容旧客户端忽略
    schedule_type: Literal["interval", "daily"]  # interval 固定间隔 / daily 每日定时
    interval_minutes: int | None = None
    daily_time: str | None = None  # HH:MM
    enabled: bool = True


class TestScheduleUpdate(BaseModel):
    env_id: int | None = None  # 已废止：环境为用例属性，忽略
    schedule_type: Literal["interval", "daily"] | None = None
    interval_minutes: int | None = None
    daily_time: str | None = None
    enabled: bool | None = None


class TestScheduleOut(ORMBase):
    id: int
    case_id: int
    env_id: int | None = None  # 快照保留（实际执行环境以 case.env_id 为准）
    case_name: str | None = None
    env_name: str | None = None
    schedule_type: str
    interval_minutes: int | None = None
    daily_time: str | None = None
    enabled: bool
    last_run_at: datetime | None = None
    next_run_at: datetime | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    created_by: int | None = None
    created_by_name: str | None = None
    updated_by: int | None = None
    updated_by_name: str | None = None


# ============ ExecutionPlan 执行方案 ============
class PlanItemIn(BaseModel):
    """方案成员提交：dataset_ids 须全部属于该成员用例（服务层校验）；
    空 = 用例自身 bound 绑定集。执行展开 = 各选中数据集的全部 sheet × run_count"""
    case_id: int
    dataset_ids: list[int] = []
    run_count: int = 1
    sort_order: int = 0


class PlanItemsReplaceIn(BaseModel):
    items: list[PlanItemIn]


class PlanItemOut(BaseModel):
    id: int
    case_id: int
    dataset_ids: list[int] = []
    run_count: int
    sort_order: int
    # 展示回填（详情接口填充）
    case_name: str | None = None
    dataset_names: list[str] = []   # 选中数据集名（已删的回退「# {id}」标红）
    case_dataset_ids: list[int] = []  # 用例自身 bound 绑定集（dataset_ids 空时实际生效者）
    case_missing: bool = False      # 防御标记（DB 级联删除正常时不出现）
    dataset_missing: bool = False   # 选中数据集已删：标红交前端，执行预检会精确报错

    @field_validator("dataset_ids", mode="before")
    @classmethod
    def _null_dataset_ids_to_empty(cls, v):
        """DB 存 NULL（= 用用例自身 bound 集）序列化回 []（前端按空选集渲染）"""
        return v or []


class ExecutionPlanCreate(BaseModel):
    project_id: int | None = None
    name: str
    description: str | None = None
    concurrency: int = 4


class ExecutionPlanUpdate(BaseModel):
    """局部更新；schedule_off=True 显式清除定时（schedule_type=None 表示「未提供」无法区分清除）"""
    name: str | None = None
    description: str | None = None
    concurrency: int | None = None
    enabled: bool | None = None
    schedule_type: Literal["interval", "daily"] | None = None
    schedule_interval_minutes: int | None = None
    schedule_daily_time: str | None = None
    schedule_enabled: bool | None = None
    schedule_off: bool = False


class ExecutionPlanOut(ORMBase):
    id: int
    project_id: int | None = None
    name: str
    description: str | None = None
    concurrency: int
    enabled: bool
    schedule_type: str | None = None
    schedule_interval_minutes: int | None = None
    schedule_daily_time: str | None = None
    schedule_enabled: bool
    last_run_at: datetime | None = None
    next_run_at: datetime | None = None
    item_count: int = 0  # 列表聚合填充
    env_names: list[str] = []  # 成员用例绑定环境的去重名称（列表聚合填充）
    created_at: datetime | None = None
    updated_at: datetime | None = None
    created_by: int | None = None
    created_by_name: str | None = None
    updated_by: int | None = None
    updated_by_name: str | None = None


class ExecutionPlanDetailOut(ExecutionPlanOut):
    items: list[PlanItemOut] = []


# ============ FieldDictionary 字段字典 ============
class FieldDictItemIn(BaseModel):
    """批量导入单行：key=label"""
    key: str
    label: str


class FieldDictionaryCreate(BaseModel):
    project_id: int
    key: str
    label: str


class FieldDictionaryUpdate(BaseModel):
    key: str | None = None
    label: str | None = None


class FieldDictionaryBatchIn(BaseModel):
    """批量导入：覆盖式写入（同 key 更新 label）"""
    project_id: int
    items: list[FieldDictItemIn]


class FieldDictionaryOut(ORMBase, AuditMixin):
    id: int
    project_id: int
    key: str
    label: str
    updated_at: datetime | None = None
    updated_by: int | None = None
    updated_by_name: str | None = None


# ============ PageScopeLabel 页面域字典 ============
class PageScopeLabelItemIn(BaseModel):
    """批量保存单行：page_scope=label（label 为空表示清除该域语义）"""
    page_scope: str
    label: str


class PageScopeLabelBatchIn(BaseModel):
    """批量保存：覆盖式写入（同 page_scope 更新 label；空 label 删除映射）"""
    project_id: int
    items: list[PageScopeLabelItemIn]


# ============ UiElement UI 元素库 ============
class UiElementCreate(BaseModel):
    project_id: int
    page_scope: str
    element_key: str
    strategies: dict[str, Any] = {}
    description: str | None = None


class UiElementUpdate(BaseModel):
    page_scope: str | None = None
    element_key: str | None = None
    strategies: dict[str, Any] | None = None
    description: str | None = None


class UiElementItemIn(BaseModel):
    """批量导入单行（承接 locator JSON 的 {key: {策略字段, description}} 展开）"""
    element_key: str
    strategies: dict[str, Any] = {}
    description: str | None = None


class UiElementBatchIn(BaseModel):
    """按页面域批量导入元素（覆盖式：同 key 更新 strategies，新 key 插入）"""
    project_id: int
    page_scope: str
    items: list[UiElementItemIn]


class UiElementOut(ORMBase, AuditMixin):
    id: int
    project_id: int
    page_scope: str
    element_key: str
    strategies: dict[str, Any] = {}
    description: str | None = None
    updated_at: datetime | None = None
    updated_by: int | None = None
    updated_by_name: str | None = None


# ============ CustomAction 自定义 UI 动作 ============
class CustomActionCreate(BaseModel):
    project_id: int
    name: str
    description: str | None = None
    script: str


class CustomActionUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    script: str | None = None


class CustomActionOut(ORMBase, AuditMixin):
    id: int
    project_id: int
    name: str
    description: str | None = None
    script: str
    updated_at: datetime | None = None
    updated_by: int | None = None
    updated_by_name: str | None = None


# ============ 文件中心：批量删除 ============
class FileBatchDeleteRequest(BaseModel):
    """批量删除条件（AND 组合；至少传一个条件，dry_run=True 仅统计预览）"""
    project_id: int
    ids: list[int] | None = None
    category_id: int | None = None
    name_contains: str | None = None
    content_type_prefix: str | None = None
    created_by: int | None = None
    created_after: datetime | None = None
    created_before: datetime | None = None
    dry_run: bool = True


# ============ UiActionDoc UI 动作用法文档 ============
class UiActionDocUpsert(BaseModel):
    """upsert 一条项目级用法文本（usage_text 传空串 = 删除覆盖，回落内置说明）"""
    project_id: int
    usage_text: str


class UiActionDocOut(ORMBase, AuditMixin):
    id: int
    project_id: int
    action_key: str
    usage_text: str
    updated_at: datetime | None = None
    updated_by: int | None = None
    updated_by_name: str | None = None


# ============ FileCategory 文件分类 ============
class FileCategoryCreate(BaseModel):
    project_id: int
    parent_id: int | None = None
    name: str
    sort_order: int = 0


class FileCategoryUpdate(BaseModel):
    name: str | None = None
    parent_id: int | None = None
    sort_order: int | None = None


class FileCategoryOut(ORMBase, AuditMixin):
    id: int
    project_id: int
    parent_id: int | None = None
    name: str
    sort_order: int = 0


# ============ TestFile 测试文件 ============
class FileUpdateRequest(BaseModel):
    """重命名 / 改分类"""
    name: str | None = None
    category_id: int | None = None


class FileOut(ORMBase, AuditMixin):
    id: int
    project_id: int
    category_id: int | None = None
    name: str
    original_name: str
    content_type: str = "application/octet-stream"
    size: int = 0
    sha256: str
    storage_path: str
    ref_count: int = 1
    updated_at: datetime | None = None
    updated_by: int | None = None
    updated_by_name: str | None = None


# ============ DataSet 数据集（行数据承载各节点入参配置，单套语义） ============
class DataSetCreate(BaseModel):
    project_id: int
    case_id: int  # 归属用例（1:N 隔离）
    name: str
    description: str | None = None


class DataSetUpdate(BaseModel):
    name: str | None = None
    description: str | None = None


# 数据集行内单节点入参配置保存（整体替换该节点的 params）
class DataSetNodeConfigSave(BaseModel):
    node_id: str
    params: dict[str, Any] = {}       # {"body": {路径: spec}, "headers": {头名: spec}}


class DataSetRowOut(ORMBase):
    id: int
    dataset_id: int
    row_index: int
    data: dict[str, Any] = {}
    # sheet 展示元数据（2026-10-27 sheet 化）：历史行 label 为 NULL → 出参归一为
    # Sheet{row_index}（与运行时回退一致），读取方零改动拿到具体标签
    label: str | None = None
    field_desc: dict[str, str] | None = None
    field_order: list[str] | None = None

    @model_validator(mode="after")
    def _sheet_meta_defaults(self) -> "DataSetRowOut":
        if not self.label:
            self.label = f"Sheet{self.row_index}"
        self.field_desc = self.field_desc or {}
        self.field_order = self.field_order or []
        return self


# 数据集参数视图：按用例 DAG 节点组织（节点 tab 数据源）。
# fields 为该节点接口的字段定义（入参路径下拉）；productions 为该节点静态产出
# （参数路径 ∪ 末段别名 ∪ 提取名，前端引用下拉数据源）；edges 供前端算上游。
class DatasetNodeView(BaseModel):
    node_id: str
    label: str = ""
    api_id: int | None = None
    api_name: str = ""
    fields: list[dict[str, Any]] = []
    params: dict[str, Any] = {}
    productions: list[str] = []


class DatasetParamsViewOut(BaseModel):
    dataset_id: int
    case_id: int
    nodes: list[DatasetNodeView] = []
    edges: list[dict[str, Any]] = []
    orphan_node_ids: list[str] = []  # 行内已配置但画布已删的节点（提示清理）


class DataSetOut(ORMBase, AuditMixin):
    id: int
    project_id: int
    case_id: int
    name: str
    description: str | None = None
    rows: list[DataSetRowOut] = []  # 多行=多变体（绑定执行=全 sheet 展开；执行面板可单发指定行）
    bound: bool = False  # 是否在用例执行集内（多选绑定，整组替换）
    updated_at: datetime | None = None
    updated_by: int | None = None
    updated_by_name: str | None = None


# ============ 轻量契约（原裸 dict 出参） ============
class SimpleUserOut(BaseModel):
    """筛选下拉用轻量用户：仅 id 与显示名"""
    id: int
    name: str


class AvatarOut(BaseModel):
    """按用户 ID 查头像的响应"""
    avatar: str | None = None
    name: str


# ============ 报告导出要素自选（单条 CSV fields Query / 批量导出 body 共用白名单） ============
class ReportBatchExportIn(BaseModel):
    """批量导出报告入参：ids 勾选的执行记录；fields 要素自选（空=全量：请求/响应/断言/提取）"""
    ids: list[int]
    fields: list[str] | None = None


# ============ 数据集 Excel 导出自选清单 ============
class DataSetExcelExportIn(BaseModel):
    """Excel 导出自选清单：selected = {"sheet名": [字段, ...]}（缺省 = 全部平铺字段）"""
    selected: dict[str, list[str]] | None = None


# ============ API 密钥（外部触发） ============
class ApiKeyCreate(BaseModel):
    """创建密钥请求：用途名 + 归属项目"""
    project_id: int
    name: str = Field(min_length=1, max_length=100, description="用途名，如 jenkins-nightly")


class ApiKeyOut(ORMBase):
    """密钥列表项：只有前缀可辨识，明文/哈希均不回显"""
    id: int
    project_id: int
    name: str
    key_prefix: str
    last_used_at: datetime | None = None
    created_at: datetime | None = None
    created_by: int | None = None
    created_by_name: str | None = None


class ApiKeyCreatedOut(ApiKeyOut):
    """创建响应：附明文 api_key——仅此一次返回，关闭弹窗后不可再查"""
    api_key: str


# ============ AI 用例生成（browser-use） ============
class LlmConfigIn(BaseModel):
    """项目级 LLM 配置（一项目一配置，覆盖式保存）

    api_key 仅在需要更换时传入：更新时缺省表示保留原 Key（掩码回显不可逆）；首次创建必填。"""
    provider: str = Field(default="deepseek", max_length=30, description="deepseek / openai_compatible")
    model_name: str = Field(default="deepseek-chat", max_length=100, description="模型名")
    base_url: str = Field(default="https://api.deepseek.com/v1", max_length=200, description="OpenAI 兼容 API 地址")
    api_key: str | None = Field(default=None, description="API Key（调用凭据；更新时缺省=保留原值）")
    enabled: bool = True


class LlmConfigOut(BaseModel):
    """LLM 配置出参：api_key 只回显尾 4 位（sk-****abcd），防止前端泄露"""
    id: int
    project_id: int
    provider: str
    model_name: str
    base_url: str
    api_key_masked: str
    enabled: bool
    updated_at: datetime | None = None


class AiGenerationCreateIn(BaseModel):
    """发起 AI 用例生成：自然语言任务 + 探索入口环境"""
    task: str = Field(min_length=2, max_length=2000, description="自然语言测试任务，可含登录账号等敏感信息")
    env_id: int = Field(description="探索入口环境（取 base_url 作为首页）")
    case_name: str | None = Field(default=None, max_length=200, description="可选：指定生成用例名（缺省由 Agent 命名）")
    mode: str = Field(default="explore", description="生成模式：explore 浏览器探索（默认）/ codegen 脚本转化")
    script: str | None = Field(default=None, max_length=200_000,
                               description="codegen 模式：playwright codegen 录制的 py 脚本全文")


class AiGenerationOut(ORMBase):
    """生成记录出参：result 为 Agent 结构化输出快照（步骤/元素/数据字段）"""
    id: int
    project_id: int
    env_id: int | None = None
    mode: str = "explore"
    status: str
    task: str
    case_name: str | None = None
    result: dict | None = None
    trace_json: dict | None = None  # 探索轨迹（每步目标/动作/结果/错误，成败都存）
    error: str | None = None
    steps_used: int | None = None
    duration_s: int | None = None
    case_id: int | None = None
    case_confirmed: bool = False  # 关联草稿用例是否已转正（列表/详情回填，前端按钮态）
    created_at: datetime | None = None
