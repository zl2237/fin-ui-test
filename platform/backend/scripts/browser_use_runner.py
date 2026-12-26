"""AI 用例生成·探索子进程：在 browser-use 独立 venv 中运行（平台 venv 不装 browser-use）。

用法：python browser_use_runner.py <payload_json_path>
payload: {task_prompt, model_name, base_url, api_key, headless}
输出（stdout 最后两行，带标记前缀）：
    ##AI_TRACE_JSON##{"steps": [...]}   探索轨迹（每步目标/动作/结果/错误，失败时可回放定位）
    ##AI_RESULT_JSON##{"ok": true, "data": {...GeneratedCase...}, "steps_used": N, "duration_s": S}
    ##AI_RESULT_JSON##{"ok": false, "error": "..."}
平台侧 ai_case_generator 解析这两行，本脚本的其余输出均为日志噪音。
"""
import json
import sys
import time
from pathlib import Path

# 共享契约模块（纯 pydantic，零重依赖）从平台后端目录引入
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app" / "services"))
from ai_case_schema import GeneratedCase  # noqa: E402

import os


def _extract_trace(agent) -> list:
    """从 agent 历史提取逐步轨迹：第几步、目标、动作、成功与否、错误。
    提取尽力而为（browser-use 内部结构变化时降级为空，不影响主流程）。"""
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
        result = agent.run_sync()
        trace = _extract_trace(agent)
        parsed = result.structured_output
        if not isinstance(parsed, GeneratedCase):
            parsed = GeneratedCase.model_validate(parsed)
        out = {"ok": True, "data": json.loads(parsed.model_dump_json()),
               "steps_used": len(parsed.steps),
               "duration_s": int(time.monotonic() - t0)}
    except Exception as e:
        out = {"ok": False, "error": f"{type(e).__name__}: {e}"[:1500],
               "duration_s": int(time.monotonic() - t0)}
        # 失败也尽力回传已有轨迹：agent 可能已在局部变量中存在
        trace = _extract_trace(agent) if "agent" in locals() else []
    print("##AI_TRACE_JSON##" + json.dumps({"steps": trace}, ensure_ascii=False)[:200000])
    print("##AI_RESULT_JSON##" + json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
