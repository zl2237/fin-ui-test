"""AI 生成任务取消：杀子进程 + 状态流转 + 路由校验。

不启 TestClient（仓库约定）：直接调服务函数与路由函数。
"""
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.routers.ai_generations import cancel_generation_route
from app.services import ai_case_generator as svc


class FakeProc:
    """模拟 Popen：poll/kill/communicate 够用即可"""
    def __init__(self, alive=True):
        self._alive = alive
        self.killed = False

    def poll(self):
        return None if self._alive else 0

    def kill(self):
        self.killed = True
        self._alive = False

    def communicate(self, timeout=None):
        return "", ""


class FakeDb:
    def __init__(self, record):
        self.record = record
        self.committed = False
        self.added = []

    def get(self, model, _id):
        return self.record

    def add(self, obj):
        self.added.append(obj)

    def commit(self):
        self.committed = True

    def refresh(self, obj):
        pass


def _record(status="running"):
    return SimpleNamespace(id=7, project_id=1, status=status, error=None,
                           duration_s=None, case_id=None)


def _user():
    return SimpleNamespace(id=1, username="admin", role="admin")


# ==================== 服务层：cancel_generation ====================
class TestCancelGeneration:
    def test_kills_alive_proc(self, monkeypatch):
        proc = FakeProc(alive=True)
        monkeypatch.setattr(svc, "_RUNNING_PROCS", {7: proc})
        assert svc.cancel_generation(7) is True
        assert proc.killed is True

    def test_finished_proc_returns_false(self, monkeypatch):
        monkeypatch.setattr(svc, "_RUNNING_PROCS", {7: FakeProc(alive=False)})
        assert svc.cancel_generation(7) is False

    def test_missing_record_returns_false(self, monkeypatch):
        monkeypatch.setattr(svc, "_RUNNING_PROCS", {})
        assert svc.cancel_generation(999) is False


# ==================== 路由层：cancel_generation_route ====================
class TestCancelRoute:
    def test_running_record_cancelled_and_killed(self, monkeypatch):
        proc = FakeProc(alive=True)
        monkeypatch.setattr(svc, "_RUNNING_PROCS", {7: proc})
        rec = _record("running")
        db = FakeDb(rec)
        out = cancel_generation_route(7, db, _user())
        assert "已终止" in out["message"]
        assert rec.status == "cancelled"
        assert proc.killed is True
        assert db.committed is True

    def test_finished_record_raises_400(self, monkeypatch):
        monkeypatch.setattr(svc, "_RUNNING_PROCS", {7: FakeProc(alive=False)})
        with pytest.raises(HTTPException) as exc:
            cancel_generation_route(7, FakeDb(_record("success")), _user())
        assert exc.value.status_code == 400
        assert "已结束" in exc.value.detail

    def test_missing_record_raises_404(self, monkeypatch):
        monkeypatch.setattr(svc, "_RUNNING_PROCS", {})
        db = FakeDb(None)
        with pytest.raises(HTTPException) as exc:
            cancel_generation_route(999, db, _user())
        assert exc.value.status_code == 404
