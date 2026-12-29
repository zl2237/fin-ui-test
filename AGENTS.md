# AGENTS.md

写给所有开发者——包括用 AI 辅助开发的人——的仓库约定。只收「不知道就会做错」的事；
完整的开发环境、自查命令和贡献流程见 [CONTRIBUTING.md](CONTRIBUTING.md)。

## 这个仓库是什么

`fin-ui-test`：UI 测试平台（FastAPI + Vue 3 + Playwright），团队内部使用。

```
platform/backend     后端：app/（api 服务）、tests/、alembic/、requirements.txt
platform/frontend    前端：Vue 3 + Element Plus
scripts/             仓库级脚本：pre-commit 类型检查/单测运行器
docs/                部署手册、用户手册
```

## 布局规则

- 后端代码一律在 `platform/backend/app/` 下按层组织（routers / services / engine / core）。
  历史遗留工具已收编至 `app/core/legacy/`（http_client / db_client / generator_util 等），
  禁止再往仓库根目录放 `utils/`、`db/` 之类的顶层包，也不要用 sys.path 注入——
  `app/path_setup.py` 已删除，import 走正常的包路径。
- 一次性数据修复/迁移脚本放 `platform/backend/scripts/`（可重跑、幂等），不放仓库根。

## 部署形态（服务器实况）

- 后端：`/opt/fin-ui-test/platform/backend`，venv 在 `venv/`，systemd 单元见
  `fin-ui-test.service`（API 端口 8002）。
- 前端：nginx 直接服务 `platform/frontend/dist`（端口 8090），配置见
  `fin-ui-test.nginx.conf`。**服务器无 node_modules**，dist 需本地构建后 scp 上传。
- 数据库：MySQL，表结构变更走 alembic 迁移（`alembic/versions/`）。
- AI 用例生成依赖独立 venv 里的 browser-use（与平台 fastapi 版本冲突，必须子进程运行），
  解释器路径由环境变量 `BROWSER_USE_PYTHON` 指定。

## 提交前自查（与 CI 同口径）

```bash
cd platform/backend
python -m pytest tests -q          # 全量单测（fake-db，不连真实 MySQL）
python -m mypy app                 # 0 错误阻塞基线
python -m ruff check --select F app tests

cd ../frontend
npx vue-tsc --noEmit && npm run test
```
