"""AI 用例生成·探索子进程：在 browser-use 独立 venv 中运行（平台 venv 不装 browser-use）。

用法：python browser_use_runner.py <payload_json_path>
payload: {task_prompt, model_name, base_url, api_key, headless}
输出（stdout 最后两行，带标记前缀）：
    ##AI_TRACE_JSON##{"steps": [...]}   探索轨迹（每步目标/动作/结果/错误，失败时可回放定位）
    ##AI_RESULT_JSON##{"ok": true, "data": {...GeneratedCase...}, "steps_used": N, "duration_s": S}
    ##AI_RESULT_JSON##{"ok": false, "error": "..."}
平台侧 ai_case_generator 解析这两行，本脚本的其余输出均为日志噪音。

browser-use 版本兼容（2026-12-26）：服务器 1.0.x 的 run() 返回 AgentHistoryList，
无按步 history，轨迹从 messages（pydantic-ai）重建；0.x 走 agent.history 旧路径。
"""
import json
import sys
import time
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
    try:
        agent = Agent(
            task=payload["task_prompt"],
            llm=ChatOpenAI(model=payload["model_name"],
                           base_url=payload["base_url"],
                           api_key=api_key),
            # 服务器无系统 Chrome：由平台侧探测 playwright 缓存里的 chromium 传入；
            # 传 None 时 browser-use 自行探测（本地开发机有桌面 Chrome，走默认）
            browser=Browser("chromium", headless=bool(payload.get("headless", True)),
                            executable_path=payload.get("chrome_path") or None),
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
                 else _extract_trace_0x(agent) if "agent" in locals() else [])
    print("##AI_TRACE_JSON##" + json.dumps({"steps": trace}, ensure_ascii=False)[:200000])
    print("##AI_RESULT_JSON##" + json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
