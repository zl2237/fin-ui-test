"""dataset_service 单测：数据集 CRUD + 单节点入参配置保存 + 删除级联。

seam：services/dataset_service.py 公开函数（SimpleNamespace ORM 替身 + mock crud 落库），
与 test_case_combine.py 同模式，不触真实数据库。

注：列 schema（columns）概念已随「入参收敛到数据集行」移除——行数据承载
{"nodes": {节点ID: {params}}}，列键合法性不再校验
（旧列校验用例已删除：重复列/非法列名/方括号键/行数据悬空列）。
"""
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app import models
from app.services import dataset_service as svc


def _fake_db():
    return SimpleNamespace()


# ============ 数据集 CRUD ============

class TestDatasetCrud:
    def test_create_dataset(self):
        """建数据集：基础字段落库；rows_data 原子写入（复制/克隆带行数据路径）"""
        added = []

        db = SimpleNamespace(add=added.append, flush=lambda: None,
                             commit=lambda: None, refresh=lambda o: None)
        ds = svc.create_dataset(db, project_id=1, case_id=9, name="运单数据", user_id=1,
                                rows_data=[{"nodes": {"n1": {"params": {}}}}])
        assert added[0] is ds and ds.name == "运单数据"
        assert ds.project_id == 1 and ds.case_id == 9
        assert added[1].row_index == 1
        assert added[1].data == {"nodes": {"n1": {"params": {}}}}

    def test_create_rejects_empty_name(self):
        """数据集名称不能为空"""
        with pytest.raises(ValueError, match="名称不能为空"):
            svc.create_dataset(_fake_db(), project_id=1, name="  ", user_id=1)

    def test_create_rejects_non_dict_row(self):
        """rows_data 元素必须是对象"""
        with pytest.raises(ValueError, match="必须是对象"):
            svc.create_dataset(SimpleNamespace(add=lambda o: None, flush=lambda: None),
                               project_id=1, name="坏行", user_id=1, rows_data=["x"])

    def test_update_dataset_rejects_empty_name(self):
        """改名传空串 → 拒绝"""
        ds = SimpleNamespace(id=1, name="旧名", description=None)
        with patch.object(svc.crud, "get_dataset", return_value=ds):
            with pytest.raises(ValueError, match="名称不能为空"):
                svc.update_dataset(_fake_db(), 1, name="  ")

    def test_delete_rejects_when_bound(self):
        """数据集被用例绑定（bound）→ 删除拒绝"""
        with patch.object(svc.crud, "get_dataset",
                          return_value=SimpleNamespace(id=1, bound=True)):
            with pytest.raises(ValueError, match="bound|取消勾选"):
                svc.delete_dataset(_fake_db(), 1)

    def test_list_by_project(self):
        """项目级清单：join 归属用例按项目过滤（独立数据集管理页数据源）"""
        ds = SimpleNamespace(id=1, case_id=9)
        db = SimpleNamespace(query=lambda *a, **k: SimpleNamespace(
            join=lambda *a, **k: SimpleNamespace(
                filter=lambda *a, **k: SimpleNamespace(
                    order_by=lambda *a, **k: SimpleNamespace(all=lambda: [ds])))))
        assert svc.list_by_project(db, 7) == [ds]

    def test_delete_cascades_rows(self):
        """删除数据集级联删行"""
        deleted = {}
        with patch.object(svc.crud, "get_dataset",
                          return_value=SimpleNamespace(id=1, case_id=5, bound=False)):
            db = SimpleNamespace(
                query=lambda *a, **k: SimpleNamespace(
                    filter=lambda *a, **k: SimpleNamespace(
                        count=lambda: 3,
                        delete=lambda: deleted.update(rows=True))),
                delete=lambda o: deleted.update(ds=True), commit=lambda: None,
            )
            svc.delete_dataset(db, 1)
        assert deleted.get("rows") is True and deleted.get("ds") is True


# ============ 删除级联（case_id 外键防 500） ============

class TestDeleteCascade:
    """数据集不在 Project/TestCase 的 ORM 级联链上（case_id FK RESTRICT），
    删用例/项目前须先清数据集及行——锁住 crud.delete_testcase / crud.delete_project 的清理顺序。"""

    def _db_spy(self, ds_ids):
        """替身 db：记录解绑/删行/删集/删宿主的顺序。
        query(DataSet).with_entities(DataSet.id) 拉归属列表；query(整模型) 链到 update/delete。"""
        calls = []

        class _Q:
            def __init__(self, target, id_col=False):
                self.target = target
                self.id_col = id_col or (target is models.DataSet.id)

            def filter(self, *a, **k):
                return self

            def with_entities(self, *ents):
                return _Q(ents[0] if ents else self.target, id_col=True)

            def all(self):
                return [(i,) for i in ds_ids] if self.id_col else []

            def update(self, values=None, synchronize_session=False):
                calls.append(f"update:{getattr(self.target, '__name__', 'col')}")

            def delete(self, synchronize_session=False):
                calls.append(f"del:{getattr(self.target, '__name__', 'col')}")

        db = SimpleNamespace(
            query=lambda m: _Q(m),
            delete=lambda o: calls.append(f"del_host:{type(o).__name__}"),
            commit=lambda: calls.append("commit"),
        )
        return db, calls

    def test_delete_testcase_clears_its_datasets_first(self):
        """删用例：先置空 AI 生成记录引用 → 删行 → 删数据集 → 删用例本体（外键安全顺序）"""
        from app.crud import legacy
        db, calls = self._db_spy(ds_ids=[7, 8])
        legacy.delete_testcase(db, SimpleNamespace(id=11))
        assert calls[:3] == ["update:AiGenerationRecord", "del:DataSetRow", "del:DataSet"]
        assert len(calls) == 5 and calls[3].startswith("del_host:") and calls[4] == "commit"

    def test_delete_project_clears_project_datasets_first(self):
        """删项目：先清项目名下数据集（行+集），再删项目（走既有 ORM 级联）"""
        from app.crud import legacy
        db, calls = self._db_spy(ds_ids=[7])
        legacy.delete_project(db, SimpleNamespace(id=3))
        assert calls[:2] == ["del:DataSetRow", "del:DataSet"]
        assert calls[2].startswith("del_host:") and calls[-1] == "commit"

    def test_delete_testcase_without_datasets_skips_cleanup(self):
        """用例名下无数据集：不动 DataSet 表，仅置空 AI 引用后直接删用例"""
        from app.crud import legacy
        db, calls = self._db_spy(ds_ids=[])
        legacy.delete_testcase(db, SimpleNamespace(id=11))
        assert calls == ["update:AiGenerationRecord", calls[1], "commit"]
        assert calls[1].startswith("del_host:")


# ============ 单节点入参配置保存（入参收敛到数据集行） ============

class TestSaveNodeConfig:
    """save_node_config：该节点的 params 整体替换写进数据集行"""

    def _fake_db(self, rows):
        """query(DataSetRow).filter().order_by().all() → rows；其余落库动作记录"""
        state = {"added": [], "commits": 0}

        class _RowQuery:
            def filter(self, *a, **k):
                return self

            def order_by(self, *a, **k):
                return self

            def all(self):
                return rows

            def first(self):
                return rows[0] if rows else None

        return SimpleNamespace(
            query=lambda *a, **k: _RowQuery(),
            add=state["added"].append,
            delete=lambda o: None,
            flush=lambda: None,
            commit=lambda: state.update(commits=state["commits"] + 1),
            refresh=lambda o: None,
        ), state

    def test_save_creates_row_when_absent(self):
        """数据集无行：自动建唯一一行（row_index=1），节点配置写进行内 nodes"""
        ds = SimpleNamespace(id=1, rows=[], updated_by=None)
        db, state = self._fake_db([])
        params = {"body": {"bl_no": {"source": "constant", "value": "BL1"}}}

        with patch.object(svc.crud, "get_dataset", return_value=ds):
            svc.save_node_config(db, 1, "n1", params, user_id=9)

        row = state["added"][0]
        assert row.row_index == 1
        assert row.data == {"nodes": {"n1": {"params": params}}}
        assert ds.updated_by == 9 and state["commits"] == 1

    def test_save_replaces_whole_node_config(self):
        """整体替换：该节点旧 params 不留残余，其他节点配置保留"""
        old_row = SimpleNamespace(dataset_id=1, row_index=1, data={"nodes": {
            "n1": {"params": {"body": {"old": {"source": "constant", "value": 1}}}},
            "n2": {"params": {"body": {}}},
        }})
        ds = SimpleNamespace(id=1, rows=[old_row], updated_by=None)
        db, state = self._fake_db([old_row])
        params = {"body": {"new": {"source": "ref", "node_id": "n0", "var_path": "v"}}}

        with patch.object(svc.crud, "get_dataset", return_value=ds):
            svc.save_node_config(db, 1, "n1", params, user_id=2)

        assert old_row.data["nodes"]["n1"] == {"params": params}
        assert "n2" in old_row.data["nodes"]  # 其他节点不受影响

    def test_empty_node_id_rejected(self):
        """node_id 为空 → 拒绝"""
        with pytest.raises(ValueError, match="node_id"):
            svc.save_node_config(_fake_db(), 1, "", {"body": {}})

    def test_spec_params_stored_verbatim(self):
        """四来源 spec（含点路径参数键 / 引用 / SQL 占位）按原样 JSON 落行，服务层不做值解析"""
        ds = SimpleNamespace(id=1, rows=[], updated_by=None)
        db, state = self._fake_db([])
        params = {"body": {
            "to_customer.put_amount": {"source": "constant", "value": 100},
            "oid": {"source": "ref", "node_id": "n_up", "var_path": "order_id"},
            "fee": {"source": "sql", "sql": "SELECT fee FROM t WHERE id={{n_up.oid}}"},
        }}

        with patch.object(svc.crud, "get_dataset", return_value=ds):
            svc.save_node_config(db, 1, "n1", params)

        assert state["added"][0].data["nodes"]["n1"]["params"] == params


# ============ 行整体替换 / 多行保留（2026-10-23 多套数据维护） ============

class TestReplaceRows:
    def _db(self, state):
        class _RowQ:
            def filter(self, *a, **k):
                return self

            def delete(self, synchronize_session=False):
                state["cleared"] = True

        return SimpleNamespace(
            query=lambda *a, **k: _RowQ(),
            add=state["added"].append, commit=lambda: None, refresh=lambda o: None)

    def test_replace_renumbers_rows(self):
        """整体替换：清旧行后按序重编 row_index 1..n，行数据深拷贝落库"""
        state = {"added": [], "cleared": False}
        ds = SimpleNamespace(id=1, updated_by=None)
        with patch.object(svc.crud, "get_dataset", return_value=ds):
            out = svc.replace_rows(self._db(state), 1, [{"a": 1}, {"a": 2}], user_id=5)
        assert state["cleared"] is True and out is ds
        assert [(r.row_index, r.data) for r in state["added"]] == [(1, {"a": 1}), (2, {"a": 2})]
        assert ds.updated_by == 5

    def test_replace_rejects_empty(self):
        """清空所有行 → 拒（空数据集无法执行）"""
        with patch.object(svc.crud, "get_dataset", return_value=SimpleNamespace(id=1)):
            with pytest.raises(ValueError, match="至少保留一个 sheet"):
                svc.replace_rows(self._db({"added": []}), 1, [])

    def test_replace_rejects_non_dict_row(self):
        """行数据必须是对象"""
        with patch.object(svc.crud, "get_dataset", return_value=SimpleNamespace(id=1)):
            with pytest.raises(ValueError, match="第 2 个 sheet 的数据必须是对象"):
                svc.replace_rows(self._db({"added": []}), 1, [{"a": 1}, "x"])

    def test_ensure_row_keeps_multiple_rows(self):
        """多行是合法数据（执行面板可选行）：_ensure_row 只取首行，不再收敛为一行"""
        r1 = SimpleNamespace(dataset_id=1, row_index=1, data={"nodes": {}})
        r2 = SimpleNamespace(dataset_id=1, row_index=2, data={"bl_no": "B2"})

        class _RowQ:
            def filter(self, *a, **k):
                return self

            def order_by(self, *a, **k):
                return self

            def all(self):
                return [r1, r2]  # 多行在场，_ensure_row 只取首行

            def first(self):
                return r1

        db = SimpleNamespace(query=lambda *a, **k: _RowQ(), add=lambda o: None, flush=lambda: None)
        assert svc._ensure_row(db, SimpleNamespace(id=1)) is r1  # 第二行保留在场


# ============ sheet 归一与校验（2026-10-27 sheet 化：label/field_desc/field_order） ============

class TestSheetLabels:
    """新形态 [{label, data, field_desc?, field_order?}] 持久化；旧形态 [dict]
    兼容（label 自动 Sheet{i}）；label 合法性/查重/上限。"""

    def _db(self, state):
        class _RowQ:
            def filter(self, *a, **k):
                return self

            def delete(self, synchronize_session=False):
                state["cleared"] = True

        return SimpleNamespace(
            query=lambda *a, **k: _RowQ(),
            add=state["added"].append, commit=lambda: None, refresh=lambda o: None)

    def test_new_shape_persisted_with_meta(self):
        """新形态：label/field_desc/field_order 随行落库，重编 1..n"""
        state = {"added": [], "cleared": False}
        with patch.object(svc.crud, "get_dataset", return_value=SimpleNamespace(id=1)):
            svc.replace_rows(self._db(state), 1, [
                {"label": " 正常单 ", "data": {"bl_no": "B1"},
                 "field_desc": {"bl_no": "运单号"}, "field_order": ["bl_no"]},
                {"label": "退款单", "data": {"refund_no": "R1"}},
            ])
        r1, r2 = state["added"]
        assert (r1.label, r1.data, r1.field_desc, r1.field_order) == (
            "正常单", {"bl_no": "B1"}, {"bl_no": "运单号"}, ["bl_no"])
        assert (r2.label, r2.data, r2.field_desc, r2.field_order) == (
            "退款单", {"refund_no": "R1"}, None, None)
        assert (r1.row_index, r2.row_index) == (1, 2)

    def test_legacy_shape_gets_default_labels(self):
        """旧形态 [dict]：label 自动 Sheet{i}（与迁移回填/运行时回退一致）"""
        state = {"added": [], "cleared": False}
        with patch.object(svc.crud, "get_dataset", return_value=SimpleNamespace(id=1)):
            svc.replace_rows(self._db(state), 1, [{"a": 1}, {"a": 2}])
        assert [r.label for r in state["added"]] == ["Sheet1", "Sheet2"]

    def test_new_shape_detection_edge(self):
        """新形态判定：dict 且含 label 且 data 是 dict——旧行数据恰好有 label 键
        但 data 非 dict 时仍按旧形态处理"""
        assert svc._normalize_rows_input([{"label": "x", "data": {"a": 1}}])[0]["label"] == "x"
        assert svc._normalize_rows_input([{"label": "旧数据的普通字段"}])[0]["label"] == "Sheet1"

    @pytest.mark.parametrize("rows,match", [
        ([{"label": "A", "data": {}}, {"label": "A", "data": {}}], "名称重复"),
        ([{"label": "x" * 101, "data": {}}], "100 字符"),
        ([{"label": "a.b", "data": {}}], "非法字符"),
        ([{"label": "${x}", "data": {}}], "非法字符"),
        ([{"label": "__dataset__", "data": {}}], "__ 前缀"),
        ([{"label": "context", "data": {}}], "保留字"),
        ([{"label": "db", "data": {}}], "保留字"),
        ([{"label": "nodes", "data": {}}], "保留字"),
    ])
    def test_invalid_labels_rejected(self, rows, match):
        with patch.object(svc.crud, "get_dataset", return_value=SimpleNamespace(id=1)):
            with pytest.raises(ValueError, match=match):
                svc.replace_rows(self._db({"added": []}), 1, rows)

    def test_blank_label_gets_default_name(self):
        """空/纯空格 label：先兜底 Sheet{i} 再校验（前端「未命名」保存不报错）"""
        state = {"added": [], "cleared": False}
        with patch.object(svc.crud, "get_dataset", return_value=SimpleNamespace(id=1)):
            svc.replace_rows(self._db(state), 1, [{"label": "  ", "data": {"x": 1}}])
        assert state["added"][0].label == "Sheet1"

    def test_cjk_label_accepted(self):
        """中文 sheet 名可作 ${中文.字段} 命名空间"""
        state = {"added": [], "cleared": False}
        with patch.object(svc.crud, "get_dataset", return_value=SimpleNamespace(id=1)):
            svc.replace_rows(self._db(state), 1, [{"label": "退款单", "data": {}}])
        assert state["added"][0].label == "退款单"

    def test_sheet_count_upper_bound(self):
        """>999 个 sheet → 拒"""
        with patch.object(svc.crud, "get_dataset", return_value=SimpleNamespace(id=1)):
            with pytest.raises(ValueError, match="上限 999"):
                svc.replace_rows(self._db({"added": []}), 1,
                                 [{"label": f"S{i}", "data": {}} for i in range(1000)])

    def test_create_dataset_normalizes_sheets(self):
        """create_dataset 走同一 normalizer：label/描述/顺序原子写入"""
        added = []
        db = SimpleNamespace(add=added.append, flush=lambda: None,
                             commit=lambda: None, refresh=lambda o: None)
        svc.create_dataset(db, project_id=1, case_id=9, name="多sheet", user_id=1, rows_data=[
            {"label": "A", "data": {"x": 1}, "field_desc": {"x": "注"}, "field_order": ["x"]},
            {"y": 2},  # 旧形态混排
        ])
        r1, r2 = added[1], added[2]
        assert (r1.label, r1.field_desc, r1.field_order) == ("A", {"x": "注"}, ["x"])
        assert (r2.label, r2.data) == ("Sheet2", {"y": 2})

    def test_sheet_payload_of_carries_meta(self):
        """sheet_payload_of：复制/克隆路径透传完整 sheet 形态"""
        row = SimpleNamespace(row_index=3, label="旧场景", data={"a": {"n": 1}},
                              field_desc={"a": "x"}, field_order=["a"])
        p = svc.sheet_payload_of(row)
        assert p == {"label": "旧场景", "data": {"a": {"n": 1}},
                     "field_desc": {"a": "x"}, "field_order": ["a"]}
        # data 深拷贝（改源不串改）；label NULL 回退 Sheet{n}
        p["data"]["a"]["n"] = 9
        assert row.data["a"]["n"] == 1
        assert svc.sheet_payload_of(
            SimpleNamespace(row_index=5, label=None, data={}, field_desc=None, field_order=None)
        )["label"] == "Sheet5"


# ============ 用例绑定校验（用例级隔离：只能绑自己名下的数据集） ============

class TestCaseBinding:
    def test_unbind_none_passes(self):
        """dataset_id=None（解绑/不绑）直接通过，不查库"""
        with patch.object(svc.crud, "get_dataset") as g:
            svc.validate_binding(_fake_db(), SimpleNamespace(id=1, project_id=1), None)
        g.assert_not_called()

    def test_bind_own_case_dataset_passes(self):
        """绑定本用例名下的数据集：通过"""
        case = SimpleNamespace(id=1, project_id=1)
        with patch.object(svc.crud, "get_dataset",
                          return_value=SimpleNamespace(id=7, project_id=1, case_id=1)):
            svc.validate_binding(_fake_db(), case, 7)  # 不抛即通过

    def test_bind_missing_dataset_rejected(self):
        """数据集不存在 → 拒"""
        with patch.object(svc.crud, "get_dataset", return_value=None):
            with pytest.raises(ValueError, match="数据集不存在"):
                svc.validate_binding(_fake_db(), SimpleNamespace(id=1, project_id=1), 99)

    def test_bind_other_case_dataset_rejected(self):
        """绑定别的用例的数据集 → 拒（用例间隔离，复用靠复制）"""
        case = SimpleNamespace(id=1, project_id=1)
        with patch.object(svc.crud, "get_dataset",
                          return_value=SimpleNamespace(id=7, project_id=1, case_id=2)):
            with pytest.raises(ValueError, match="其他用例|隔离"):
                svc.validate_binding(_fake_db(), case, 7)


# ============ 保存用例钩子：默认数据集初始化 + 节点增量（Q7，2026-10-10） ============

def _q(results):
    class _Q:
        def filter(self, *a, **k):
            return self

        def order_by(self, *a, **k):
            return self

        def all(self):
            return results

        def first(self):
            return results[0] if results else None
    return _Q()


def _hook_db(cfgs, apis, rows=None):
    def query(m):
        if m is models.CaseNodeConfig:
            return _q(cfgs)
        if m is models.ApiDefinition:
            return _q(apis)
        if m is models.DataSetRow:
            return _q(rows or [])
        return _q([])
    return SimpleNamespace(query=query, add=lambda o: None, flush=lambda: None,
                           commit=lambda: None, refresh=lambda o: None, rollback=lambda: None)


def _cfg(nid, api_id=10):
    return SimpleNamespace(node_id=nid, api_id=api_id)


def _api10():
    return SimpleNamespace(id=10, fields=[SimpleNamespace(
        key="bl_no", field_type="string", default_value="BL1")])


class TestEnsureCaseDataset:
    def test_unbound_creates_default_dataset_with_example_params(self):
        """无 bound 数据集：自动建「默认数据集」（示例值初始化节点参数）并置 bound"""
        case = SimpleNamespace(id=5, project_id=1, case_type="normal",
                               dag_config={"nodes": [{"id": "n1"}], "edges": []})
        created = {}
        created_obj = SimpleNamespace(id=77, bound=False)

        def fake_create(db, **kw):
            created.update(kw)
            return created_obj

        with patch.object(svc, "create_dataset", side_effect=fake_create), \
             patch.object(svc.crud, "list_bound_datasets", return_value=[]):
            svc.ensure_case_dataset(_hook_db([_cfg("n1")], [_api10()]), case, user_id=1)
        assert created_obj.bound is True  # 新建即置 bound（执行强绑定）
        assert created["name"] == "默认数据集" and created["case_id"] == 5
        assert created["rows_data"] == [{"nodes": {"n1": {"params": {
            "body": {"bl_no": {"source": "constant", "value": "BL1"}}}}}}]

    def test_unbound_api_node_not_initialized(self):
        """未绑定接口的画布节点不初始化（无字段契约，执行时也无请求）"""
        case = SimpleNamespace(id=5, project_id=1, case_type="normal",
                               dag_config={"nodes": [{"id": "n1"}, {"id": "n2"}], "edges": []})
        created = {}

        def fake_create(db, **kw):
            created.update(kw)
            return SimpleNamespace(id=77, bound=False)

        with patch.object(svc, "create_dataset", side_effect=fake_create), \
             patch.object(svc.crud, "list_bound_datasets", return_value=[]):
            svc.ensure_case_dataset(_hook_db([_cfg("n1", api_id=None), _cfg("n2")], [_api10()]), case)
        assert created["rows_data"] == [{"nodes": {"n2": {"params": {
            "body": {"bl_no": {"source": "constant", "value": "BL1"}}}}}}]

    def test_pure_ui_case_still_gets_first_row(self):
        """纯 UI 用例（无 API 绑定节点）建库仍带首行（2026-11-05 恒一行不变量：
        零行数据集既无法执行也无法在节点配置新增 ${sheet.字段}）"""
        case = SimpleNamespace(id=5, project_id=1, case_type="normal",
                               dag_config={"nodes": [{"id": "n1"}], "edges": []})
        created = {}
        created_obj = SimpleNamespace(id=77, bound=False)

        def fake_create(db, **kw):
            created.update(kw)
            return created_obj

        with patch.object(svc, "create_dataset", side_effect=fake_create), \
             patch.object(svc.crud, "list_bound_datasets", return_value=[]):
            svc.ensure_case_dataset(_hook_db([_cfg("n1", api_id=None)], []), case, user_id=1)
        assert created_obj.bound is True
        assert created["rows_data"] == [{"nodes": {}}]  # 空 nodes dict 也照建 Sheet1

    def test_bare_nodes_row_labeled_sheet1(self):
        """裸 nodes dict 形态经 _normalize_rows_input 落为 Sheet1（与更新分支 _ensure_row 同形）"""
        rows = svc._normalize_rows_input([{"nodes": {}}])
        assert rows[0]["label"] == "Sheet1"
        assert rows[0]["data"] == {"nodes": {}}

    def test_bound_appends_new_nodes_only(self):
        """已有 bound：仅补画布新增节点的初始参数（各 bound 数据集都补）；
        已有节点参数（含用户改的动态来源）原样不动"""
        old_params = {"params": {"body": {"bl_no": {
            "source": "ref", "node_id": "n0", "var_path": "bl"}}}}
        row = SimpleNamespace(row_index=1, data={"nodes": {"n1": old_params}})
        ds = SimpleNamespace(id=77, rows=[row])
        case = SimpleNamespace(id=5, project_id=1, case_type="normal",
                               dag_config={"nodes": [{"id": "n1"}, {"id": "n2"}], "edges": []})
        db = _hook_db([_cfg("n1"), _cfg("n2")], [_api10()], rows=[row])
        with patch.object(svc.crud, "list_bound_datasets", return_value=[ds]):
            svc.ensure_case_dataset(db, case, user_id=1)
        assert row.data["nodes"]["n1"] is old_params  # 原对象不动（增量红线）
        assert row.data["nodes"]["n2"] == {"params": {
            "body": {"bl_no": {"source": "constant", "value": "BL1"}}}}

    def test_explicit_unbind_does_not_recreate(self):
        """用户显式清空绑定保存（allow_create=False）：不重建绑定"""
        case = SimpleNamespace(id=5, project_id=1, case_type="normal",
                               dag_config={"nodes": [{"id": "n1"}], "edges": []})
        with patch.object(svc, "create_dataset") as mk, \
             patch.object(svc.crud, "list_bound_datasets", return_value=[]):
            svc.ensure_case_dataset(_hook_db([_cfg("n1")], [_api10()]), case,
                                    allow_create=False)
        mk.assert_not_called()

    def test_failure_does_not_raise(self):
        """初始化失败不阻断保存（吞异常回滚）"""
        case = SimpleNamespace(id=5, project_id=1, case_type="normal", dataset_id=None,
                               dag_config={"nodes": [{"id": "n1"}], "edges": []})
        with patch.object(svc, "create_dataset", side_effect=RuntimeError("db down")):
            svc.ensure_case_dataset(_hook_db([_cfg("n1")], [_api10()]), case)  # 不抛即通过
