"""历史遗留工具收编（原项目根 utils/ + db/，2026-12-29 迁入）。

这些模块来自 autotest-playwright 时代，靠 path_setup 把仓库根塞进 sys.path
才能 import。收编为常规包后path_setup 删除，import 路径与其它 app 模块一致。

- http_client / exceptions：HTTP 请求 + 401 自动重登 + 业务码校验（API 节点运行时核）
- db_client：MySQL 查询（查库参数 / SQL 断言）
- generator_util：内置函数（提单号/发票号/UUID，见 engine/functions.py）
- wecom_util / log_util / common_util：企微机器人 + 日志 + 目录常量
"""
