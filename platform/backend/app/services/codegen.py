"""Playwright codegen 脚本处理：格式校验 + 密码脱敏 + 录制命令模板。

转化模式（2026-12-29 定案）的数据源前置处理。codegen 是本地 GUI 录制工具
（playwright codegen --target python -o xxx.py <URL>），录完的脚本是
「真实发生过的操作」，AI 只做格式转化——不存在探索模式的「漏录展开弹窗/
点错控件/页面状态漂移」问题（用例 #311 复放失败的根因全在这族）。

职责边界：
- validate_codegen_script：识别 Playwright codegen 产物特征，不合格拒收
  （防垃圾文本进 LLM 浪费 token）。async def + page.goto/page.click 等 API 特征。
- sanitize_codegen_script：登录密码脱敏。codegen 会把手动登录时 fill 的密码
  明文录进脚本——按「密码 input → fill 值」启发式替换为占位符，脱敏后脚本才
  入库/喂 AI。密码字段识别：input[type=password] / selector 含 password/pwd
  关键词 / 中文「密码」（按密码词命中即脱敏，宁过匆漏）。
- build_codegen_command：平台前端展示的录制命令模板（复制即用，自动带环境
  URL 与输出文件名）。
"""
import re

# codegen 产物的必要特征（Python async 版）：async 函数
_ASYNC_DEF_PATTERN = re.compile(r"async\s+def\s+\w+\s*\(")
# 动作特征（出现任一即可判定为 codegen 风格脚本）
_ACTION_PATTERN = re.compile(
    r"\bpage\s*\.\s*(goto|click|fill|dblclick|press|check|uncheck|select_option|"
    r"set_input_files|get_by_role|get_by_text|get_by_label|get_by_placeholder|"
    r"locator|wait_for_url|wait_for_selector)\s*\(")

# 密码字段识别：selector 含中英文密码关键词，或 input[type=password]
_PASSWORD_SELECTOR = re.compile(
    r"(input\s*\[\s*type\s*=\s*[\"']?password|\b(?:password|passwd|pwd)\b|密码)", re.IGNORECASE)

# fill 两种形态分别匹配（混在一条正则里直调形态会把选择器当链式目标匹配失败）：
# 链式 page.get_by_xxx("...").fill("值") / page.locator("...").fill("值")
_CHAINED_FILL = re.compile(
    r"(?P<head>^[ \t]*page\s*\.\s*(?:get_by_\w+|locator)\s*\(.*?\)"
    r"(?:\s*\.\s*(?:first|last|nth\s*\(\s*\d+\s*\)))*"
    r"\s*\.\s*fill\s*\(\s*)"
    r"(?P<quote>[\"'])(?P<value>(?:\\.|(?!(?P=quote)).)*?)(?P=quote)\s*\)",
    re.MULTILINE | re.DOTALL)
# 直调 page.fill("selector", "值")（手写脚本常见）
_DIRECT_FILL = re.compile(
    r"(?P<head>^[ \t]*page\s*\.\s*fill\s*\(\s*)"
    r"(?P<sel_q>[\"'])(?P<sel>(?:\\.|(?!(?P=sel_q)).)*?)(?P=sel_q)\s*,\s*"
    r"(?P<quote>[\"'])(?P<value>(?:\\.|(?!(?P=quote)).)*?)(?P=quote)\s*\)",
    re.MULTILINE)

MASK = "__PASSWORD__"


def validate_codegen_script(script: str) -> str | None:
    """校验脚本是否为 Playwright codegen 产物。返回 None 表示合法，否则返回拒收原因。"""
    text = (script or "").strip()
    if len(text) < 40:
        return "脚本过短：请粘贴 playwright codegen 录制产物（py 文件全文）"
    if not _ASYNC_DEF_PATTERN.search(text):
        return "未识别到 codegen 特征（async def 入口）：请用 playwright codegen --target python 录制"
    if not _ACTION_PATTERN.search(text):
        return "未识别到任何 page 动作（goto/click/fill 等）：脚本为空或非 codegen 产物"
    return None


def sanitize_codegen_script(script: str) -> tuple[str, int]:
    """密码脱敏：密码 input 的 fill 值替换为占位符。返回 (脱敏后脚本, 替换处数)。

    宁过匆漏：selector 含密码关键词的 fill 一律脱敏（codegen 的
    get_by_placeholder("密码") / locator('input[type=password]') 等形态都能命中）。
    """
    count = 0

    def _mask(head: str, quote: str, selector_part: str = "") -> str:
        nonlocal count
        count += 1
        return f"{head}{selector_part}{quote}{MASK}{quote})"

    def _chained_repl(m: re.Match) -> str:
        if _PASSWORD_SELECTOR.search(m.group("head")):
            return _mask(m.group("head"), m.group("quote"))
        return str(m.group(0))

    def _direct_repl(m: re.Match) -> str:
        if _PASSWORD_SELECTOR.search(m.group("sel")):
            selector_part = f"{m.group('sel_q')}{m.group('sel')}{m.group('sel_q')}, "
            return _mask(m.group("head"), m.group("quote"), selector_part)
        return str(m.group(0))

    masked = _CHAINED_FILL.sub(_chained_repl, script)
    masked = _DIRECT_FILL.sub(_direct_repl, masked)
    return masked, count


def build_codegen_command(base_url: str, output_name: str = "recorded.py") -> str:
    """前端展示的录制命令模板（复制即用）。输出文件名可带业务语义。"""
    return f"playwright codegen --target python -o {output_name} {base_url}"
