from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from .. import crud, models, path_setup, schemas  # noqa: F401
from ..auth import get_current_user, require_project_manager
from ..database import get_db
# 环境里的凭证（数据库密码、登录口令、webhook 等）不回显：下发一律走脱敏副本，
# 更新时入参里的占位符还原成库中值（约定见 services/environment_secrets.py）
from ..services.environment_secrets import (
    masked_environment,
    restore_environment_update,
)

router = APIRouter(prefix="/api/environments", tags=["环境"])


@router.post("", response_model=schemas.EnvironmentOut)
def create(data: schemas.EnvironmentCreate, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    obj = crud.create_environment(db, data, user.id)
    crud.fill_audit_names(db, obj)
    crud.log_operation(db, user, "create", "environment", obj.id, obj.name)
    return masked_environment(obj)


@router.get("", response_model=list[schemas.EnvironmentOut])
def list_all(project_id: int | None = None, created_by: int | None = None, updated_by: int | None = None, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    objs = crud.list_environments(db, project_id, created_by, updated_by)
    crud.fill_audit_names_batch(db, objs)
    return [masked_environment(o) for o in objs]


@router.get("/browser-capabilities")
def browser_capabilities(user: models.User = Depends(get_current_user)):
    """「UI 浏览器配置」能力探测：有头可用性 + 浏览器槽位数。

    必须注册在 /{env_id} 之前（字面路由优先匹配）。线上部署为无图形环境的
    Linux（无 DISPLAY/WAYLAND_DISPLAY），Chromium 有头启动必挂——前端据此
    禁用有头开关并展示原因；运行时另有强制回退兜底。
    browser_slots = UI_BROWSER_CONCURRENCY：方案并发/轮间并发的硬上限
    （后端三入口强校验，前端据此动态限制输入框并提示）。
    """
    from ..services.ui_runtime import UI_BROWSER_CONCURRENCY, headed_browser_supported
    supported = headed_browser_supported()
    return {
        "headed_supported": supported,
        "reason": "" if supported else (
            "当前服务器是无图形环境的 Linux（未检测到 DISPLAY / WAYLAND_DISPLAY），"
            "Chromium 有头模式无法启动，已禁用切换。需要观看执行过程请使用无头模式 + "
            "执行录屏回放（报告页「录屏回放」按钮）"
        ),
        "browser_slots": max(1, int(UI_BROWSER_CONCURRENCY)),
    }


@router.get("/{env_id}", response_model=schemas.EnvironmentOut)
def get_one(env_id: int, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    obj = crud.get_environment(db, env_id)
    if not obj:
        raise HTTPException(404, "环境不存在")
    crud.fill_audit_names(db, obj)
    return masked_environment(obj)


@router.put("/{env_id}", response_model=schemas.EnvironmentOut)
def update(env_id: int, data: schemas.EnvironmentUpdate, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    obj = crud.get_environment(db, env_id)
    if not obj:
        raise HTTPException(404, "环境不存在")
    # 入参里的 ****** 还原成库中值后再落库（前端不持有密钥原值）
    payload = restore_environment_update(obj, data.model_dump(exclude_unset=True))
    obj = crud.update_environment(db, obj, schemas.EnvironmentUpdate(**payload), user.id)
    # 登录配置可能变更：失效共享 token 缓存，下次执行重新登录
    from ..services.token_cache import EnvTokenCache
    EnvTokenCache.invalidate(env_id)
    crud.fill_audit_names(db, obj)
    crud.log_operation(db, user, "update", "environment", obj.id, obj.name)
    return obj


@router.delete("/{env_id}", response_model=schemas.MessageOut)
def delete(env_id: int, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    """删除环境：只有管理员或它所属项目的创建人能做（此前任何一个成员都能删任何环境）"""
    obj = crud.get_environment(db, env_id)
    if not obj:
        raise HTTPException(404, "环境不存在")
    project = crud.get_project(db, obj.project_id) if obj.project_id else None
    require_project_manager(user, project, "删除环境")
    # 清理共享 token 缓存与该环境的定时任务（先移 job——remove_by_env 需查业务行取 id，再删业务行）
    from ..services.scheduler import scheduler_service
    from ..services.token_cache import EnvTokenCache
    EnvTokenCache.invalidate(env_id)
    scheduler_service.remove_by_env(env_id)
    db.query(models.TestSchedule).filter(models.TestSchedule.env_id == env_id).delete()
    db.commit()
    crud.delete_environment(db, obj)
    crud.log_operation(db, user, "delete", "environment", obj.id, obj.name)
    return {"message": "已删除"}


@router.post("/reorder", response_model=schemas.ReorderResultOut)
def reorder(data: schemas.EnvironmentReorderRequest, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    items = [{"id": it["id"], "sort_order": it["sort_order"]} for it in data.items]
    updated = crud.reorder_environments(db, items, user.id)
    return {"message": f"已更新 {updated} 个环境排序", "updated": updated}


@router.post("/{env_id}/copy", response_model=schemas.EnvironmentOut)
def copy(env_id: int, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    obj = crud.get_environment(db, env_id)
    if not obj:
        raise HTTPException(404, "环境不存在")
    new_obj = crud.copy_environment(db, obj)
    new_obj.created_by = user.id
    new_obj.updated_by = user.id
    db.commit()
    db.refresh(new_obj)
    crud.fill_audit_names(db, new_obj)
    crud.log_operation(db, user, "copy", "environment", new_obj.id, new_obj.name)
    return masked_environment(new_obj)


@router.post("/{env_id}/test-db")
def test_db(env_id: int, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    """
    测试数据库连接：按 env 已保存的 db_config 尝试连接并执行 SELECT 1。
    DBClient 构建方式与 runtime_service.build_db_client 一致，但此处需显式报告连接错误，
    故直接构造而非使用 build_db_client（其失败时静默返回 None）。
    """
    env = crud.get_environment(db, env_id)
    if not env:
        raise HTTPException(404, "环境不存在")
    cfg = env.db_config or {}
    if not cfg.get("host"):
        return {"ok": False, "message": "未配置数据库 host，跳过测试"}

    try:
        from db.db_client import DBClient
        client = DBClient(
            host=cfg.get("host"),
            port=int(cfg.get("port", 3306)),
            user=cfg.get("user", ""),
            password=cfg.get("password", ""),
            database=cfg.get("database", ""),
        )
        # 执行简单查询验证连接
        result = client.query("SELECT 1 AS test")
        client.close()
        return {
            "ok": True,
            "message": f"连接成功：{cfg.get('host')}:{cfg.get('port', 3306)}/{cfg.get('database', '')}",
            "test_result": result,
        }
    except Exception as e:
        return {"ok": False, "message": f"连接失败：{e}"}


@router.post("/{env_id}/test-login")
def test_login(env_id: int, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    """
    测试登录配置：按 env 已保存的 login_config 尝试登录并提取 token。
    复用 runtime_service 的 build_http_client + login 逻辑，保证测试与实际执行行为一致。
    响应只有一句结论（ok / message / base_url）：不回显被测系统的 token 或 Cookie 值。
    """
    env = crud.get_environment(db, env_id)
    if not env:
        raise HTTPException(404, "环境不存在")
    login_cfg = env.login_config or {}
    if not login_cfg.get("login_body"):
        return {"ok": False, "message": "未配置登录请求体，跳过测试"}

    # 复用 runtime_service 的登录逻辑
    from ..services.runtime_service import build_http_client, login

    try:
        client = build_http_client(env)
        try:
            login(client, env)
            # session 模式：没有鉴权头，改为报保持了哪几个 Cookie（只报名字，不报值）
            if (login_cfg.get("login_mode") or "token") == "session":
                cookie_names = [c.name for c in client.session.cookies]
                preview = ", ".join(cookie_names[:5]) or "无"
                return {
                    "ok": True,
                    "message": f"登录成功（session 模式），已保持 {len(cookie_names)} 个 Cookie：{preview}",
                    "base_url": env.base_url,
                }
            # 只回结论。此前还带鉴权头的前 20 个字符（不到 20 个的 token 是整个回显的）：
            # 任何登录用户点一下「测试登录」就能拿到被测系统的 token（审计 SEC-13）
            return {
                "ok": True,
                "message": f"登录成功，token 已注入到 {login_cfg.get('auth_header_name', 'Authorization')} 头",
                "base_url": env.base_url,
            }
        finally:
            try:
                if client.session:
                    client.session.close()
            except Exception:
                pass
    except Exception as e:
        # login() 已包装"登录失败："前缀，此处不再重复
        return {"ok": False, "message": str(e)}
