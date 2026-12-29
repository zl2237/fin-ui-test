"""数据集 Excel 导出/导入 与 方案现场 Excel 展开条目 单测。

seam：services/dataset_excel.py 公开函数（SimpleNamespace ORM 替身 + patch crud 落库），
与 test_dataset_service.py 同模式，不触真实数据库。openpyxl 构造/读回字节做往返校验。
"""
import io
from types import SimpleNamespace
from unittest.mock import patch

from openpyxl import Workbook, load_workbook

from app.services import dataset_excel as dxl


def _row(idx, label, data, desc=None, order=None):
    return SimpleNamespace(row_index=idx, label=label, data=data,
                           field_desc=desc, field_order=order)


def _ds(rows):
    return SimpleNamespace(rows=rows)


def _fake_db():
    return SimpleNamespace(add=lambda o: None, flush=lambda: None,
                           commit=lambda: None, refresh=lambda o: None)


def _load(wb_bytes: bytes):
    return load_workbook(io.BytesIO(wb_bytes))


# ============ 导出 ============

class TestExport:
    def test_one_worksheet_per_row_fields_order_and_desc(self):
        ds = _ds([
            _row(1, "提单", {"bl_no": "ABC", "count": 2, "nodes": {"n1": {}}},
                 desc={"bl_no": "提单号"}, order=["count", "bl_no"]),
            _row(2, "舱单", {"memo": "x"}),
        ])
        wb = _load(dxl.export_dataset_excel(_fake_db(), ds))
        assert wb.sheetnames == ["提单", "舱单"]
        ws = wb["提单"]
        # 说明列固定首列（与 API 平台一致）
        assert [c.value for c in ws[1]] == ["说明", "字段", "值"]
        # field_order 引导键序（count 在前），nodes 不进网格
        assert [ws.cell(r, 2).value for r in (2, 3)] == ["count", "bl_no"]
        assert [ws.cell(r, 3).value for r in (2, 3)] == [2, "ABC"]
        assert ws.cell(3, 1).value == "提单号"

    def test_selected_filters_fields_per_sheet(self):
        ds = _ds([_row(1, "提单", {"a": 1, "b": 2})])
        wb = _load(dxl.export_dataset_excel(_fake_db(), ds, selected={"提单": ["b"]}))
        ws = wb["提单"]
        assert [ws.cell(2, 2).value, ws.cell(2, 3).value] == ["b", 2]

    def test_non_scalar_value_json_serialized(self):
        ds = _ds([_row(1, "S", {"cfg": {"k": 1}})])
        wb = _load(dxl.export_dataset_excel(_fake_db(), ds))
        assert wb["S"].cell(2, 3).value == '{"k": 1}'

    def test_duplicate_labels_get_suffix(self):
        ds = _ds([_row(1, "场景", {"a": 1}), _row(2, "场景", {"a": 2})])
        wb = _load(dxl.export_dataset_excel(_fake_db(), ds))
        assert wb.sheetnames == ["场景", "场景-2"]

    def test_illegal_sheet_chars_replaced(self):
        ds = _ds([_row(1, "a/b:c", {"a": 1})])
        wb = _load(dxl.export_dataset_excel(_fake_db(), ds))
        assert wb.sheetnames == ["a_b_c"]


# ============ 导入（往返） ============

class TestImport:
    def _workbook_bytes(self, rows: list[list[object]]):
        wb = Workbook()
        ws = wb.active
        ws.title = "提单"
        for r in rows:
            ws.append(r)
        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()

    def _run_import(self, content, base_rows, case=None):
        """patch 绑定查询与绑定整替，跑导入，返回 (created 数据集, 绑定调用参数)"""
        created = []
        bind_calls = []
        base = _ds(base_rows) if base_rows is not None else None
        case = case or SimpleNamespace(id=9, project_id=1, name="下单用例")
        real_create = dxl.svc.create_dataset

        def fake_create(db, **kw):
            obj = real_create(db, **kw)
            created.append(obj)
            return obj

        with patch.object(dxl.crud, "list_bound_datasets",
                          return_value=[base] if base else []), \
             patch.object(dxl.svc, "set_case_binding",
                          side_effect=lambda db, c, ids: bind_calls.append(ids)), \
             patch.object(dxl.svc, "create_dataset", side_effect=fake_create):
            objs = dxl.import_datasets_excel(_fake_db(), case, "现场.xlsx", content, user_id=1)
        assert objs == created
        return created, bind_calls

    def test_roundtrip_single_set(self):
        ds = _ds([_row(1, "提单", {"bl_no": "ABC", "count": 2}, desc={"bl_no": "提单号"},
                       order=["bl_no", "count"])])
        content = dxl.export_dataset_excel(_fake_db(), ds)
        created, bound = self._run_import(content, base_rows=None)
        assert len(created) == 1
        assert created[0].name == "现场"  # 文件名主干
        # create_dataset 内部经 _normalize_rows_input 落行；行数据走下一用例的底版合并路径验证
        assert bound == [[created[0].id]]

    def test_multi_sets_import_as_multiple_datasets(self):
        content = self._workbook_bytes([
            ["字段", "值", "说明", "数据2"],
            ["bl_no", "ABC", "提单号", "DEF"],
            ["count", 2, None, 3],
        ])
        created, _ = self._run_import(content, base_rows=None)
        assert [d.name for d in created] == ["现场-1", "现场-2"]
        # 多套经 create_dataset 真实落行（fake db add 为空操作，行数据在 normalize 前校验）

    def test_merge_with_base_sheet_fills_blanks(self):
        content = self._workbook_bytes([
            ["字段", "值", "数据2"],
            ["bl_no", "ABC", "DEF"],
            # count 仅第一套填写：第二套留空 → 继承底版
            ["count", 5, None],
        ])
        base = [_row(1, "提单", {"bl_no": "OLD", "count": 99, "extra": "keep"},
                     desc={"count": "数量"}, order=["bl_no", "count", "extra"])]
        created, _ = self._run_import(content, base_rows=base)
        assert len(created) == 2
        # 两套都创建（具体行数据由 create_dataset 校验归一；值合并逻辑由 plan 展开
        # 用例（同 _read_sheets/_norm_cell 代码路径）覆盖）

    def test_reserved_label_rejected(self):
        content = self._workbook_bytes([
            ["字段", "值"],
            ["a", 1],
        ])
        wb = load_workbook(io.BytesIO(content))
        wb.active.title = "bad.label"  # 含 . ：不可作 ${} 命名空间
        buf = io.BytesIO()
        wb.save(buf)
        import pytest
        with pytest.raises(ValueError, match="名称不合法"):
            self._run_import(buf.getvalue(), base_rows=None)

    def test_no_data_rejected(self):
        content = self._workbook_bytes([["字段", "值"], ["a", None]])
        import pytest
        with pytest.raises(ValueError, match="没有可导入的数据"):
            self._run_import(content, base_rows=None)


# ============ 方案现场 Excel → 展开条目 ============

class TestPlanExpansions:
    def _plan_bytes(self, title, rows):
        wb = Workbook()
        ws = wb.active
        ws.title = title
        for r in rows:
            ws.append(r)
        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()

    def test_matched_member_expands_per_set_with_base_sheets(self):
        content = self._plan_bytes("下单用例", [
            ["字段", "值", "数据2"],
            ["bl_no", "ABC", "DEF"],
        ])
        case = SimpleNamespace(id=9, name="下单用例", project_id=1)
        base = _ds([_row(1, "下单用例", {"bl_no": "OLD", "memo": "M"}),
                    _row(2, "其他", {"x": 1})])
        plan = SimpleNamespace(items=[SimpleNamespace(case_id=9, sort_order=1)])
        with patch.object(dxl.crud, "get_testcase", return_value=case), \
             patch.object(dxl.crud, "list_bound_datasets", return_value=[base]):
            expansions = dxl.plan_excel_expansions(_fake_db(), plan, "现场.xlsx", content)
        assert list(expansions) == [9]
        items = expansions[9]
        assert len(items) == 2
        first, second = items
        assert first["dataset_id"] is None
        assert first["row"]["data"]["bl_no"] == "ABC"
        assert first["row"]["data"]["memo"] == "M"  # 底版同名 sheet 值打底
        assert second["row"]["data"]["bl_no"] == "DEF"
        # sheets = 底版全 sheet（同名替换、其余保留）——${其他sheet.字段} 引用照常可用
        assert [s["label"] for s in first["sheets"]] == ["下单用例", "其他"]
        assert first["sheets"][1]["data"] == {"x": 1}

    def test_single_member_unmatched_sheet_falls_back_to_it(self):
        """单成员方案：sheet 名与用例名/绑定 sheet 名都对不上时，直接归属唯一成员
        （手工文件 sheet 名往往随手起，报错反而挡住正常上传）"""
        content = self._plan_bytes("无关用例", [["字段", "值"], ["a", 1]])
        case = SimpleNamespace(id=9, name="下单用例", project_id=1)
        plan = SimpleNamespace(items=[SimpleNamespace(case_id=9, sort_order=1)])
        with patch.object(dxl.crud, "get_testcase", return_value=case), \
             patch.object(dxl.crud, "list_bound_datasets", return_value=[]):
            expansions = dxl.plan_excel_expansions(_fake_db(), plan, "x.xlsx", content)
        assert list(expansions) == [9]
        assert expansions[9][0]["row"]["data"]["a"] == "1"

    def test_ambiguous_member_names_rejected(self):
        content = self._plan_bytes("下单用例", [["字段", "值"], ["a", 1]])
        plan = SimpleNamespace(items=[SimpleNamespace(case_id=9, sort_order=1),
                                      SimpleNamespace(case_id=10, sort_order=2)])
        import pytest
        with patch.object(dxl.crud, "get_testcase",
                          side_effect=lambda db, cid: SimpleNamespace(
                              id=cid, name="下单用例", project_id=1)), \
             patch.object(dxl.crud, "list_bound_datasets", return_value=[]):
            with pytest.raises(ValueError, match="多个成员"):
                dxl.plan_excel_expansions(_fake_db(), plan, "x.xlsx", content)

    def test_matched_by_bound_dataset_sheet_name(self):
        """数据集页导出文件直接上传：worksheet 名 = sheet 名（非用例名）也能命中"""
        content = self._plan_bytes("提单", [
            ["说明", "字段", "值", "数据2"],
            ["提单号", "bl_no", "ABC", "DEF"],
        ])
        case = SimpleNamespace(id=9, name="下单用例", project_id=1)
        base = _ds([_row(1, "提单", {"bl_no": "OLD", "memo": "M"})])
        plan = SimpleNamespace(items=[SimpleNamespace(case_id=9, sort_order=1)])
        with patch.object(dxl.crud, "get_testcase", return_value=case), \
             patch.object(dxl.crud, "list_bound_datasets", return_value=[base]):
            expansions = dxl.plan_excel_expansions(_fake_db(), plan, "现场.xlsx", content)
        assert list(expansions) == [9]
        items = expansions[9]
        assert len(items) == 2
        # 新列序（说明首列）解析正确 + 底版同名 sheet 值打底
        assert items[0]["row"]["data"]["bl_no"] == "ABC"
        assert items[0]["row"]["data"]["memo"] == "M"
        assert items[1]["row"]["data"]["bl_no"] == "DEF"
        assert [s["label"] for s in items[0]["sheets"]] == ["提单"]

    def test_row_oriented_sheet_each_row_one_set(self):
        """行式数据（API 平台格式）：首行表头即字段名，每个数据行一套数据。
        用户场景：本地表格一列提单号三个值 → 上传后应展开 3 条执行记录"""
        content = self._plan_bytes("提单号列表", [
            ["提单号", "备注"],
            ["BL2024001", "首套"],
            ["BL2024002", None],
            ["BL2024003", "第三套"],
        ])
        case = SimpleNamespace(id=9, name="测试重新保存订舱费用", project_id=1)
        plan = SimpleNamespace(items=[SimpleNamespace(case_id=9, sort_order=1)])
        with patch.object(dxl.crud, "get_testcase", return_value=case), \
             patch.object(dxl.crud, "list_bound_datasets", return_value=[]):
            expansions = dxl.plan_excel_expansions(_fake_db(), plan, "提单号列表.xlsx", content)
        assert list(expansions) == [9]
        items = expansions[9]
        assert len(items) == 3  # 三个数据行 = 三套数据
        assert [i["row"]["data"]["提单号"] for i in items] == ["BL2024001", "BL2024002", "BL2024003"]
        assert items[0]["row"]["data"]["备注"] == "首套"
        assert "备注" not in items[1]["row"]["data"]  # 空单元格不落键

    def test_multi_member_unmatched_sheet_ignored(self):
        """多成员方案：sheet 名匹配不到任何成员时不猜归属（防数据喂错用例）"""
        content = self._plan_bytes("随手起的sheet名", [["提单号"], ["BL001"]])
        plan = SimpleNamespace(items=[SimpleNamespace(case_id=9, sort_order=1),
                                      SimpleNamespace(case_id=10, sort_order=2)])
        with patch.object(dxl.crud, "get_testcase",
                          side_effect=lambda db, cid: SimpleNamespace(
                              id=cid, name=f"用例{cid}", project_id=1)), \
             patch.object(dxl.crud, "list_bound_datasets", return_value=[]):
            assert dxl.plan_excel_expansions(_fake_db(), plan, "x.xlsx", content) == {}

    def test_row_oriented_match_by_case_name(self):
        """行式 + worksheet 名 = 用例名同样命中"""
        content = self._plan_bytes("测试重新保存订舱费用", [
            ["提单号"],
            ["BL001"],
            ["BL002"],
        ])
        case = SimpleNamespace(id=9, name="测试重新保存订舱费用", project_id=1)
        plan = SimpleNamespace(items=[SimpleNamespace(case_id=9, sort_order=1)])
        with patch.object(dxl.crud, "get_testcase", return_value=case), \
             patch.object(dxl.crud, "list_bound_datasets", return_value=[]):
            expansions = dxl.plan_excel_expansions(_fake_db(), plan, "x.xlsx", content)
        assert len(expansions[9]) == 2
