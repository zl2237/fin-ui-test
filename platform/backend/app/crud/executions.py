"""executions 域：执行记录的创建与清理。

router 只管 HTTP 语义与触发线程池；记录创建/批量创建/清理收敛到此，
消除 router 内联 ORM 与 legacy 中无人调用的 create_execution 死代码。
"""
from datetime import datetime, timedelta

from sqlalchemy import func
from sqlalchemy.orm import Session

from .. import models


def create_execution(db: Session, case_id: int, env_id: int | None, user_id: int,
                     trigger_type: str = "manual",
                     dataset_id: int | None = None, dataset_row: dict | None = None,
                     plan_id: int | None = None) -> models.ExecutionRecord:
    """创建 running 状态的执行记录（触发执行前先落库，前端立即可轮询）。

    dataset_id/dataset_row：数据驱动执行时的数据行快照（失败可溯源是哪行）。
    plan_id：执行方案来源（一键/定时触发时传入，溯源无外键）。
    """
    record = models.ExecutionRecord(
        case_id=case_id, env_id=env_id, status="running", created_by=user_id,
        trigger_type=trigger_type, dataset_id=dataset_id, dataset_row=dataset_row,
        plan_id=plan_id,
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    return record


# 僵尸 running 判定阈值：进程重启会杀执行线程，记录永远停在 running（无结束回调）。
# 超过该时长的 running 视为僵尸，不再据此拦截保存（误拦会让用例永远无法修改）
_RUNNING_ZOMBIE_HOURS = 6


def running_execution_of(db: Session, case_id: int) -> models.ExecutionRecord | None:
    """用例当前执行中的记录（用于保存拦截）。僵尸 running（超时未结束）返回 None。"""
    cutoff = datetime.now() - timedelta(hours=_RUNNING_ZOMBIE_HOURS)
    return (db.query(models.ExecutionRecord)
            .filter(models.ExecutionRecord.case_id == case_id,
                    models.ExecutionRecord.status == "running",
                    models.ExecutionRecord.started_at >= cutoff)
            .order_by(models.ExecutionRecord.id.desc())
            .first())


def ensure_case_not_running(db: Session, case_id: int, what: str = "保存") -> None:
    """执行中的用例禁止改编排/数据集（运行线程读的是库内配置，改了会串版本）。
    命中抛 ValueError，由路由层转 409 提示。"""
    rec = running_execution_of(db, case_id)
    if rec:
        rid = f"#{rec.id}" if rec.id else ""
        raise ValueError(
            f"用例正在执行中{rid}，为避免运行与编辑串版本，{what}已被阻止；"
            f"请等执行结束，或到执行记录中手动终止后再保存")


def cleanup_old_records(db: Session, cutoff: datetime, project_id: int | None = None) -> int:
    """删除 started_at 早于 cutoff 的执行记录（Step/Assertion 级联），返回删除数。

    project_id 有值时只清这个项目的（按执行记录所属的用例归到项目上）：
    项目归属人只能清自己项目的记录，全库清理仍是管理员的事。
    按主键整批删除：并发清理时后到的一方不再因为「要删的行已经被删掉」出错
    （MySQL 上逐个 ORM 删除会这样）。
    """
    q = db.query(models.ExecutionRecord.id).filter(models.ExecutionRecord.started_at < cutoff)
    if project_id is not None:
        q = q.join(models.TestCase, models.ExecutionRecord.case_id == models.TestCase.id).filter(
            models.TestCase.project_id == project_id
        )
    ids = [row[0] for row in q.all()]
    if not ids:
        return 0
    # 步骤明细（断言结果内嵌在步骤行里）先按 execution_id 整批删，再删记录本身
    db.query(models.StepRecord).filter(models.StepRecord.execution_id.in_(ids)).delete(synchronize_session=False)
    deleted = db.query(models.ExecutionRecord).filter(models.ExecutionRecord.id.in_(ids)).delete(synchronize_session=False)
    db.commit()
    return deleted


def touch_case_last_exec(db: Session, record: models.ExecutionRecord) -> None:
    """执行终结后回写用例最近执行时间/结果（列表排序与一眼判读用）。

    幂等，失败静默：统计列不在执行关键路径上，回写异常不得影响执行收尾。
    批量执行下多行并发回写同一用例时最后写者胜——各行 started_at 同批近同，
    语义仍是「最近一次执行」。
    """
    if record.status == "running":
        return
    cid = getattr(record, "case_id", None)
    if cid is None:
        return
    try:
        db.query(models.TestCase).filter(models.TestCase.id == cid).update(
            {models.TestCase.last_exec_at: record.started_at,
             models.TestCase.last_exec_status: record.status},
            synchronize_session=False,
        )
        db.commit()
    except Exception as e:  # noqa: BLE001
        print(f"[最近执行回写] case#{cid} 回写失败（忽略）: {e}")


def aggregate_stats(db: Session, project_id: int | None, days: int) -> dict:
    """近 N 天执行统计（数据库端 group_by 聚合）：{count, passed, rate, days}。

    rate=None 表示窗口内无执行记录；工作台与 /executions/stats 共用口径。
    """
    since = datetime.now() - timedelta(days=days)
    # ExecutionRecord 无 created_at，时间口径用 started_at（default=now）
    q = db.query(models.ExecutionRecord).filter(models.ExecutionRecord.started_at >= since)
    if project_id is not None:
        q = q.join(models.TestCase, models.ExecutionRecord.case_id == models.TestCase.id) \
             .filter(models.TestCase.project_id == project_id)
    rows = q.with_entities(models.ExecutionRecord.status, func.count()) \
            .group_by(models.ExecutionRecord.status).all()
    by_status = {s: c for s, c in rows}
    total = sum(by_status.values())
    passed = by_status.get("success", 0)
    return {"count": total, "passed": passed,
            "rate": round(passed * 100 / total) if total else None, "days": days}
