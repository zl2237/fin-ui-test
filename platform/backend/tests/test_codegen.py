"""codegen 转化模式：格式校验 + 密码脱敏 + 落库映射复用。

不启 TestClient：直接测纯函数 + 构造 GeneratedCase 调 _map_to_platform_case。
"""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import models
from app.services.ai_case_generator import _map_to_platform_case
from app.services.ai_case_schema import GeneratedCase, GeneratedScope, GeneratedStep
from app.services.codegen import (MASK, build_codegen_command,
                                  sanitize_codegen_script, validate_codegen_script)

VALID_SCRIPT = '''import re
from playwright.sync_api import Page, expect

async def run(page: Page) -> None:
    page.goto("https://x.com/#/login")
    page.get_by_placeholder("用户名").click()
    page.get_by_placeholder("用户名").fill("admin")
    page.get_by_placeholder("密码").fill("secret123")
    page.get_by_role("button", name="登录").click()
    page.goto("https://x.com/#/orders")
    page.locator("#new-order").click()
    page.get_by_placeholder("客户名称").fill("测试客户")
'''

NO_ACTION_SCRIPT = "just some random text without any playwright code at all, nothing here"


class TestValidate:
    def test_valid_script_passes(self):
        assert validate_codegen_script(VALID_SCRIPT) is None

    def test_too_short_rejected(self):
        assert "过短" in validate_codegen_script("short")

    def test_no_async_def_rejected(self):
        assert "async def" in validate_codegen_script(NO_ACTION_SCRIPT)

    def test_no_action_rejected(self):
        script = "async def run(page):\n    pass  # 空函数体没有 page 动作调用"
        reason = validate_codegen_script(script)
        assert reason is not None


class TestSanitize:
    def test_password_fill_masked(self):
        out, n = sanitize_codegen_script(VALID_SCRIPT)
        assert "secret123" not in out
        assert MASK in out
        assert n == 1

    def test_non_password_fill_kept(self):
        out, n = sanitize_codegen_script(VALID_SCRIPT)
        assert '"admin"' in out and '"测试客户"' in out

    def test_locator_password_selector_masked(self):
        script = ('async def run(page):\n'
                  '    page.locator("input[type=password]").fill("p@ss")\n')
        out, n = sanitize_codegen_script(script)
        assert "p@ss" not in out and n == 1

    def test_page_fill_form_masked(self):
        script = ('async def run(page):\n'
                  '    page.fill("#pwd", "abc")\n')
        out, n = sanitize_codegen_script(script)
        assert '"abc"' not in out and n == 1


def test_build_codegen_command():
    cmd = build_codegen_command("https://x.com", "order_flow.py")
    assert "playwright codegen --target python -o order_flow.py https://x.com" == cmd


@pytest.fixture()
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    models.Base.metadata.create_all(engine)
    sess = sessionmaker(bind=engine)()
    yield sess
    sess.close()


def _env(session):
    env = models.Environment(project_id=1, name="dev", base_url="https://x.com")
    session.add(env)
    session.add(models.Project(id=1, name="P"))
    session.commit()
    return env


def test_codegen_case_mapping_reuses_login_filter(db):
    """转化模式落库复用 _map_to_platform_case：登录域剔除、元素入库、草稿用例"""
    env = _env(db)
    rec = models.AiGenerationRecord(project_id=1, status="success", mode="codegen")
    rec.env = env
    case = GeneratedCase(
        case_name="AI生成-建单流程", description="覆盖建单",
        scopes=[GeneratedScope(scope="login", zh="登录页"),
                GeneratedScope(scope="order_list", zh="订单列表")],
        steps=[
            GeneratedStep(description="打开登录页", action="goto", page_scope="login",
                          url="https://x.com/#/login"),
            GeneratedStep(description="填密码", action="fill", page_scope="login",
                          element_key="pwd_input", placeholder="密码", value="__PASSWORD__"),
            GeneratedStep(description="进订单列表", action="goto", page_scope="order_list",
                          url="https://x.com/#/orders"),
            GeneratedStep(description="点新建", action="click", page_scope="order_list",
                          element_key="create_btn", css="#new-order"),
            GeneratedStep(description="截图", action="screenshot", page_scope="order_list"),
        ],
        dataset_fields={})
    result = _map_to_platform_case(db, rec, case)
    db.commit()
    scopes = [n["data"]["scope"] for n in result.dag_config["nodes"]]
    assert "login" not in scopes
    assert {e.element_key for e in db.query(models.UiElement).all()} == {"create_btn"}
