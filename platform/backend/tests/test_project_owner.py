"""项目归属（两档权限）单测：transfer_owner 域函数 + 移交路由 + 归属回退口径。

真实 SQLite 内存库 + 直接调用路由/域函数（沿用 test_env_test_login_route.py 的做法，不启 TestClient）。

覆盖（与 fin-api-test da18b5b 同源）：
- 管理员能移交归属（PUT 带 owner_id）；创建人离职后项目换人管
- 成员不能移交（自己就是创建人也不行）
- 移交给不存在的用户 404
- 编辑表单不带 owner_id：照旧只改名和描述
- can_manage_project：归属为空时退回看创建人
"""
import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import crud, models, schemas
from app.auth import can_manage_project
from app.routers import projects as projects_router


@pytest.fixture()
def db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    models.Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


def _user(db, uid, username, role="member"):
    u = models.User(id=uid, username=username, password_hash="x", name=username, role=role)
    db.add(u)
    db.commit()
    return u


class TestTransferOwner:
    def test_hands_over_to_existing_user(self, db):
        alice = _user(db, 1, "alice")
        bob = _user(db, 2, "bob")
        project = models.Project(name="甲", owner_id=alice.id, created_by=alice.id)
        db.add(project)
        db.commit()

        assert crud.transfer_owner(db, project, bob.id) is True
        db.commit()  # 真实链路里 commit 在路由的 update_project 收尾
        db.expire_all()
        assert project.owner_id == bob.id

    def test_same_owner_is_noop(self, db):
        alice = _user(db, 1, "alice")
        project = models.Project(name="甲", owner_id=alice.id, created_by=alice.id)
        db.add(project)
        db.commit()

        assert crud.transfer_owner(db, project, alice.id) is False

    def test_unknown_user_raises_404(self, db):
        alice = _user(db, 1, "alice")
        project = models.Project(name="甲", owner_id=alice.id, created_by=alice.id)
        db.add(project)
        db.commit()

        with pytest.raises(HTTPException) as e:
            crud.transfer_owner(db, project, 999)
        assert e.value.status_code == 404
        assert "不存在" in e.value.detail


class TestHandoverRoute:
    def test_admin_can_hand_a_project_over(self, db):
        alice = _user(db, 1, "alice")
        bob = _user(db, 2, "bob")
        admin = _user(db, 9, "boss", role="admin")
        project = models.Project(name="甲", owner_id=alice.id, created_by=alice.id)
        db.add(project)
        db.commit()

        out = projects_router.update(project.id, schemas.ProjectUpdate(owner_id=bob.id), db=db, user=admin)

        assert out.owner_id == bob.id

    def test_member_cannot_hand_it_over(self, db):
        alice = _user(db, 1, "alice")
        bob = _user(db, 2, "bob")
        project = models.Project(name="甲", owner_id=alice.id, created_by=alice.id)
        db.add(project)
        db.commit()

        with pytest.raises(HTTPException) as e:
            projects_router.update(project.id, schemas.ProjectUpdate(owner_id=bob.id), db=db, user=alice)
        assert e.value.status_code == 403
        db.expire_all()
        assert project.owner_id == alice.id  # 没动

    def test_form_without_owner_changes_nothing(self, db):
        alice = _user(db, 1, "alice")
        project = models.Project(name="甲", owner_id=alice.id, created_by=alice.id)
        db.add(project)
        db.commit()

        out = projects_router.update(project.id, schemas.ProjectUpdate(name="改名"), db=db, user=alice)

        assert out.name == "改名"
        assert out.owner_id == alice.id


class TestOwnerFallback:
    def test_owner_id_empty_falls_back_to_created_by(self, db):
        """迁移之后、重启之前旧代码建的项目归属为空：权限按创建人算"""
        alice = _user(db, 1, "alice")
        member = _user(db, 2, "m")
        project = models.Project(name="旧项目", owner_id=None, created_by=alice.id)
        db.add(project)
        db.commit()

        assert can_manage_project(alice, project) is True
        assert can_manage_project(member, project) is False

    def test_missing_project_only_admin(self):
        member = models.User(id=1, username="m", role="member")
        admin = models.User(id=2, username="a", role="admin")

        assert can_manage_project(admin, None) is True
        assert can_manage_project(member, None) is False
