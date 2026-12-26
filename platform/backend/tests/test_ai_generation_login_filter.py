"""AI 用例映射：登录步骤剔除（平台执行时自动登录，用例不含登录节点）。

不启 TestClient：直接构造 GeneratedCase 调 _map_to_platform_case（SQLite 内存库建真实表）。
"""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import models, schemas
from app.services.ai_case_generator import _map_to_platform_case
from app.services.ai_case_schema import GeneratedCase, GeneratedScope, GeneratedStep


@pytest.fixture()
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    models.Base.metadata.create_all(engine)
    sess = sessionmaker(bind=engine)()
    yield sess
    sess.close()


def _record(env=None):
    rec = models.AiGenerationRecord(project_id=1, status="success")
    rec.env = env
    return rec


def _case_with_login() -> GeneratedCase:
    """登录域 + 业务域混合的输出：登录域一节点，业务域里还混进一个登录页 goto"""
    return GeneratedCase(
        case_name="测试-建单流程",
        description="覆盖建单主流程",
        scopes=[
            GeneratedScope(scope="login", zh="登录页"),
            GeneratedScope(scope="order_list", zh="订单列表"),
        ],
        steps=[
            GeneratedStep(description="打开登录页", action="goto", page_scope="login",
                          url="https://x.com/#/login"),
            GeneratedStep(description="填用户名", action="fill", page_scope="login",
                          element_key="username_input", css="#u", value="admin"),
            GeneratedStep(description="点登录按钮", action="click", page_scope="login",
                          element_key="login_btn", css="#btn"),
            GeneratedStep(description="回到登录页（AI 乱插）", action="goto", page_scope="order_list",
                          url="https://x.com/#/login?redirect=%2F"),
            GeneratedStep(description="进订单列表", action="goto", page_scope="order_list",
                          url="https://x.com/orders"),
            GeneratedStep(description="点新建按钮", action="click", page_scope="order_list",
                          element_key="create_btn", css="#new"),
            GeneratedStep(description="截图留证", action="screenshot", page_scope="order_list"),
        ],
        dataset_fields={},
    )


def _env(session):
    env = models.Environment(project_id=1, name="dev", base_url="https://x.com")
    session.add(env)
    session.add(models.Project(id=1, name="P"))
    session.commit()
    return env


def test_login_scope_dropped_entirely(db):
    """登录域步骤与元素都不落库：不出登录节点、登录元素不入元素库"""
    env = _env(db)
    rec = _record(env)
    case = _map_to_platform_case(db, rec, _case_with_login())
    db.commit()

    dag = case.dag_config
    scopes = [n["data"]["scope"] for n in dag["nodes"]]
    assert "login" not in scopes
    assert scopes == ["order_list"]
    # 登录元素不入元素库
    keys = {e.element_key for e in db.query(models.UiElement).all()}
    assert "username_input" not in keys and "login_btn" not in keys
    assert "create_btn" in keys


def test_login_goto_inside_business_scope_dropped(db):
    """业务域里混进的登录页 goto 被剔除，但该域其余步骤保留"""
    env = _env(db)
    rec = _record(env)
    case = _map_to_platform_case(db, rec, _case_with_login())
    db.commit()

    cfg = {c.node_id: c.ui_params for c in db.query(models.CaseNodeConfig).all()}
    order_steps = cfg["node_1"]["steps"]
    assert not any("/login" in (s.get("url") or "") for s in order_steps)
    # 业务 goto 保留，且首步是 goto（非 goto 自动补 base_url 跳转）
    assert order_steps[0]["action"] == "goto"


def test_pure_login_case_yields_empty_nodes(db):
    """整份输出只有登录步骤时不产生空节点（防御，不生成节点）"""
    env = _env(db)
    rec = _record(env)
    case = GeneratedCase(
        case_name="纯登录", description="只有登录",
        scopes=[GeneratedScope(scope="login", zh="登录页")],
        steps=[GeneratedStep(description="打开登录页", action="goto", page_scope="login",
                             url="https://x.com/#/login")],
        dataset_fields={},
    )
    result = _map_to_platform_case(db, rec, case)
    assert result.dag_config["nodes"] == []
