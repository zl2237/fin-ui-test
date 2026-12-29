"""AI 用例生成路由：LLM 配置管理 + 生成发起/轮询/草稿转正。

信任级别定案（2026-12-25）：AI 生成用例一律为 draft，转正（confirmed）前
不可执行——执行入口按 case_status 闸门，防幻觉用例污染回归资产。
"""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from .. import models, schemas
from ..auth import get_current_user
from ..crud import log_operation
from ..database import get_db
from ..services.ai_case_generator import (cancel_generation, launch_codegen_generation,
                                           launch_generation)
from ..services.codegen import (build_codegen_command, sanitize_codegen_script,
                                validate_codegen_script)

router = APIRouter(prefix="/api", tags=["AI用例生成"])


def _mask_key(key: str) -> str:
    """API Key 出参脱敏：sk-****abcd（只留尾 4 位）"""
    tail = key[-4:] if len(key) >= 4 else "****"
    return f"****{tail}"


# ============ 项目级 LLM 配置 ============

@router.get("/projects/{project_id}/llm-config", response_model=schemas.LlmConfigOut | None)
def get_llm_config(
    project_id: int,
    db: Session = Depends(get_db),
    _user: models.User = Depends(get_current_user),
):
    """查询项目 LLM 配置（api_key 脱敏回显）"""
    cfg = db.query(models.LlmConfig).filter(models.LlmConfig.project_id == project_id).first()
    if not cfg:
        return None
    return schemas.LlmConfigOut(
        id=cfg.id, project_id=cfg.project_id, provider=cfg.provider,
        model_name=cfg.model_name, base_url=cfg.base_url,
        api_key_masked=_mask_key(cfg.api_key), enabled=cfg.enabled,
        updated_at=cfg.updated_at)


@router.put("/projects/{project_id}/llm-config", response_model=schemas.LlmConfigOut)
def upsert_llm_config(
    project_id: int,
    data: schemas.LlmConfigIn,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    """覆盖式保存项目 LLM 配置：存在即更新；api_key 缺省表示保留原值（仅换模型/地址时）"""
    cfg = db.query(models.LlmConfig).filter(models.LlmConfig.project_id == project_id).first()
    api_key = (data.api_key or "").strip()
    if cfg is None and not api_key:
        raise HTTPException(400, "首次配置必须填写 api_key")
    if cfg:
        cfg.provider = data.provider
        cfg.model_name = data.model_name
        cfg.base_url = data.base_url
        if api_key:
            cfg.api_key = api_key
        cfg.enabled = data.enabled
        cfg.updated_by = user.id
    else:
        cfg = models.LlmConfig(project_id=project_id, provider=data.provider,
                               model_name=data.model_name, base_url=data.base_url,
                               api_key=api_key, enabled=data.enabled,
                               created_by=user.id, updated_by=user.id)
        db.add(cfg)
    db.commit()
    db.refresh(cfg)
    log_operation(db, user, "upsert", "llm_config", cfg.id, f"project={project_id} model={cfg.model_name}")
    return schemas.LlmConfigOut(
        id=cfg.id, project_id=cfg.project_id, provider=cfg.provider,
        model_name=cfg.model_name, base_url=cfg.base_url,
        api_key_masked=_mask_key(cfg.api_key), enabled=cfg.enabled,
        updated_at=cfg.updated_at)


# ============ 生成记录 ============

def _fill_case_confirmed(db: Session, records) -> None:
    """回填 case_confirmed（关联草稿用例是否已转正）：前端按钮态数据源，批量查避免 N+1。"""
    records = records if isinstance(records, list) else [records]
    case_ids = {r.case_id for r in records if r.case_id}
    confirmed: set[int] = set()
    if case_ids:
        rows = db.query(models.TestCase.id).filter(
            models.TestCase.id.in_(case_ids),
            models.TestCase.case_status == "confirmed").all()
        confirmed = {r[0] for r in rows}
    for r in records:
        r.case_confirmed = r.case_id in confirmed


@router.post("/projects/{project_id}/ai-generations", response_model=schemas.AiGenerationOut)
def create_generation(
    project_id: int,
    data: schemas.AiGenerationCreateIn,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    """发起 AI 用例生成：校验 LLM 配置与环境归属 → 建记录 → 后台线程探索/转化"""
    llm = db.query(models.LlmConfig).filter(
        models.LlmConfig.project_id == project_id,
        models.LlmConfig.enabled.is_(True)).first()
    if not llm:
        raise HTTPException(400, "本项目尚未配置可用的 LLM（请在 AI 生成设置中填写 API Key）")
    env = db.query(models.Environment).filter(
        models.Environment.id == data.env_id,
        models.Environment.project_id == project_id).first()
    if not env:
        raise HTTPException(400, "环境不存在或不属于该项目")

    if data.mode == "codegen":
        # 转化模式：格式校验拒收垃圾 + 密码脱敏入库（脚本存 trace_json.script）
        reason = validate_codegen_script(data.script or "")
        if reason:
            raise HTTPException(400, reason)
        script, masked = sanitize_codegen_script(data.script or "")
        record = models.AiGenerationRecord(
            project_id=project_id, env_id=data.env_id, mode="codegen", status="running",
            task=data.task, case_name=(data.case_name or "").strip() or None,
            trace_json={"script": script, "masked_count": masked},
            created_by=user.id)
        db.add(record)
        db.commit()
        db.refresh(record)
        log_operation(db, user, "create", "ai_generation", record.id, f"codegen env={data.env_id} masked={masked}")
        launch_codegen_generation(record.id)
        return record

    record = models.AiGenerationRecord(
        project_id=project_id, env_id=data.env_id, mode="explore", status="running",
        task=data.task, case_name=(data.case_name or "").strip() or None,
        created_by=user.id)
    db.add(record)
    db.commit()
    db.refresh(record)
    log_operation(db, user, "create", "ai_generation", record.id, f"env={data.env_id}")
    launch_generation(record.id)
    return record


@router.get("/environments/{env_id}/codegen-command", response_model=schemas.MessageOut)
def get_codegen_command(
    env_id: int,
    db: Session = Depends(get_db),
    _user: models.User = Depends(get_current_user),
):
    """录制命令模板：复制到本地终端即启动 codegen（自动带环境 URL 与输出文件名）"""
    env = db.get(models.Environment, env_id)
    if not env:
        raise HTTPException(404, "环境不存在")
    return {"message": build_codegen_command(env.base_url or "https://被测系统地址")}


@router.get("/projects/{project_id}/ai-generations", response_model=list[schemas.AiGenerationOut])
def list_generations(
    project_id: int,
    db: Session = Depends(get_db),
    _user: models.User = Depends(get_current_user),
):
    """项目生成记录列表（倒序，前端轮询刷新）"""
    records = db.query(models.AiGenerationRecord).filter(
        models.AiGenerationRecord.project_id == project_id
    ).order_by(models.AiGenerationRecord.id.desc()).limit(50).all()
    _fill_case_confirmed(db, records)
    return records


@router.get("/ai-generations/{record_id}", response_model=schemas.AiGenerationOut)
def get_generation(
    record_id: int,
    db: Session = Depends(get_db),
    _user: models.User = Depends(get_current_user),
):
    """单条生成记录（轮询详情）"""
    record = db.get(models.AiGenerationRecord, record_id)
    if not record:
        raise HTTPException(404, "生成记录不存在")
    _fill_case_confirmed(db, record)
    return record


@router.post("/ai-generations/{record_id}/cancel", response_model=schemas.MessageOut)
def cancel_generation_route(
    record_id: int,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    """终止进行中的探索任务：杀 browser-use 子进程、状态记 cancelled（余额不足/提示词发错时可撤）"""
    record = db.get(models.AiGenerationRecord, record_id)
    if not record:
        raise HTTPException(404, "生成记录不存在")
    if record.status != "running":
        raise HTTPException(400, "该任务已结束，无需取消")
    killed = cancel_generation(record_id)
    record.status = "cancelled"
    record.error = "用户手动取消" if killed else "任务已终止（子进程不在运行）"
    record.duration_s = None  # 未走完，不计有效时长
    db.commit()
    log_operation(db, user, "cancel", "ai_generation", record.id, f"killed={killed}")
    return {"message": "已终止探索任务，浏览器进程已回收" if killed else "任务已标记取消（子进程不在运行）"}


@router.post("/ai-generations/{record_id}/confirm", response_model=schemas.MessageOut)
def confirm_generation(
    record_id: int,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    """草稿转正：draft → confirmed（转正后进入正常执行通道）"""
    record = db.get(models.AiGenerationRecord, record_id)
    if not record:
        raise HTTPException(404, "生成记录不存在")
    case = record.case
    if not case:
        raise HTTPException(400, "该记录没有关联的生成用例（生成可能未成功）")
    if case.case_status != "draft":
        raise HTTPException(400, "用例已转正，无需重复操作")
    case.case_status = "confirmed"
    case.updated_by = user.id
    db.commit()
    log_operation(db, user, "confirm", "ai_generated_case", case.id, f"record={record_id}")
    return {"message": f"用例「{case.name}」已转正", "case_id": case.id}
