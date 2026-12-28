"""AI 生成的登录态注入与提示词登录策略 单测。

用例 308 教训锁行为：探索浏览器必须与运行时会话同源（EnvTokenCache/API 登录注入），
AI 不再自行摸索登录；注入失效（重定向登录页）时如实报失败而非自行登录；
定位候选规则强化（多候选 + 禁脆弱结构 CSS）。
"""
from types import SimpleNamespace
from unittest.mock import patch

from app.services.ai_case_schema import (LOGIN_POLICY_FALLBACK, LOGIN_POLICY_INJECTED,
                                         PROMPT_TEMPLATE)
from app.services import ai_case_generator as gen


# ============ 平台侧登录态解析 ============

class TestResolveInjectCookie:
    def _env(self, cookie_name="fin_token"):
        return SimpleNamespace(id=7, base_url="https://demo.example.com",
                               browser_config={"inject_token_cookie": cookie_name})

    def test_token_cache_hit_returns_cookie(self):
        with patch("app.services.token_cache.EnvTokenCache") as cache:
            cache.get.return_value = "tok-1"
            got = gen._resolve_inject_cookie(self._env(), "https://demo.example.com")
        assert got == {"name": "fin_token", "value": "tok-1", "url": "https://demo.example.com"}
        cache.get.assert_called_once_with(7)

    def test_empty_cache_falls_back_to_api_login(self):
        with patch("app.services.token_cache.EnvTokenCache") as cache, \
             patch("app.services.runtime_service.build_http_client") as mk_client, \
             patch("app.services.runtime_service.login") as api_login:
            cache.get.side_effect = [None, "tok-2"]
            got = gen._resolve_inject_cookie(self._env(), "https://demo.example.com")
        assert got["value"] == "tok-2"
        api_login.assert_called_once_with(mk_client.return_value, self._env())

    def test_no_cookie_config_returns_none(self):
        env = SimpleNamespace(id=7, base_url="https://demo.example.com", browser_config={})
        assert gen._resolve_inject_cookie(env, "https://demo.example.com") is None

    def test_login_failure_degrades_to_none(self):
        with patch("app.services.token_cache.EnvTokenCache") as cache:
            cache.get.return_value = None
            import app.services.runtime_service as rt
            with patch.object(rt, "login", side_effect=RuntimeError("登录失败")):
                assert gen._resolve_inject_cookie(self._env(), "https://demo.example.com") is None


# ============ 提示词登录策略 ============

class TestLoginPolicyPrompt:
    def test_injected_policy_forbids_any_login(self):
        text = LOGIN_POLICY_INJECTED.format(base_url="https://x.example.com")
        assert "注入环境登录态" in text
        assert "禁止任何登录动作" in text
        assert "如实判定本次探索失败" in text  # 注入失效：报失败而非自行登录

    def test_fallback_policy_keeps_explore_login(self):
        text = LOGIN_POLICY_FALLBACK.format(base_url="https://x.example.com")
        assert "自行登录" in text and "不要包含任何登录动作" in text

    def test_template_requires_login_policy_placeholder(self):
        import pytest
        out = PROMPT_TEMPLATE.format(task="T", login_policy="POLICY", case_name_hint="H")
        assert "POLICY" in out and "H" in out and "T" in out
        with pytest.raises(KeyError):
            PROMPT_TEMPLATE.format(task="T", case_name_hint="H")  # 缺 login_policy 必然报错，防漏拼

    def test_locator_rules_strengthened(self):
        out = PROMPT_TEMPLATE.format(task="T", login_policy="P", case_name_hint="H")
        assert "2~3" in out  # 多候选
        assert ":nth-of-type" in out and "禁止" in out  # 禁脆弱结构 CSS


# ============ 探索 runner：注入入口与回退（browser_use_runner 在平台 venv 可导入） ============

class TestRunnerInject:
    def test_no_cookie_or_chrome_returns_none(self):
        import sys
        from pathlib import Path
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
        import browser_use_runner as runner
        assert runner._launch_logged_in_browser({}) is None
        assert runner._launch_logged_in_browser(
            {"inject_cookie": {"name": "a", "value": "b"}}) is None  # 无 chrome_path
        assert runner._launch_logged_in_browser(
            {"chrome_path": "/no/such/chrome",
             "inject_cookie": {"name": "a", "value": "b", "url": "https://x"}}) is None

    def test_cdp_set_cookie_unreachable_returns_false(self):
        import sys
        from pathlib import Path
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
        import browser_use_runner as runner
        # 无浏览器监听该端口：websockets 连接失败 → False（探索回退自行登录）
        assert runner._cdp_set_cookies(
            "ws://127.0.0.1:19999/devtools/browser/uuid",
            [{"name": "a", "value": "b", "url": "https://x"}]) is False
