"""方案执行器：一键执行与方案定时的唯一编排入口。

唯一模式（2026-11-12 B3 删链定案）：成员相互独立并行（无依赖、无变量传递、
无阻断），各自「选中数据集 × 全部 sheet × run_count」条记录按 plan.concurrency
平铺进批次线程池。旧串行链（mode/rounds/pass_vars、__prev__ 相邻传参、
每轮取下一 sheet）已整体退役——多场景改由「单用例 + 多选数据集（全 sheet
展开）」承接，跨用例依赖改由组合/融合用例承接。

两阶段执行（run_plan 核心不变量）：
①预检全部成员——环境绑定 + plan_case_expansion 只读试算（dataset 悬空、
  无 sheet、row_index 失效均在此报错），失败抛 ValueError，零记录产生；
②建记录——逐成员 build_launch_plan（成员级数据集多选 + run_count）后
  一次 commit_launch 并行提交。
预检必须先于建记录：create_execution 逐条 commit，先建后检会产生半批 running。
"""
from datetime import datetime

from sqlalchemy.orm import Session

from .. import crud, models
from . import dataset_service
from .dataset_excel import check_import_size, plan_excel_expansions
from .execution_launcher import build_launch_plan, commit_launch, validate_concurrency_for_cases

# 与 executions 路由的批量执行同上限（routers/executions.py MAX_RUN_COUNT）
MAX_RUN_COUNT = 9999


def validate_plan_items(db: Session, items: list) -> None:
    """保存时校验方案成员（全量校验，不落库；items 为 PlanItemIn 或同形对象）。

    - case 必须存在（可跨项目）
    - dataset_ids 内每个数据集须存在且属于该成员用例（复用执行面板换绑同口径）
    - run_count 1~9999
    """
    for i, item in enumerate(items, start=1):
        case = crud.get_testcase(db, item.case_id)
        if not case:
            raise ValueError(f"第 {i} 个成员的用例不存在（id={item.case_id}）")
        for ds_id in (item.dataset_ids or []):
            dataset_service.validate_binding(db, case, ds_id)
        if not 1 <= item.run_count <= MAX_RUN_COUNT:
            raise ValueError(f"第 {i} 个成员「{case.name}」执行次数须在 1~{MAX_RUN_COUNT} 之间")


def _ensure_item_env(db: Session, case) -> None:
    """成员环境绑定预检（无副作用；数据集展开校验见 _validate_item_launchable）。"""
    if not case.env_id:
        raise ValueError(f"成员「{case.name}」未绑定执行环境，请先在用例列表的「执行环境」列选择")
    if not crud.get_environment(db, case.env_id):
        raise ValueError(f"成员「{case.name}」绑定的环境已不存在（id={case.env_id}），请重新绑定")


def _validate_item_launchable(db: Session, item: models.ExecutionPlanItem, case) -> None:
    """执行预检（无副作用）：环境绑定 + 数据集展开试算，口径与真实执行 100% 一致。"""
    _ensure_item_env(db, case)
    dataset_service.plan_case_expansion(db, case, dataset_ids=item.dataset_ids)


def run_plan(db: Session, plan: models.ExecutionPlan, user_id: int, *,
             trigger_type: str = "plan",
             excel_filename: str | None = None, excel_content: bytes | None = None) -> list[models.ExecutionRecord]:
    """执行方案：预检 → 建记录 → 并行提交。

    trigger_type：'plan'（一键）/ 'plan_schedule'（方案定时）。
    excel_content 非空 = 现场 Excel 执行：worksheet 按成员用例名匹配，匹配到的成员
    每套数据（每个数据列）展开一条记录（run_count 不叠加），未匹配的成员按原配置照常执行。
    任何成员不可执行、Excel 无匹配：抛 ValueError（调用方转 400 或定时跳过本轮），零记录产生。
    返回本次产生的全部执行记录（含各成员 数据集×sheet×run_count 展开）。
    """
    items = sorted(plan.items, key=lambda x: x.sort_order)
    if not items:
        raise ValueError("方案未配置成员，请先在方案编辑中添加用例")

    # 现场 Excel：解析并按用例名匹配成员（无任何匹配 → 报错，零记录产生）
    expansions: dict[int, list[dict]] = {}
    if excel_content:
        check_import_size(excel_content)
        expansions = plan_excel_expansions(db, plan, excel_filename, excel_content)
        if not expansions:
            raise ValueError("Excel 内容与方案成员均不匹配"
                             "（worksheet 名须为成员用例名或其绑定数据集的 sheet 名，"
                             "建议直接上传数据集页导出的文件）")

    # 阶段 1：全量预检（只读）——任何失败在产生记录前抛出
    for item in items:
        case = crud.get_testcase(db, item.case_id)
        if not case:
            raise ValueError(f"成员用例已不存在（id={item.case_id}），请移除后重试")
        if case.id in expansions:
            # 现场 Excel 成员：环境校验保留，数据集展开换成 Excel 自备条目（每套一条）
            _ensure_item_env(db, case)
        else:
            _validate_item_launchable(db, item, case)
    # 并发上限按成员类型收敛（含 UI 用例 ≤ 浏览器槽位；定时触发同样经此兜底）
    validate_concurrency_for_cases(db, plan.concurrency or 1,
                                   [i.case_id for i in items])

    # 阶段 2：逐成员发射（成员级数据集多选 + 次数；Excel 成员展开条目覆盖）
    plans = []
    for item in items:
        case = crud.get_testcase(db, item.case_id)
        if case is None:  # 阶段 1 已校验存在，此处仅收敛类型（防中途被删）
            raise ValueError(f"成员用例已不存在（id={item.case_id}），请移除后重试")
        plans.append((case, build_launch_plan(
            db, case, user_id,
            trigger_type=trigger_type,
            dataset_ids=item.dataset_ids,
            run_count=item.run_count,
            plan_id=plan.id,
            explicit_items=expansions.get(case.id))))

    commit_launch([p for _, p in plans], concurrency=plan.concurrency)

    plan.last_run_at = datetime.now()
    db.commit()

    records = [r for _, p in plans for r in p.records]
    _spawn_plan_notify_watcher(plan.id, [r.id for r in records])
    return records


# ============ 方案聚合通知（方案成员不逐条通知，全量结束后一条汇总） ============

def _spawn_plan_notify_watcher(plan_id: int, record_ids: list) -> None:
    """批次线程池收尾看门狗：无统一收尾点，起后台线程轮询至全部终态。

    5s 粒度轮询（通知延迟可接受）；24h 上限后仍发（带未结束计数）。
    """
    import threading
    from ..database import SessionLocal

    threading.Thread(target=_watch_and_notify, args=(SessionLocal, plan_id, record_ids),
                     name=f"plan-notify-{plan_id}", daemon=True).start()


def _watch_and_notify(SessionLocal, plan_id: int, record_ids: list) -> None:
    import time
    from .notifier import send_plan_notify

    def _all_terminal(db) -> bool:
        rows = (db.query(models.ExecutionRecord.status)
                .filter(models.ExecutionRecord.id.in_(record_ids)).all())
        return bool(rows) and all(s in ("success", "failed", "terminated") for (s,) in rows)

    for _ in range(12 * 60 * 24):  # 24h @ 5s
        time.sleep(5)
        db = SessionLocal()
        try:
            if _all_terminal(db):
                send_plan_notify(db, plan_id, record_ids)
                return
        finally:
            db.close()
    db = SessionLocal()  # 超时兜底：仍发聚合（含未结束计数）
    try:
        send_plan_notify(db, plan_id, record_ids)
    finally:
        db.close()
