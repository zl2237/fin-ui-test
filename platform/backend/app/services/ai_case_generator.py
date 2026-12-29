"""AI 用例生成服务：browser-use Agent 探索站点 → 平台结构化用例资产落库。

架构（2026-12-25 定案，进程隔离）：平台 venv 与 browser-use venv 依赖不可共存
（fastapi 0.115.6 锁 starlette<0.42，browser-use 1.0 死锁 mcp==2.3.0 要求
starlette>=0.48），故探索环节拆到独立 venv 子进程：

    平台进程（本模块）                    探索子进程（scripts/browser_use_runner.py）
    ┌────────────────────┐   payload    ┌──────────────────────────┐
    │ 建 AiGenerationRecord │ ──────────→ │ browser-use Agent 探索站点 │
    │ thread 等待子进程      │ ←────────── │ 结构化输出 JSON            │
    │ 校验输出→映射落库      │   结果JSON   └──────────────────────────┘
    └────────────────────┘

落库映射（平台契约见 models/UiStep 词表）：
- 画布节点 = 页面域（page_scope），节点内 ui_params.steps 动作组；
- 元素一律入元素库（project_id + page_scope + element_key 唯一，复用优先），
  步骤用 element_id 引用；
- 数据驱动：fill 步骤带 data_field 的，value 写 ${base.字段}，值落 DataSet 行
  （label=base，bound=True 进执行集）。
生成用例一律 draft（case_status），转正前执行入口拒绝（见 execution_launcher）。
"""
import json
import os
import subprocess
import threading
import time
import tempfile
import traceback
from pathlib import Path

from .. import models
from ..database import SessionLocal
from .ai_case_schema import (CODEGEN_PROMPT_TEMPLATE, LOGIN_POLICY_FALLBACK,
                             LOGIN_POLICY_INJECTED, PROMPT_TEMPLATE,
                             GeneratedCase)  # noqa: F401  GeneratedCase 供类型引用

# 探索子进程解释器：优先环境变量 BROWSER_USE_PYTHON，缺省取仓库同级
# browser-use 项目 venv（d:/CODE/PyCharm/pythonProject/browser-use/.venv）
_REPO_ROOT = Path(__file__).resolve().parents[5]  # .../platform/backend/app/services → pythonProject（项目根的上一级）


def _runner_python() -> Path:
    """探索子进程解释器，按序探测：环境变量 BROWSER_USE_PYTHON →
    仓库同级 browser-use 项目 venv（本地开发）→ /opt/browser-use/.venv（服务器标准安装位）。
    Windows venv 布局为 Scripts/，posix 为 bin/。"""
    env = os.getenv("BROWSER_USE_PYTHON", "").strip()
    if env:
        return Path(env)
    bindir = "Scripts" if os.name == "nt" else "bin"
    exe = "python.exe" if os.name == "nt" else "python"
    candidates = [
        _REPO_ROOT / "browser-use" / ".venv" / bindir / exe,
        Path("/opt/browser-use/.venv") / bindir / exe,
    ]
    for c in candidates:
        if c.exists():
            return c
    return candidates[0]


def _locate_runner_script() -> Path:
    return Path(__file__).resolve().parents[2] / "scripts" / "browser_use_runner.py"


def _find_chrome_binary() -> str | None:
    """探索用 Chrome 二进制探测：环境变量 BROWSER_USE_CHROME → playwright 浏览器缓存。
    服务器（无桌面 Chrome）的 browser-use 1.x 走裸 CDP，必须有可执行浏览器；
    playwright 缓存里的 chromium（UI 引擎同款）即满足。找不到返回 None（交给 browser-use 自探测）。"""
    env = os.getenv("BROWSER_USE_CHROME", "").strip()
    if env:
        return env
    import glob
    patterns = [
        str(Path.home() / ".cache" / "ms-playwright" / "chromium-*" / "chrome-linux*" / "chrome"),
        str(Path(os.getenv("LOCALAPPDATA", "")) / "ms-playwright" / "chromium-*" / "chrome-linux*" / "chrome"),
    ]
    for pat in patterns:
        hits = sorted(glob.glob(pat))
        if hits:
            return hits[-1]  # 版本号最高的那个
    return None


# 后台执行 ====================================================================

# 进行中的探索子进程（record_id → Popen）：取消任务时据此杀进程，防烧 token
_RUNNING_PROCS: dict[int, "subprocess.Popen[str]"] = {}


def cancel_generation(record_id: int) -> bool:
    """终止探索子进程。返回是否杀掉了活着的进程（记录不存在/已结束返回 False）"""
    proc = _RUNNING_PROCS.get(record_id)
    if proc is None or proc.poll() is not None:
        return False
    proc.kill()
    return True


def _parse_trace(stdout: str | None) -> dict | None:
    """从子进程 stdout 解析 ##AI_TRACE_JSON## 行（探索轨迹，成功失败都可能存在）"""
    if not stdout:
        return None
    for line in reversed(stdout.splitlines()):
        if line.startswith("##AI_TRACE_JSON##"):
            raw = line[len("##AI_TRACE_JSON##"):].strip()
            try:
                trace = json.loads(raw)
                return trace if trace.get("steps") else None
            except (ValueError, json.JSONDecodeError):
                return None
    return None


def launch_generation(record_id: int) -> None:
    """发起后台生成（非阻塞）：线程内驱动子进程探索 + 平台侧落库"""
    threading.Thread(target=_run_generation, args=(record_id,), daemon=True,
                     name=f"ai-gen-{record_id}").start()


def _resolve_inject_cookie(env, base_url: str) -> dict | None:
    """取环境登录态（与 UI 运行时同源：EnvTokenCache → 空缓存 API shared 登录兜底），
    供探索浏览器注入——AI 不再自己摸索登录（省步骤），且探索时的会话/页面状态与
    转正后的执行环境一致（两者不同源会录出漂移的定位，用例 308 复放失败教训）。
    环境未配 inject_token_cookie 或登录失败返回 None（探索回退自行登录）。"""
    cfg = (getattr(env, "browser_config", None) or {}) if env else {}
    cookie_name = cfg.get("inject_token_cookie") if isinstance(cfg, dict) else None
    if not cookie_name or not base_url:
        return None
    try:
        from .runtime_service import build_http_client
        from .runtime_service import login as api_login
        from .token_cache import EnvTokenCache
        token = EnvTokenCache.get(env.id)
        if not token:
            api_login(build_http_client(env), env)
            token = EnvTokenCache.get(env.id)
        return {"name": cookie_name, "value": token, "url": base_url} if token else None
    except Exception as e:  # noqa: BLE001 登录态不可用降级为自行登录探索
        print(f"[AI生成] 环境登录态获取失败（探索将自行登录）: {type(e).__name__}: {e}")
        return None


def _run_generation(record_id: int) -> None:
    db = SessionLocal()
    t0 = time.monotonic()
    payload_path = None
    try:
        record = db.get(models.AiGenerationRecord, record_id)
        if record is None or record.status != "running":
            return
        env = record.env
        llm = db.query(models.LlmConfig).filter(
            models.LlmConfig.project_id == record.project_id,
            models.LlmConfig.enabled.is_(True)).first()
        if llm is None:
            raise ValueError("项目未配置可用的大模型，请先在「模型配置」中添加并启用")
        base_url = (env.base_url if env else "") or ""
        if not base_url:
            raise ValueError("绑定环境缺少 base_url，无法确定探索入口")
        bu_python = _runner_python()
        if not bu_python.exists():
            raise RuntimeError(
                f"browser-use 探索解释器不存在：{bu_python}。"
                "请配置环境变量 BROWSER_USE_PYTHON 指向安装了 browser-use 的 python 解释器")

        # 登录态注入（与运行时会话同源）+ 对应的提示词登录策略段
        inject_cookie = _resolve_inject_cookie(env, base_url)
        login_policy = (LOGIN_POLICY_INJECTED if inject_cookie else LOGIN_POLICY_FALLBACK).format(
            base_url=base_url)
        task_prompt = PROMPT_TEMPLATE.format(
            task=record.task, login_policy=login_policy,
            case_name_hint=record.case_name or "AI生成")
        fd, payload_path = tempfile.mkstemp(suffix=".json", prefix="ai_gen_")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"task_prompt": task_prompt,
                       "model_name": llm.model_name,
                       "base_url": llm.base_url,
                       "headless": True,
                       "inject_cookie": inject_cookie,
                       "chrome_path": _find_chrome_binary()}, f, ensure_ascii=False)

        proc: subprocess.Popen[str] = subprocess.Popen(
            [str(bu_python), str(_locate_runner_script()), payload_path],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            encoding="utf-8", errors="replace",
            cwd=str(Path(bu_python).parent.parent),  # browser-use venv 根：其 .env（若有）生效
            env={**os.environ, "DEEPSEEK_API_KEY": llm.api_key})  # Key 走环境变量，不落盘
        _RUNNING_PROCS[record_id] = proc
        stdout_text: str | None = None
        try:
            # 探索上限 30 分钟，防任务失控烧 token；超时杀进程让 wait 返回非零路径
            stdout, stderr = proc.communicate(timeout=1800)
            stdout_text = stdout
        except subprocess.TimeoutExpired:
            proc.kill()
            stdout_text = proc.communicate()[0]  # 被杀进程的部分 stdout 里可能带已有轨迹
            raise RuntimeError("探索超 30 分钟上限，已被平台强制终止（可优化提示词后重试）")
        finally:
            _RUNNING_PROCS.pop(record_id, None)
        if proc.returncode != 0:
            # 取消（cancel 接口 kill）也会走到这里：状态已被接口改为 cancelled，except 分支会跳过
            raise RuntimeError(f"探索子进程异常退出（exit={proc.returncode}）：{(stderr or '')[-800:]}")

        result_line = None
        for line in reversed((stdout or "").splitlines()):
            if line.startswith("##AI_RESULT_JSON##"):
                result_line = line[len("##AI_RESULT_JSON##"):].strip()
                break
        if not result_line:
            raise RuntimeError(f"探索子进程未返回结果 JSON：stdout 尾部 {(stdout or '')[-300:]}")
        outcome = json.loads(result_line)
        if not outcome.get("ok"):
            raise RuntimeError(f"Agent 探索失败：{outcome.get('error')}")

        parsed = GeneratedCase.model_validate(outcome["data"])
        case = _map_to_platform_case(db, record, parsed)
        db.commit()
        record.status = "success"
        record.case_name = parsed.case_name
        record.case_id = case.id
        record.result = json.loads(parsed.model_dump_json())
        record.trace_json = _parse_trace(stdout_text)
        record.steps_used = outcome.get("steps_used") or len(parsed.steps)
        record.duration_s = outcome.get("duration_s") or int(time.monotonic() - t0)
        db.commit()
    except Exception as e:  # 任何失败都落库留痕，前端轮询可见
        db.rollback()
        try:
            record = db.get(models.AiGenerationRecord, record_id)
            # 取消走 cancel 接口（先置 cancelled 再杀进程）；这里只为仍在 running 的失败收尾，
            # 防止 kill 后的「异常退出」把 cancelled 覆盖成 failed
            if record is not None:
                # 已有的探索轨迹（即使中途被杀）也存档，回答「失败在哪一步」
                trace = _parse_trace(stdout_text if "stdout_text" in locals() else None)
                if trace:
                    record.trace_json = trace
                if record.status == "running":
                    record.status = "failed"
                    record.error = f"{e}"[:2000]
                    record.duration_s = int(time.monotonic() - t0)
                db.commit()
        except Exception:
            traceback.print_exc()
    finally:
        if payload_path:
            try:
                os.unlink(payload_path)
            except OSError:
                pass
        db.close()


# 转化模式 ====================================================================
# codegen 脚本 → 平台用例（2026-12-29 定案）：纯 LLM 文本转化，不走 browser-use
# 子进程——脚本是「真实发生过的操作」，无页面状态漂移问题，成本低一个量级。

def _call_llm_json(llm, prompt: str) -> dict:
    """OpenAI 兼容 chat/completions 调用，返回 content 解析后的 JSON dict。"""
    import requests
    url = (llm.base_url or "").rstrip("/")
    if not url.endswith("/chat/completions"):
        url = url + "/chat/completions"
    resp = requests.post(
        url,
        headers={"Authorization": f"Bearer {llm.api_key}",
                 "Content-Type": "application/json"},
        json={"model": llm.model_name,
              "messages": [{"role": "user", "content": prompt}],
              "temperature": 0,
              "response_format": {"type": "json_object"}},
        timeout=180)
    resp.raise_for_status()
    content = resp.json()["choices"][0]["message"]["content"] or ""
    content = content.strip()
    if content.startswith("```"):
        content = content.split("```")[1]
        content = content.split("\n", 1)[1] if "\n" in content else content
    data: dict = json.loads(content)
    return data


def launch_codegen_generation(record_id: int) -> None:
    """发起 codegen 转化后台任务：LLM 转化 → 复用 _map_to_platform_case 落库 → 自动试跑"""
    threading.Thread(target=_run_codegen_generation, args=(record_id,),
                     daemon=True, name=f"ai-codegen-{record_id}").start()


def _run_codegen_generation(record_id: int) -> None:
    db = SessionLocal()
    t0 = time.monotonic()
    try:
        record = db.get(models.AiGenerationRecord, record_id)
        if record is None or record.status != "running":
            return
        llm = db.query(models.LlmConfig).filter(
            models.LlmConfig.project_id == record.project_id,
            models.LlmConfig.enabled.is_(True)).first()
        if llm is None:
            raise ValueError("项目未配置可用的大模型，请先在「模型配置」中添加并启用")
        script = (record.result or {}).get("script") if record.result else None
        script = script or (record.trace_json or {}).get("script")
        if not script:
            raise ValueError("生成记录缺少 codegen 脚本内容")
        prompt = CODEGEN_PROMPT_TEMPLATE.format(
            script=script, case_name_hint=record.case_name or "AI生成")
        outcome = _call_llm_json(llm, prompt)

        parsed = GeneratedCase.model_validate(outcome)
        case = _map_to_platform_case(db, record, parsed)
        db.commit()
        record.status = "success"
        record.case_name = parsed.case_name
        record.case_id = case.id
        record.result = json.loads(parsed.model_dump_json())
        record.steps_used = len(parsed.steps)
        record.duration_s = int(time.monotonic() - t0)
        db.commit()

        # 自动试跑：草稿用例立即执行一轮，生成记录页直接看结果（试跑豁免转正闸门）
        _launch_trial_run(db, case, record)
    except Exception as e:  # noqa: BLE001 任何失败都落库留痕
        db.rollback()
        try:
            record = db.get(models.AiGenerationRecord, record_id)
            if record is not None and record.status == "running":
                record.status = "failed"
                record.error = f"{e}"[:2000]
                record.duration_s = int(time.monotonic() - t0)
                db.commit()
        except Exception:
            traceback.print_exc()
    finally:
        db.close()


def _launch_trial_run(db, case, record) -> None:
    """转化成功后自动试跑（allow_draft 豁免转正闸门，仅此入口放行）。"""
    from .execution_launcher import build_launch_plan, commit_launch
    try:
        plan = build_launch_plan(db, case, record.created_by,
                                 trigger_type="ai_trial", allow_draft=True)
        commit_launch([plan], concurrency=1)
    except ValueError:
        pass  # 未绑环境/数据集不可执行等：不阻塞转化成功状态


# 落库映射 ====================================================================


def _locator_strategies(step) -> dict:
    """Agent 定位候选 → 平台多策略字典（ui_runtime 按优先级链解析，首个命中即用）"""
    s: dict[str, str] = {}
    if step.css:
        s["css"] = step.css
    if step.xpath:
        s["xpath"] = step.xpath
        s["full_xpath"] = step.xpath
    if step.placeholder:
        s["placeholder"] = step.placeholder
    if step.text:
        s["text"] = step.text
    return s


def _upsert_elements_and_scopes(db, project_id: int, user_id: int | None,
                                parsed: GeneratedCase) -> dict[tuple[str, str], int]:
    """元素库/页面域字典落库：同 (page_scope, element_key) 复用已有元素（返回 element_id 映射）"""
    scope_zh = {s.scope: s.zh for s in parsed.scopes}
    for scope, zh in scope_zh.items():
        label = db.query(models.PageScopeLabel).filter(
            models.PageScopeLabel.project_id == project_id,
            models.PageScopeLabel.page_scope == scope).first()
        if not label:
            db.add(models.PageScopeLabel(project_id=project_id, page_scope=scope,
                                         label=zh or scope, created_by=user_id))
        elif zh and label.label != zh:
            label.label = zh

    elem_map: dict[tuple[str, str], int] = {}
    existing = {(e.page_scope, e.element_key): e
                for e in db.query(models.UiElement)
                .filter(models.UiElement.project_id == project_id).all()}
    for st in parsed.steps:
        if not st.element_key or st.element_key in ("", "none"):
            continue
        key = (st.page_scope, st.element_key)
        if key in elem_map:
            continue
        obj = existing.get(key)
        if obj is None:
            obj = models.UiElement(project_id=project_id, page_scope=st.page_scope,
                                   element_key=st.element_key,
                                   strategies=_locator_strategies(st),
                                   description=st.element_desc or st.description,
                                   created_by=user_id)
            db.add(obj)
            db.flush()
        else:
            # 同键复用不等于定位照旧：SUT 改版后旧定位多半已失效（本服务存在的意义
            # 就是元素自适应），以本次真实探索到的候选覆盖，description 同步刷新
            obj.strategies = _locator_strategies(st)
            if st.element_desc or st.description:
                obj.description = st.element_desc or st.description
        elem_map[key] = obj.id
    return elem_map


def _build_steps(elem_map: dict[tuple[str, str], int],
                 parsed: GeneratedCase) -> list[dict]:
    """Agent 步骤 → UiStep 动作组（交互元素一律 element_id 引用元素库）"""
    out: list[dict] = []
    for st in parsed.steps:
        step: dict = {"action": st.action}
        if st.action == "goto":
            step["url"] = st.url or ""
            step["wait_for"] = "load"
        elif st.action == "wait":
            try:
                step["value"] = int(st.value or 1000)
            except (TypeError, ValueError):
                step["value"] = 1000
        elif st.action == "screenshot":
            pass
        else:  # click / fill / select_option / check / press
            el_id = elem_map.get((st.page_scope, st.element_key or ""))
            if el_id is None:
                # Agent 未给可用元素键（防御）：退化为文本定位，不阻断生成
                step["element"] = {"strategy": "text", "value": st.element_desc or st.description}
            else:
                step["element"] = {"element_id": el_id}
            if st.action in ("fill", "type"):
                step["action"] = "fill"
                # 数据驱动：带 data_field 的值写 ${base.字段} 引用，运行时从数据集取
                step["value"] = f"${{base.{st.data_field}}}" if st.data_field else (st.value or "")
            elif st.action == "select_option":
                step["values"] = [f"${{base.{st.data_field}}}"] if st.data_field else (st.values or ([st.value] if st.value else []))
            elif st.action == "press":
                step["value"] = st.value or "Enter"
        if st.skip_if_visible:  # 展开/折叠类切换按钮的状态守卫（执行时目标已可见则跳过）
            step["skip_if_visible"] = st.skip_if_visible
        out.append(step)
    return out


# 登录由平台执行时自动完成（环境注入会话/自动登录），生成的用例不含登录节点。
# 提示词已要求 AI 不输出登录步骤，这里再兜底过滤（AI 不完全听话时保底）
_LOGIN_SCOPES = {"login", "signin", "sign_in", "login_page", "登录"}


def _is_login_scope(scope: str) -> bool:
    return (scope or "").strip().lower() in _LOGIN_SCOPES


def _map_to_platform_case(db, record: models.AiGenerationRecord,
                          parsed: GeneratedCase) -> models.TestCase:
    """结构化输出 → 平台资产：草稿用例 + 节点配置 + 元素库 + 数据集（调用方提交事务）"""
    project_id = record.project_id
    user_id = record.created_by
    # 登录域步骤整块剔除（含元素，避免登录页元素入元素库）；必须在元素 upsert 之前
    parsed.steps = [st for st in parsed.steps if not _is_login_scope(st.page_scope)]
    parsed.scopes = [s for s in parsed.scopes if not _is_login_scope(s.scope)]
    elem_map = _upsert_elements_and_scopes(db, project_id, user_id, parsed)

    # 步骤按页面域分组 → 一域一节点（画布节点即页面域契约）
    node_order: list[str] = []
    steps_idx_by_scope: dict[str, list[int]] = {}
    for j, st in enumerate(parsed.steps):
        if st.page_scope not in steps_idx_by_scope:
            steps_idx_by_scope[st.page_scope] = []
            node_order.append(st.page_scope)
        steps_idx_by_scope[st.page_scope].append(j)

    all_ui_steps = _build_steps(elem_map, parsed)
    scope_zh = {s.scope: s.zh for s in parsed.scopes}

    nodes: list = []
    edges: list = []
    node_configs: list = []
    i = 0
    for scope in node_order:
        ui_steps = [all_ui_steps[j] for j in steps_idx_by_scope[scope]]
        # 登录页的 goto 混进业务域时也丢弃（已自动登录，goto 登录页会被系统重定向）
        ui_steps = [s for s in ui_steps if not (s.get("action") == "goto"
                    and "/login" in (s.get("url") or "").lower())]
        if i > 0:  # 非首节点：goto 首页会丢掉前序节点的页面现场，剔除
            home = ((record.env.base_url if record.env else "") or "").rstrip("/")
            ui_steps = [s for s in ui_steps if not (
                s.get("action") == "goto"
                and (s.get("url") or "").rstrip("/") in (home, home + "/#/"))]
        if not ui_steps:
            continue  # 整节点步骤都被剔除（如仅剩登录动作）则不出节点
        i += 1
        node_id = f"node_{i}"
        first = ui_steps[0] if ui_steps else None
        if first and first.get("action") != "goto" and i == 1:
            # 仅首节点补 goto 入口：多页面域用例是同一会话内的连续操作，
            # 后续节点续接执行——每节点 goto 回首页会把前序节点刚完成的
            # 场景丢掉（用例 #311 实证：node_1 已进订单详情，node_2 又回
            # 首页，「订单费用」tab 自然找不到）
            ui_steps.insert(0, {"action": "goto",
                                "url": (record.env.base_url if record.env else "") or "",
                                "wait_for": "load"})
        nodes.append({
            "id": node_id,
            "position": {"x": 80 + i * 260, "y": 80},
            "label": scope_zh.get(scope) or scope,
            "data": {"label": scope_zh.get(scope) or scope, "step_type": "ui",
                     "scope": scope, "ui_action": "steps",
                     "ui_steps_len": max(1, len(ui_steps))},
        })
        node_configs.append({
            "node_id": node_id, "api_id": None, "step_type": "ui",
            "ui_params": {"scope": scope, "steps": ui_steps},
            "pre_process": [], "post_extract": [], "assertions": [], "wait_after_ms": 0,
        })
        if i > 1:
            edges.append({"id": f"edge_{i}", "source": f"node_{i - 1}", "target": node_id})

    case = models.TestCase(
        project_id=project_id,
        name=parsed.case_name[:200],
        description=parsed.description,
        dag_config={"nodes": nodes, "edges": edges},
        env_id=record.env_id,
        case_status="draft",
        source="ai",
        created_by=user_id, updated_by=user_id,
    )
    db.add(case)
    db.flush()
    for nc in node_configs:
        db.add(models.CaseNodeConfig(case_id=case.id, **nc))

    # 数据集：数据驱动字段（sheet 契约：label 为 ${} 引用命名空间）
    if parsed.dataset_fields:
        ds = models.DataSet(project_id=project_id, case_id=case.id,
                            name="AI生成基础数据",
                            description="AI 生成用例的数据驱动字段（编辑示例值/新增行实现多场景）",
                            bound=True, created_by=user_id)
        db.add(ds)
        db.flush()
        db.add(models.DataSetRow(dataset_id=ds.id, row_index=1, label="base",
                                 data=dict(parsed.dataset_fields),
                                 field_desc={k: k for k in parsed.dataset_fields}))
    return case
