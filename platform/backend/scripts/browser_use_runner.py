"""AI 用例生成·探索子进程：在 browser-use 独立 venv 中运行（平台 venv 不装 browser-use）。

用法：python browser_use_runner.py <payload_json_path>
payload: {task_prompt, model_name, base_url, api_key, headless}
输出（stdout 最后一行，带标记前缀）：
    ##AI_RESULT_JSON##{"ok": true, "data": {...GeneratedCase...}, "steps_used": N, "duration_s": S}
    ##AI_RESULT_JSON##{"ok": false, "error": "..."}
平台侧 ai_case_generator 解析该行，本脚本的其余输出均为日志噪音。
"""
import json
import sys
import time
from pathlib import Path

# 共享契约模块（纯 pydantic，零重依赖）从平台后端目录引入
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app" / "services"))
from ai_case_schema import GeneratedCase  # noqa: E402

import os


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
            browser=Browser("chromium", headless=bool(payload.get("headless", True))),
            output_model_schema=GeneratedCase,
        )
        result = agent.run_sync()
        parsed = result.structured_output
        if not isinstance(parsed, GeneratedCase):
            parsed = GeneratedCase.model_validate(parsed)
        out = {"ok": True, "data": json.loads(parsed.model_dump_json()),
               "steps_used": len(parsed.steps),
               "duration_s": int(time.monotonic() - t0)}
    except Exception as e:
        out = {"ok": False, "error": f"{type(e).__name__}: {e}"[:1500],
               "duration_s": int(time.monotonic() - t0)}
    print("##AI_RESULT_JSON##" + json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
