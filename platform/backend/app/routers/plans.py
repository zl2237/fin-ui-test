"""执行方案路由：方案的 CRUD、成员整替与一键执行（定时配置的调度同步见 scheduler 改造）。

方案=执行配置组合（成员独立并行；定时触发/挑选用例/每成员多选数据集/并发数，
2026-11-12 B3 删链定案后的全部配置面）；权限与用例一致（登录即可管理）。
成员用例删除由 DB 级联清行（case_id ondelete=CASCADE），选中数据集悬空不炸——
详情接口标 dataset_missing，执行预检会给出精确指引。
"""
from fastapi import APIRouter, Depends, HTTPException, UploadFile
from sqlalchemy import func
from sqlalchemy.orm import Session

from .. import crud, models, schemas
from ..auth import get_current_user
from ..database import get_db
from ..services import plan_executor
from ..services.dataset_excel import check_import_size, plan_excel_expansions
from ..services.scheduler import _validate_schedule_payload, scheduler_service

router = APIRouter(prefix="/api/plans", tags=["执行方案"])

# 与 executions 路由的并发上限一致（批次线程池 max_workers 封顶）
MAX_CONCURRENCY = 16


def _get_or_404(db: Session, plan_id: int) -> models.ExecutionPlan:
    obj = db.query(models.ExecutionPlan).filter(models.ExecutionPlan.id == plan_id).first()
    if not obj:
        raise HTTPException(404, "执行方案不存在")
    return obj


def _fill_item(db: Session, item: models.ExecutionPlanItem) -> schemas.PlanItemOut:
    """成员展示回填：case/数据集实时值 + 悬空标记（不炸、标红交前端）。

    dataset_ids 为空 = 沿用用例自身绑定：回传 case_dataset_ids（而非名称快照，
    绑定随时可改，名称由前端按 id 在数据集列表里实时取）。
    """
    case = crud.get_testcase(db, item.case_id)
    dataset_names: list[str] = []
    dataset_missing = False
    for ds_id in (item.dataset_ids or []):
        ds = crud.get_dataset(db, ds_id)
        if ds:
            dataset_names.append(ds.name)
        else:
            dataset_names.append(f"# {ds_id}")
            dataset_missing = True
    return schemas.PlanItemOut(
        id=item.id, case_id=item.case_id,
        dataset_ids=item.dataset_ids or [], run_count=item.run_count, sort_order=item.sort_order,
        case_name=case.name if case else f"# {item.case_id}",
        dataset_names=dataset_names,
        case_dataset_ids=[d.id for d in crud.list_bound_datasets(db, item.case_id)] if case else [],
        case_missing=case is None, dataset_missing=dataset_missing)


def _fill_detail(db: Session, obj: models.ExecutionPlan) -> schemas.ExecutionPlanDetailOut:
    crud.fill_audit_names(db, obj)
    items = [_fill_item(db, it) for it in sorted(obj.items, key=lambda x: x.sort_order)]
    out = schemas.ExecutionPlanDetailOut.model_validate(obj, from_attributes=True)
    out.item_count = len(items)
    out.items = items
    return out


def _attach_env_names(db: Session, objs: list[models.ExecutionPlan]) -> None:
    """每项挂 env_names（成员用例绑定环境的去重名称，展示字段非列）。

    环境跟用例走（用例 env_id），方案本身不存环境；成员悬空或用例未绑环境
    时不贡献名称。三次批量查询（items/cases/envs），不给列表页添 N+1。"""
    if not objs:
        return
    items = db.query(models.ExecutionPlanItem).filter(
        models.ExecutionPlanItem.plan_id.in_([o.id for o in objs])).all()
    case_ids = {i.case_id for i in items}
    case_env: dict[int, int] = {}
    if case_ids:
        for c in db.query(models.TestCase).filter(models.TestCase.id.in_(case_ids)).all():
            if c.env_id:
                case_env[c.id] = c.env_id
    env_names: dict[int, str] = {}
    env_ids = set(case_env.values())
    if env_ids:
        for e in db.query(models.Environment).filter(models.Environment.id.in_(env_ids)).all():
            env_names[e.id] = e.name
    by_plan: dict[int, list[str]] = {}
    for i in items:
        name = env_names.get(case_env.get(i.case_id, -1))
        if name and name not in by_plan.setdefault(i.plan_id, []):
            by_plan[i.plan_id].append(name)
    for o in objs:
        o.env_names = by_plan.get(o.id, [])


@router.get("", response_model=list[schemas.ExecutionPlanOut])
def list_plans(project_id: int | None = None, db: Session = Depends(get_db),
               user: models.User = Depends(get_current_user)):
    """方案列表（新→旧）：item_count 数据库端聚合，next_run_at 由调度器回写；
    env_names = 成员用例绑定环境的去重名称（环境跟用例走，方案本身不存环境）"""
    q = db.query(models.ExecutionPlan)
    if project_id is not None:
        q = q.filter(models.ExecutionPlan.project_id == project_id)
    objs = q.order_by(models.ExecutionPlan.id.desc()).all()
    counts = {}
    if objs:
        rows = db.query(models.ExecutionPlanItem.plan_id, func.count()).filter(
            models.ExecutionPlanItem.plan_id.in_([o.id for o in objs])).group_by(
            models.ExecutionPlanItem.plan_id).all()
        counts = {r[0]: r[1] for r in rows}
    for o in objs:
        o.item_count = counts.get(o.id, 0)
        crud.fill_audit_names(db, o)
    _attach_env_names(db, objs)
    return objs


@router.post("", response_model=schemas.ExecutionPlanDetailOut)
def create(data: schemas.ExecutionPlanCreate, db: Session = Depends(get_db),
           user: models.User = Depends(get_current_user)):
    if not 1 <= data.concurrency <= MAX_CONCURRENCY:
        raise HTTPException(400, f"并发数须在 1~{MAX_CONCURRENCY} 之间")
    if data.project_id is not None and not crud.get_project(db, data.project_id):
        raise HTTPException(404, "项目不存在")
    if not data.name.strip():
        raise HTTPException(400, "方案名称不能为空")

    obj = models.ExecutionPlan(
        project_id=data.project_id, name=data.name.strip(), description=data.description,
        concurrency=data.concurrency, created_by=user.id, updated_by=user.id)
    db.add(obj)
    db.commit()
    db.refresh(obj)
    crud.log_operation(db, user, "create", "plan", obj.id, obj.name)
    return _fill_detail(db, obj)


@router.get("/{plan_id}", response_model=schemas.ExecutionPlanDetailOut)
def get_plan(plan_id: int, db: Session = Depends(get_db),
             user: models.User = Depends(get_current_user)):
    return _fill_detail(db, _get_or_404(db, plan_id))


@router.put("/{plan_id}", response_model=schemas.ExecutionPlanDetailOut)
def update(plan_id: int, data: schemas.ExecutionPlanUpdate, db: Session = Depends(get_db),
           user: models.User = Depends(get_current_user)):
    """基础字段 + 内嵌定时局部更新（定时变化后同步调度器 job；清空用 schedule_off）"""
    obj = _get_or_404(db, plan_id)
    if data.name is not None:
        if not data.name.strip():
            raise HTTPException(400, "方案名称不能为空")
        obj.name = data.name.strip()
    if data.description is not None:
        obj.description = data.description
    if data.concurrency is not None:
        if not 1 <= data.concurrency <= MAX_CONCURRENCY:
            raise HTTPException(400, f"并发数须在 1~{MAX_CONCURRENCY} 之间")
        # 成员含 UI 用例时上限收敛到浏览器槽位数（execute 预检同款兜底）
        try:
            plan_executor.validate_concurrency_for_cases(
                db, data.concurrency, [i.case_id for i in obj.items])
        except ValueError as e:
            raise HTTPException(400, str(e))
        obj.concurrency = data.concurrency
    if data.enabled is not None:
        obj.enabled = data.enabled

    schedule_touched = (data.schedule_off or data.schedule_type is not None
                        or data.schedule_enabled is not None)
    if schedule_touched and not scheduler_service.available:
        raise HTTPException(503, "定时任务功能未启用：服务器未安装 APScheduler")
    if data.schedule_off:
        # 显式清除定时（schedule_type=None 在局部更新里表示「未提供」，无法区分清除）
        obj.schedule_type = None
        obj.schedule_interval_minutes = None
        obj.schedule_daily_time = None
        obj.next_run_at = None
    elif data.schedule_type is not None:
        # 合并后的最终配置整体校验（与单用例定时共用口径，避免局部更新漏配必填项）
        minutes = (data.schedule_interval_minutes if data.schedule_interval_minutes is not None
                   else obj.schedule_interval_minutes)
        daily = (data.schedule_daily_time if data.schedule_daily_time is not None
                 else obj.schedule_daily_time)
        try:
            _validate_schedule_payload(data.schedule_type, minutes, daily)
        except ValueError as e:
            raise HTTPException(400, str(e))
        # 按最终类型收纳参数：interval 只留分钟，daily 只留时刻（防脏数据残留）
        obj.schedule_type = data.schedule_type
        obj.schedule_interval_minutes = minutes if data.schedule_type == "interval" else None
        obj.schedule_daily_time = daily if data.schedule_type == "daily" else None
        obj.next_run_at = None  # 调度器注册后回写
    if data.schedule_enabled is not None:
        obj.schedule_enabled = data.schedule_enabled

    obj.updated_by = user.id
    db.commit()
    db.refresh(obj)
    if schedule_touched or (data.enabled is not None and obj.schedule_type):
        # 定时四件套变化、或配了定时的方案切总开关，都收敛到 upsert（注册/替换/移除一处处理）
        scheduler_service.upsert_plan_job(obj)
        db.refresh(obj)  # next_run_at 已回写或随移除清空
    crud.log_operation(db, user, "update", "plan", obj.id, obj.name)
    return _fill_detail(db, obj)


@router.put("/{plan_id}/items", response_model=schemas.ExecutionPlanDetailOut)
def replace_items(plan_id: int, data: schemas.PlanItemsReplaceIn,
                  db: Session = Depends(get_db),
                  user: models.User = Depends(get_current_user)):
    """成员整体替换：先全量校验再删旧插新，sort_order 按提交序重排"""
    obj = _get_or_404(db, plan_id)
    try:
        plan_executor.validate_plan_items(db, data.items)
        # 新成员含 UI 用例时，现有并发不得超过浏览器槽位数（配置期拦截）
        plan_executor.validate_concurrency_for_cases(
            db, obj.concurrency or 1, [it.case_id for it in data.items])
    except ValueError as e:
        raise HTTPException(400, str(e))

    db.query(models.ExecutionPlanItem).filter(
        models.ExecutionPlanItem.plan_id == obj.id).delete(synchronize_session=False)
    for i, it in enumerate(data.items):
        db.add(models.ExecutionPlanItem(
            plan_id=obj.id, case_id=it.case_id,
            dataset_ids=sorted(set(it.dataset_ids)) or None,
            run_count=it.run_count, sort_order=i))
    obj.updated_by = user.id
    db.commit()
    db.refresh(obj)
    crud.log_operation(db, user, "update", "plan", obj.id, f"{obj.name} 成员×{len(data.items)}")
    return _fill_detail(db, obj)


@router.post("/{plan_id}/execute", response_model=list[schemas.ExecutionRecordOut])
def execute(plan_id: int, db: Session = Depends(get_db),
            user: models.User = Depends(get_current_user)):
    """一键执行方案：先全量预检（任一成员不可执行 → 400、零记录），再并行发射
    （concurrency=方案配置；各成员「选中数据集 × 全部 sheet × run_count」展开），
    返回本次全部记录供轮询。"""
    obj = _get_or_404(db, plan_id)
    try:
        records = plan_executor.run_plan(db, obj, user.id, trigger_type="plan")
    except ValueError as e:
        raise HTTPException(400, str(e))
    crud.log_operation(db, user, "execute", "plan", obj.id, obj.name)
    return records


@router.post("/{plan_id}/preview-excel")
async def preview_excel(plan_id: int, file: UploadFile, db: Session = Depends(get_db),
                        user: models.User = Depends(get_current_user)):
    """现场 Excel 执行前预解析（与 execute-excel 同一套匹配规则，不建记录不执行）：
    返回将展开的条目清单，供前端确认弹窗展示。解析失败与正式执行同口径 400。"""
    obj = _get_or_404(db, plan_id)
    content = await file.read()
    try:
        check_import_size(content)
        expansions = plan_excel_expansions(db, obj, file.filename, content)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not expansions:
        raise HTTPException(400, "Excel 内容与方案成员均不匹配"
                             "（worksheet 名须为成员用例名或其绑定数据集的 sheet 名）")
    items = []
    for case_id, rows in expansions.items():
        case = crud.get_testcase(db, case_id)
        for r in rows:
            items.append({"case_name": case.name if case else f"#{case_id}",
                          "dataset_label": (r.get("row") or {}).get("label", "")})
    return {"items": items, "total": len(items)}


@router.post("/{plan_id}/execute-excel", response_model=list[schemas.ExecutionRecordOut])
async def execute_excel(plan_id: int, file: UploadFile, db: Session = Depends(get_db),
                        user: models.User = Depends(get_current_user)):
    """现场 Excel 执行：上传数据集导出格式的 Excel（多套数据往右加列），worksheet 按
    成员用例名匹配——匹配到的成员每套数据展开一条记录，未匹配的成员按原配置照常执行。"""
    obj = _get_or_404(db, plan_id)
    content = await file.read()
    try:
        records = plan_executor.run_plan(db, obj, user.id, trigger_type="plan",
                                         excel_filename=file.filename, excel_content=content)
    except ValueError as e:
        raise HTTPException(400, str(e))
    crud.log_operation(db, user, "execute", "plan", obj.id,
                       f"{obj.name} Excel执行（{file.filename}，{len(records)} 条记录）")
    return records


@router.delete("/{plan_id}", response_model=schemas.MessageOut)
def delete(plan_id: int, db: Session = Depends(get_db),
           user: models.User = Depends(get_current_user)):
    obj = _get_or_404(db, plan_id)
    name = obj.name
    scheduler_service.remove_plan_job(plan_id)  # 先移除定时 job（若配过）再删，防空转
    db.delete(obj)  # items 级联（delete-orphan）；执行记录 plan_id 无外键、历史存活
    db.commit()
    crud.log_operation(db, user, "delete", "plan", obj.id, name)
    return {"message": "已删除"}
