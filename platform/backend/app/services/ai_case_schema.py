"""AI 用例生成的共享契约：结构化输出模型 + Prompt 模板。

本模块被两个进程共用，必须保持零重依赖（仅 pydantic）：
- 平台进程（fastapi venv）：校验子进程输出 → 映射落库（ai_case_generator.py）
- 探索进程（browser-use 独立 venv）：作为 Agent output_model_schema（scripts/browser_use_runner.py）

平台 fastapi 0.115.6 锁死 starlette<0.42，而 browser-use 1.0 死锁
mcp==2.3.0（要求 starlette>=0.48）——两者不可同 venv 共存，故拆双进程。
"""
from typing import Literal

from pydantic import BaseModel, Field

ALLOWED_ACTIONS = ("goto", "click", "fill", "select_option", "check", "press",
                   "wait", "screenshot")

# ============ 登录策略（按环境是否注入登录态二选一，平台侧 format 时拼进模板） ============
# 注入版（默认目标态）：探索浏览器与运行时会话同源（EnvTokenCache / API 登录），
# AI 省掉登录环节的步骤开销，且记录的页面状态与转正后的执行环境一致；
# 被重定向到登录页 = 注入失效，如实报失败而不是自行登录（自行登录的会话与运行时不同源，
# 录出的定位/页面状态在执行时会漂移——用例 308 教训）
LOGIN_POLICY_INJECTED = """入口地址：{base_url}。
**系统已为你的浏览器注入环境登录态**：打开入口地址即处于已登录状态，全程**禁止任何登录动作**——
不要 goto 登录页、不要填写用户名/密码、不要点击登录/登出按钮。
若页面被重定向到登录页，说明登录态注入失效：**如实判定本次探索失败**（说明「登录态失效」），
不要尝试自行登录。仅当任务本身就是测试登录功能时才允许包含登录步骤。"""

# 回退版（环境未配 inject_token_cookie / 登录态获取失败）：保留旧行为
LOGIN_POLICY_FALLBACK = """入口地址：{base_url}（如需登录，任务描述中可能给出账号密码；未给出时可尝试常见测试凭据或跳过需要登录的环节）
**登录由平台在执行时自动完成**（环境配置会注入会话/自动登录），所以输出的用例从「已登录」状态开始：
探索时你可以先自行登录进入系统，但**记录步骤时不要包含任何登录动作**——不要 goto 登录页、
不要填用户名/密码等登录表单。仅当任务本身就是在测试登录功能时才允许包含登录步骤。"""

PROMPT_TEMPLATE = """你是资深 UI 自动化测试工程师。请操控浏览器完成下面的测试任务，探索真实页面后，输出一份**可机器复放的结构化测试脚本**。

# 测试任务
{task}

# 被测系统
{login_policy}

# 输出要求（严格遵守）
1. steps 是一份**线性、可复放**的完整脚本，不是探索记录。读者是"不懂页面的执行器"。
2. action 仅允许：goto / click / fill / select_option / check / press / wait / screenshot。
3. 第一步必须是 goto；最后一步必须是 screenshot（作为结果证据）。
4. 每个交互步骤（click/fill/select_option/check）必须给出：page_scope（页面域英文标识）、
   element_key（snake_case 英文键）、element_desc（中文说明）、至少 1 个定位候选
   （css / xpath / text / placeholder，从你实际操作时的真实 DOM 取），**能取到时给 2~3 个
   不同类型的候选**（执行器按序回退重试，多候选能显著降低复放失败率）。
5. 定位候选必须稳定：优先 placeholder / text / aria-label / data-testid / name 等**带业务
   语义**的定位；**禁止** :nth-of-type(:nth-child)、链式兄弟组合器（~ / +）、深层纯结构
   路径（如 div>div>div>span）这类脆弱 CSS——页面结构稍有变化即失效（已造成过线上复放失败）。
   不得不写 css/xpath 时，锚点必须是可见文本、placeholder 或业务属性。
6. 输入内容属于测试数据（用户名/密码/检索词/表单字段）的 fill 步骤：必须填 data_field
   （snake_case 字段名），真实示例值放 dataset_fields，step 的 value 留空；
   固定流程值（如点"提交"按钮）不需要 data_field。
7. goto 步骤给完整 URL；wait 用于页面加载等待（value=毫秒数）；select_option 给 values 列表，
   且 element 必须指向**下拉触发器**（el-select 的输入框/占位元素），**不要**指向展开后的
   选项元素——执行器会自动点开触发器再按 values 点选项（选项元素在面板收起后不可点）。
8. page_scope 按业务页面划分（如 login / dashboard / order_list），并在 scopes 里给中文名。
9. 所有 description/说明用中文；case_name 以「{case_name_hint}」开头命名。
10. 不要虚构你没有在页面上真实操作过的元素；定位候选必须是你在页面上验证可用的。
11. 默认剔除登录步骤（见上「被测系统」说明）：第一个记录的步骤应该是登录成功后进入业务页面的动作。
12. **展开/折叠类切换按钮**（汉堡菜单、折叠面板、"展开筛选"箭头等）的 click 步骤：必须填
   skip_if_visible——值是**切换后应出现的元素**的定位候选（如展开菜单后可见的"任务中心"
   菜单项 {{"text": "任务中心"}}）。执行时该元素已可见则跳过点击（新会话的菜单/面板
   默认状态可能与探索时相反，盲目点击会把它折叠，后续步骤全崩——已造成过线上复放失败）。
13. **操作发生在弹窗/浮层内时**（如"更多筛选"弹窗、对话框、抽屉）：必须把**打开弹窗的步骤**
   一并录进用例（点击触发按钮的 click 步骤），再录弹窗内的操作步骤。漏录打开步骤会让
   执行器在主页面直接操作，元素找不到（已造成过线上复放失败）。"""

# ============ 转化模式提示词（codegen 脚本 → 平台用例；纯文本任务，不走浏览器） ============
# 与探索模板的差异：输入是「真实发生过的操作记录」，不存在页面状态漂移问题；
# 核心要求是①语义化定位改写（codegen 的结构化 selector 易碎）②保留原始 selector 兜底
# （执行器候选链回退）③登录步骤剔除（codegen 录了手动登录，平台执行时自动注入登录态）。
CODEGEN_PROMPT_TEMPLATE = """你是资深 UI 自动化测试工程师。下面是 playwright codegen 录制的操作脚本（真实发生过的用户操作），请把它转化成一份**可机器复放的结构化测试脚本**。

# codegen 脚本（已脱敏）
```python
{script}
```

# 转化要求（严格遵守）
1. steps 是**线性脚本**，一一对应 codegen 里的每个交互动作（goto/click/fill/select_option/check/press），不要遗漏、不要发明没录到的动作。
2. action 仅允许：goto / click / fill / select_option / check / press / wait / screenshot。
3. 第一步必须是 goto；最后一步必须是 screenshot（作为结果证据）。
4. **定位候选语义化改写**（本任务的核心价值）：codegen 的 selector 是录制时的 DOM 结构快照，页面稍改即失效。每个交互步骤给 2~3 个候选，优先级：
   - 优先：text（可见文本）/ placeholder / 业务语义 css（#id、data-testid、aria-label）
   - 必带：codegen 原始 selector 原样放进 css 或 xpath 字段（兜底候选，语义化候选失效时执行器自动回退）
   - 禁止：:nth-of-type(:nth-child)、链式兄弟组合器（~ / +）等纯结构选择器作为唯一候选。
5. 登录步骤（填账号密码、点登录按钮）**必须剔除**——平台执行时会自动注入登录态，用例从登录后的业务页面开始。
6. 输入内容属于测试数据（检索词/表单字段）的 fill 步骤：必须填 data_field（snake_case），真实示例值放 dataset_fields，step 的 value 留空；固定流程值不填。
7. goto 步骤给完整 URL；select_option 给 values 列表，element 指向下拉触发器（非展开后的选项元素）。
8. page_scope 按业务页面划分（如 order_list / order_detail，英文 snake_case），scopes 里给中文名。
9. 所有 description 用中文；case_name 以「{case_name_hint}」开头命名。
10. 保留 codegen 中出现的 wait_for_url / wait_for_selector 语义：转成 wait 步骤（value=毫秒）或省略（执行器自带等待）。"""


class GeneratedStep(BaseModel):
    description: str = Field(description="步骤中文说明，如：在用户名输入框填入 admin")
    action: Literal["goto", "click", "fill", "select_option", "check", "press",
                    "wait", "screenshot"] = Field(description="动作类型（仅限以上八种）")
    page_scope: str = Field(description="元素所属页面域英文标识，snake_case，如 login / order_list")
    url: str | None = Field(default=None, description="goto 动作：完整 URL")
    element_key: str | None = Field(default=None, description="元素英文键 snake_case，如 username_input（交互步骤必填）")
    element_desc: str | None = Field(default=None, description="元素中文说明，如：登录表单用户名输入框")
    css: str | None = Field(default=None, description="CSS 选择器候选")
    xpath: str | None = Field(default=None, description="XPath 候选")
    text: str | None = Field(default=None, description="可见文本候选（get_by_text）")
    placeholder: str | None = Field(default=None, description="占位文本候选（get_by_placeholder）")
    value: str | None = Field(default=None, description="fill 的输入值 / press 的按键 / wait 的毫秒数")
    values: list[str] | None = Field(default=None, description="select_option 的选项值列表")
    data_field: str | None = Field(default=None,
                                   description="数据驱动字段名（snake_case）：输入内容属于测试数据（账号/密码/检索词等）时必填，"
                                               "示例值写入 dataset_fields；固定流程值（如点菜单）不填")
    skip_if_visible: dict | None = Field(default=None,
                                         description="状态守卫（仅展开/折叠类切换按钮的 click 必填）：切换后应出现的元素的"
                                                     "定位候选 {css/xpath/text/placeholder: 值}，执行时该元素已可见则跳过点击")


class GeneratedScope(BaseModel):
    scope: str = Field(description="页面域英文标识 snake_case")
    zh: str = Field(description="页面域中文名，如 登录页 / 订单列表页")


class GeneratedCase(BaseModel):
    case_name: str = Field(description="用例名（中文，≤50字，如：登录功能冒烟-正确凭据）")
    description: str = Field(description="用例中文描述（一句话说明覆盖场景）")
    scopes: list[GeneratedScope] = Field(description="涉及的页面域清单（scope + 中文名）")
    steps: list[GeneratedStep] = Field(description="线性步骤序列（可复放的完整脚本，含 goto 开头与结尾 screenshot）")
    dataset_fields: dict[str, str] = Field(default_factory=dict,
                                           description="数据驱动字段：{字段名: 示例值}；无测试数据时为空对象")
