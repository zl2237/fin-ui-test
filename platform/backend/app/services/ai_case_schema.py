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


from typing import Literal  # noqa: F401  兼容旧引用

PROMPT_TEMPLATE = """你是资深 UI 自动化测试工程师。请操控浏览器完成下面的测试任务，探索真实页面后，输出一份**可机器复放的结构化测试脚本**。

# 测试任务
{task}

# 被测系统
入口地址：{base_url}（如需登录，任务描述中可能给出账号密码；未给出时可尝试常见测试凭据或跳过需要登录的环节）
**登录由平台在执行时自动完成**（环境配置会注入会话/自动登录），所以输出的用例从「已登录」状态开始：
探索时你可以先自行登录进入系统，但**记录步骤时不要包含任何登录动作**——不要 goto 登录页、
不要填用户名/密码等登录表单。仅当任务本身就是在测试登录功能时才允许包含登录步骤。

# 输出要求（严格遵守）
1. steps 是一份**线性、可复放**的完整脚本，不是探索记录。读者是"不懂页面的执行器"。
2. action 仅允许：goto / click / fill / select_option / check / press / wait / screenshot。
3. 第一步必须是 goto；最后一步必须是 screenshot（作为结果证据）。
4. 每个交互步骤（click/fill/select_option/check）必须给出：page_scope（页面域英文标识）、
   element_key（snake_case 英文键）、element_desc（中文说明）、至少一个定位候选
   （css / xpath / text / placeholder，从你实际操作时的真实 DOM 取）。
5. 输入内容属于测试数据（用户名/密码/检索词/表单字段）的 fill 步骤：必须填 data_field
   （snake_case 字段名），真实示例值放 dataset_fields，step 的 value 留空；
   固定流程值（如点"提交"按钮）不需要 data_field。
6. goto 步骤给完整 URL；wait 用于页面加载等待（value=毫秒数）；select_option 给 values 列表。
7. page_scope 按业务页面划分（如 login / dashboard / order_list），并在 scopes 里给中文名。
8. 所有 description/说明用中文；case_name 以「{case_name_hint}」开头命名。
9. 不要虚构你没有在页面上真实操作过的元素；定位候选必须是你在页面上验证可用的。
10. 默认剔除登录步骤（见上「被测系统」说明）：第一个记录的步骤应该是登录成功后进入业务页面的动作。"""
