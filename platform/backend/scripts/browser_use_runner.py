"""AI 用例生成·探索子进程：在 browser-use 独立 venv 中运行（平台 venv 不装 browser-use）。

用法：python browser_use_runner.py <payload_json_path>
payload: {task_prompt, model_name, base_url, api_key, headless, chrome_path, inject_cookie}
    inject_cookie = {"name", "value", "url"}（可空）：环境登录态——runner 预启动
    chrome（--remote-debugging-port=0）→ 裸 CDP Storage.setCookies 注入 →
    Browser(cdp_url=...) 接管，AI 以已登录状态探索（browser-use 1.0 移除了
    storage_state，只能走 CDP 预注入；browser-use 1.0.12 实测 Browser(cdp_url=) 可用）
输出（stdout 最后两行，带标记前缀）：
    ##AI_TRACE_JSON##{"steps": [...]}   探索轨迹（每步目标/动作/结果/错误，失败时可回放定位）
    ##AI_RESULT_JSON##{"ok": true, "data": {...GeneratedCase...}, "steps_used": N, "duration_s": S}
    ##AI_RESULT_JSON##{"ok": false, "error": "..."}
平台侧 ai_case_generator 解析这两行，本脚本的其余输出均为日志噪音。

browser-use 版本兼容（2026-12-26）：服务器 1.0.x 的 run() 返回 AgentHistoryList，
无按步 history，轨迹从 messages（pydantic-ai）重建；0.x 走 agent.history 旧路径。
"""
import json
import subprocess
import sys
import time
import tempfile
from pathlib import Path

# 共享契约模块（纯 pydantic，零重依赖）从平台后端目录引入
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app" / "services"))
from ai_case_schema import GeneratedCase  # noqa: E402

import os


def _new_step() -> dict:
    return {"goal": "", "actions": [], "results": []}


def _code_brief(args_s: str) -> str:
    """从 REPL python 代码取一句人话摘要当 goal（1.0 模式响应常无文字思考）"""
    try:
        code = json.loads(args_s).get("code", "")
    except (ValueError, json.JSONDecodeError, AttributeError):
        code = args_s
    for line in (code or "").splitlines():
        line = line.strip()
        if line and not line.startswith(("#", "import", "from", "time.sleep")):
            return line[:160]
    return ""


def _extract_trace_v1(result) -> list:
    """browser-use 1.0：从 run() 返回的 AgentHistoryList.messages（pydantic-ai）重建轨迹。
    每个 ModelResponse 记为一步：TextPart→goal、ToolCallPart→actions；
    紧随的 ToolReturnPart/RetryPromptPart 记为该步 results（成败/错误/产出）。"""
    steps: list = []
    cur: dict | None = None
    try:
        for msg in getattr(result, "messages", None) or []:
            kind = type(msg).__name__
            if kind == "ModelResponse":
                cur = None  # 每条模型响应新起一步
            for p in getattr(msg, "parts", None) or []:
                cls = type(p).__name__
                if kind == "ModelResponse":
                    if cls == "ThinkingPart" and cur is None:
                        # 思维链兜底：1.0 模式响应常无 TextPart，思维链可当目标描述
                        th = str(getattr(p, "content", "") or "").strip()
                        if th:
                            cur = _new_step()
                            steps.append(cur)
                            cur["goal"] = th[:300]
                    if cls == "TextPart":
                        if cur is None:
                            cur = _new_step()
                            steps.append(cur)
                        goal = str(getattr(p, "content", "") or "")
                        cur["goal"] = (cur["goal"] + " " + goal).strip()[:300]
                    elif cls in ("ToolCallPart", "NativeToolCallPart"):
                        if cur is None:
                            cur = _new_step()
                            steps.append(cur)
                        args = getattr(p, "args", None)
                        args_s = (args if isinstance(args, str)
                                  else json.dumps(args, ensure_ascii=False, default=str)) if args is not None else ""
                        cur["actions"].append(json.dumps(
                            {str(getattr(p, "tool_name", "tool") or "tool"): args_s[:200]},
                            ensure_ascii=False, default=str)[:300])
                elif kind == "ModelRequest":
                    if cls in ("ToolReturnPart", "NativeToolReturnPart"):
                        if cur is None:
                            cur = _new_step()
                            steps.append(cur)
                        cur["results"].append({
                            "success": True,
                            "extracted": str(getattr(p, "content", ""))[:300],
                        })
                    elif cls == "RetryPromptPart":
                        if cur is None:
                            cur = _new_step()
                            steps.append(cur)
                        cur["results"].append({
                            "success": False,
                            "error": str(getattr(p, "content", ""))[:300],
                        })
    except Exception as e:  # 轨迹提取失败不影响结果回传
        steps.append({"extract_error": f"{type(e).__name__}: {e}"})
    # goal 兜底：无文字/思维链的步，用首条动作代码摘要，前端不再全是「（无目标描述）」
    for s in steps:
        if not s.get("goal") and s.get("actions"):
            try:
                s["goal"] = _code_brief(json.loads(s["actions"][0]).popitem()[1])
            except (ValueError, json.JSONDecodeError, AttributeError):
                s["goal"] = s["actions"][0][:160]
    for i, s in enumerate(steps):
        s["step"] = i + 1
    return steps


def _extract_trace_0x(agent) -> list:
    """browser-use 0.x：按步 history 提取（本地开发 venv 兼容路径）。"""
    steps: list = []
    try:
        for item in agent.history.history:
            entry: dict = {}
            meta = getattr(item, "metadata", None)
            entry["step"] = getattr(meta, "step_number", None)
            mo = getattr(item, "model_output", None)
            if mo is not None:
                state = getattr(mo, "current_state", None)
                goal = getattr(state, "next_goal", None)
                if goal:
                    entry["goal"] = str(goal)[:300]
                try:
                    acts = []
                    for a in (mo.action or []):
                        dump = a.model_dump(exclude_none=True)
                        acts.append(json.dumps(dump, ensure_ascii=False, default=str)[:200])
                    entry["actions"] = acts
                except Exception:
                    pass
            st = getattr(item, "state", None)
            url = getattr(st, "url", None)
            if url:
                entry["url"] = str(url)[:200]
            results = []
            for r in (getattr(item, "result", None) or []):
                err = getattr(r, "error", None)
                extracted = getattr(r, "extracted_content", None)
                results.append({
                    "success": bool(getattr(r, "success", False)),
                    "error": str(err)[:300] if err else None,
                    "extracted": str(extracted)[:300] if extracted else None,
                })
            entry["results"] = results
            steps.append(entry)
    except Exception as e:  # 轨迹提取失败不影响结果回传
        steps.append({"extract_error": f"{type(e).__name__}: {e}"})
    return steps


def _pick_structured(result):
    """从 run 结果提取结构化输出：1.0 仅 status=='completed' 时 structured_output 有值；
    未完成时尝试 partial（交付修复点），最后尝试把 text 当 JSON 解析。"""
    for cand in (getattr(result, "structured_output", None),
                 getattr(result, "output", None),
                 getattr(result, "partial", None)):
        if cand is not None:
            return cand
    text = getattr(result, "text", None)
    if text:
        try:
            return json.loads(text)
        except (ValueError, json.JSONDecodeError):
            return None
    return None


def _cdp_set_cookies(ws_url: str, cookies: list[dict]) -> bool:
    """浏览器级 CDP Storage.setCookies（browser ws 端点，无需页面会话；websockets 15 API）。
    ws_url 必须用 DevToolsActivePort 第二行的真实路径——新版 Chrome 的
    /devtools/browser 是 404（旧版兼容别名被移除），写死会静默 404 导致注入永远失败。"""
    import asyncio

    try:
        import websockets
    except ImportError:
        return False

    async def _run() -> bool:
        async with websockets.connect(ws_url) as ws:
            await ws.send(json.dumps({"id": 1, "method": "Storage.setCookies",
                                      "params": {"cookies": cookies}}))
            while True:
                resp = json.loads(await ws.recv())
                if resp.get("id") == 1:
                    return "error" not in resp

    try:
        return asyncio.run(asyncio.wait_for(_run(), timeout=10))
    except Exception as e:
        print(f"[inject] CDP 注入失败: {type(e).__name__}: {e}")
        return False


def _launch_logged_in_browser(payload: dict) -> "tuple[subprocess.Popen, str] | None":
    """预启动登录态浏览器：失败一律返回 None（探索回退自行登录，不阻塞任务）。

    chrome --remote-debugging-port=0 会把实际端口/浏览器 ws 路径写进
    user-data-dir/DevToolsActivePort（首行端口、次行 /devtools/browser/<uuid>），
    读文件拿端口避免固定端口冲突。"""
    inj = payload.get("inject_cookie") or {}
    chrome = payload.get("chrome_path")
    if not (inj.get("name") and inj.get("value")) or not chrome:
        return None
    udir = tempfile.mkdtemp(prefix="aigen_chrome_")
    args = [chrome, "--headless=new", f"--user-data-dir={udir}",
            "--remote-debugging-port=0", "--no-first-run", "--no-default-browser-check",
            "--disable-dev-shm-usage", "about:blank"]
    if sys.platform.startswith("linux"):
        args.insert(1, "--no-sandbox")  # 服务器 root 跑 chrome 必加
    try:
        proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as e:
        print(f"[inject] chrome 启动失败: {e}")
        return None
    port_file = Path(udir) / "DevToolsActivePort"
    for _ in range(50):  # ≤10s 等调试端口就绪
        if proc.poll() is not None:
            return None
        if port_file.exists():
            try:
                lines = port_file.read_text().split()
                port, ws_path = int(lines[0]), lines[1]
            except (OSError, ValueError, IndexError):
                break
            cookie = {"name": inj["name"], "value": inj["value"], "url": inj.get("url")}
            if _cdp_set_cookies(f"ws://127.0.0.1:{port}{ws_path}", [cookie]):
                return proc, f"http://127.0.0.1:{port}"  # cdp_url 交 browser-use（它自会查 /json/version）
            break  # 注入失败：杀掉自启浏览器，走默认自行登录路径
        time.sleep(0.2)
    try:
        proc.kill()
    except OSError:
        pass
    return None


def main() -> None:
    payload_path = sys.argv[1]
    with open(payload_path, encoding="utf-8") as f:
        payload = json.load(f)

    from dotenv import load_dotenv  # 不存在也不影响
    try:
        load_dotenv()
    except Exception:
        pass
    # api_key 优先取进程环境变量（平台侧经 env 传入，避免明文落盘临时文件）
    api_key = os.environ.get("DEEPSEEK_API_KEY", "").strip() or payload.get("api_key", "")
    from browser_use import Agent, Browser, ChatOpenAI

    t0 = time.monotonic()
    result = None
    agent = None
    chrome_proc = None
    # 登录态注入：预启动浏览器失败/未配置 → None（Agent 自行开浏览器、AI 自行登录）
    try:
        chrome_proc, cdp_url = _launch_logged_in_browser(payload) or (None, None)
    except Exception as e:  # noqa: BLE001 注入链路任何异常都不阻塞探索
        print(f"[inject] 登录态预注入失败（回退自行登录）: {type(e).__name__}: {e}")
        chrome_proc, cdp_url = None, None
    try:
        browser = (Browser(cdp_url=cdp_url) if cdp_url
                   else Browser("chromium", headless=bool(payload.get("headless", True)),
                                executable_path=payload.get("chrome_path") or None))
        agent = Agent(
            task=payload["task_prompt"],
            llm=ChatOpenAI(model=payload["model_name"],
                           base_url=payload["base_url"],
                           api_key=api_key),
            # 服务器无系统 Chrome：由平台侧探测 playwright 缓存里的 chromium 传入；
            # 传 None 时 browser-use 自行探测（本地开发机有桌面 Chrome，走默认）
            browser=browser,
            output_model_schema=GeneratedCase,
        )
        result = agent.run_sync(max_steps=250)  # 默认 100 步不够复杂站点筛选交互，250 给足余量
        parsed = _pick_structured(result)
        if isinstance(parsed, GeneratedCase):
            pass
        elif isinstance(parsed, dict):
            parsed = GeneratedCase.model_validate(parsed)
        elif isinstance(parsed, str):
            parsed = GeneratedCase.model_validate_json(parsed)
        else:
            raise RuntimeError(
                f"run 未交付结构化用例：status={getattr(result, 'status', '?')} "
                f"success={getattr(result, 'success', '?')} "
                f"error={getattr(result, 'error', None)}")
        # 轨迹：1.0 从 messages 重建，0.x 走 agent.history
        trace = (_extract_trace_v1(result) if getattr(result, "messages", None)
                 else _extract_trace_0x(agent))
        out = {"ok": True, "data": json.loads(parsed.model_dump_json()),
               "steps_used": len(parsed.steps),
               "run_status": getattr(result, "status", None),
               "run_steps": getattr(result, "steps", None),
               "duration_s": int(time.monotonic() - t0)}
    except Exception as e:
        detail = f"{type(e).__name__}: {e}"[:800]
        if result is not None:
            # 失败原因透出：run 状态/错误 + 末尾回答，平台记录页可见
            tail = (getattr(result, "text", "") or "")[-300:]
            detail = (f"run_status={getattr(result, 'status', '?')} "
                      f"run_error={getattr(result, 'error', None) or '无'} | {detail} "
                      f"| 末尾回答: {tail[-200:]}"[:1500])
        out = {"ok": False, "error": detail,
               "run_status": getattr(result, "status", None) if result else None,
               "duration_s": int(time.monotonic() - t0)}
        trace = (_extract_trace_v1(result) if result is not None and getattr(result, "messages", None)
                 else _extract_trace_0x(agent) if agent is not None else [])
    print("##AI_TRACE_JSON##" + json.dumps({"steps": trace}, ensure_ascii=False)[:200000])
    print("##AI_RESULT_JSON##" + json.dumps(out, ensure_ascii=False))
    if chrome_proc is not None:  # 收尾自启的登录态浏览器（含调试端口进程树）
        try:
            chrome_proc.kill()
        except OSError:
            pass


if __name__ == "__main__":
    main()
