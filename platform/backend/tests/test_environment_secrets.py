"""环境密钥脱敏：下发遮蔽、空值保留、MASK 还原、新值覆盖。

纯函数直测，不启 TestClient（路由行为另由既有环境测试覆盖）。
"""
from app.services.environment_secrets import (
    MASK, mask_environment_config, restore_masked, restore_environment_update,
)


class TestMask:
    def test_db_password_masked(self):
        out = mask_environment_config("db_config", {"host": "h", "password": "p@ss"})
        assert out == {"host": "h", "password": MASK}

    def test_login_body_password_masked(self):
        cfg = {"login_path": "/login", "login_body": {"username": "u", "password": "x"},
               "token_jsonpath": "$.data.token"}
        out = mask_environment_config("login_config", cfg)
        assert out["login_body"]["password"] == MASK
        # 非密钥键原样（username / token_jsonpath / login_path 都不是凭证）
        assert out["login_body"]["username"] == "u"
        assert out["token_jsonpath"] == "$.data.token"

    def test_wecom_webhook_masked(self):
        cfg = {"wecom_webhook": "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=abc",
               "enable_on_failure": True}
        out = mask_environment_config("notify_config", cfg)
        assert out["wecom_webhook"] == MASK
        assert out["enable_on_failure"] is True

    def test_email_auth_code_masked(self):
        cfg = {"email": {"smtp_host": "s", "auth_code": "c"}}
        out = mask_environment_config("notify_config", cfg)
        assert out["email"]["auth_code"] == MASK
        assert out["email"]["smtp_host"] == "s"

    def test_common_headers_auth_masked(self):
        out = mask_environment_config("common_headers", {"Authorization": "Bearer t", "X-Trace": "1"})
        assert out["Authorization"] == MASK
        assert out["X-Trace"] == "1"

    def test_empty_values_kept(self):
        """空值不遮：区分「没配」与「配了」，前端留空即视为未配置"""
        out = mask_environment_config("db_config", {"password": "", "host": ""})
        assert out == {"password": "", "host": ""}

    def test_does_not_mutate_input(self):
        cfg = {"db": {"password": "secret"}}
        mask_environment_config("db_config", cfg)
        assert cfg["db"]["password"] == "secret"


class TestRestore:
    def test_mask_restored_from_db(self):
        current = {"password": "real", "host": "h"}
        incoming = {"password": MASK, "host": "h2"}
        assert restore_masked(current, incoming) == {"password": "real", "host": "h2"}

    def test_new_value_overwrites(self):
        assert restore_masked({"password": "old"}, {"password": "new"}) == {"password": "new"}

    def test_cleared_value_stays_cleared(self):
        assert restore_masked({"password": "old"}, {"password": ""}) == {"password": ""}

    def test_mask_without_db_value_kept_literal(self):
        """库中无值时占位符按字面保留（不会凭空造出密钥）"""
        assert restore_masked({}, {"password": MASK}) == {"password": MASK}

    def test_restore_environment_update_only_touched_fields(self):
        class Env:
            db_config = {"password": "real"}
            login_config = {"login_body": {"password": "p"}}
            notify_config = None
            common_headers = {}
        payload = {"db_config": {"password": MASK}, "name": "n"}
        out = restore_environment_update(Env(), payload)
        assert out["db_config"]["password"] == "real"
        assert "login_config" not in out  # 未提交的列不处理
        assert out["name"] == "n"
