"""数据集 Excel 导出 / 导入 / 执行方案现场 Excel 解析（UI 平铺字段版）。

UI 数据集与 API 平台结构不同：DataSet 1:N DataSetRow，行 = {label（sheet 名 /
${} 命名空间）, data 平铺字段→值, field_desc, field_order}，无节点 params 结构——
Excel 格式相应重设计（与 API 平台「每节点一 sheet」同构为「每 sheet 行一 worksheet」）：

文件格式（每个 DataSetRow 一个 worksheet，sheet 名 = row.label，同名加 -2/-3 后缀）：
- 表头行：说明 | 字段 | 值（说明列固定首列，与 API 平台一致；列按表头名定位，兼容旧版
  字段|值|说明 导出的文件）
- 「值」列 = 第一套数据（数据集现值），往右每列再加一套（每列一笔导入）
- "nodes" 键为 API 节点入参配置源（UI 用例不可引用），不进 Excel
- 非标量值导出为 JSON 字符串；导入单元格值统一转文本（UI 步骤 ${} 引用一律拼串，
  float 整数去 .0 形态）

导入：每个数据列生成一个数据集（文件名-1/2/…），以第一个绑定数据集为底版——
同名 sheet 的 data 用「底版值 + Excel 覆盖」合并、field_desc 继承；底版有而文件里
没有的 sheet 原样保留。创建后自动绑定为用例执行集（整组替换）。

方案现场执行：worksheet 名按成员绑定数据集的 sheet 名匹配（数据集页导出文件直接
上传即命中），fallback 按成员用例名匹配（同名成员歧义报错，未匹配的 worksheet
忽略），匹配到的成员每套数据（每个数据列）展开一条记录（run_count 不叠加），
sheets = 底版全 sheet（同名 sheet 的 data 换成本套合并值）——${其他sheet.字段} 引用
照常可用。
"""
import io
import json
import re
from typing import Any

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from sqlalchemy.orm import Session

from .. import crud, models
from . import dataset_service as svc

# 导入上限：文件 10MB、数据列 200 套（防误传大文件拖垮解析/建批）
MAX_IMPORT_BYTES = 10 * 1024 * 1024
MAX_IMPORT_SETS = 200

_HEADER_FIELD = "字段"
_HEADER_DESC = "说明"
_ILLEGAL_SHEET_CHARS = re.compile(r"[\\/*?:\[\]]")
_SHEET_SUFFIX_RE = re.compile(r"(.+)-(\d+)")
# "nodes" 为 API 节点入参配置源（UI 步骤不可引用），不进 Excel
_NODES_KEY = "nodes"


def check_import_size(content: bytes) -> None:
    if len(content) > MAX_IMPORT_BYTES:
        raise ValueError("Excel 文件超过 10MB 上限，请拆分后分批导入")


# ============ worksheet 名 ↔ sheet label 映射 ============

def _sheet_safe(name: str) -> str:
    """worksheet 名受 Excel 限制：不含 \\ / * ? : [ ]，≤31 字符。"""
    return _ILLEGAL_SHEET_CHARS.sub("_", str(name)).strip()[:31] or "Sheet"


def _sheet_names(rows: list[models.DataSetRow]) -> dict[int, str]:
    """DataSetRow.row_index → worksheet 名：同名行按序加 -2/-3 后缀（导入按同规则还原）。"""
    counts: dict[str, int] = {}
    used: set[str] = set()
    out: dict[int, str] = {}
    for r in rows:
        label = r.label or f"Sheet{r.row_index}"
        k = counts.get(label, 0) + 1
        counts[label] = k
        base = _sheet_safe(label)
        name = base if k == 1 else f"{base[:28]}-{k}"
        while name in used:  # 截断撞名的极端兜底：继续加序号直到不重名
            name = f"{base[:26]}-{len(used) + 1}"
        used.add(name)
        out[r.row_index] = name
    return out


def _restore_label(ws_name: str, known_labels: list[str]) -> str:
    """worksheet 名 → sheet label：「名字-k」还原为同名 sheet 第 k 个（与导出对称）。"""
    hits = [lb for lb in known_labels if _sheet_safe(lb) == ws_name]
    if len(hits) == 1:
        return hits[0]
    m = _SHEET_SUFFIX_RE.fullmatch(ws_name)
    if m:
        cands = [lb for lb in known_labels if _sheet_safe(lb) == m.group(1)]
        k = int(m.group(2))
        if 1 <= k <= len(cands):
            return cands[k - 1]
    return ws_name  # 无已知 sheet（新 sheet）：worksheet 名即 label


# ============ 导出 ============

def _row_fields(row: models.DataSetRow) -> list[str]:
    """sheet 行的平铺字段序：field_order 引导（悬空键滤掉），余键按 data 序续尾。"""
    data = row.data or {}
    order = [k for k in (row.field_order or []) if k in data and k != _NODES_KEY]
    rest = [k for k in data if k != _NODES_KEY and k not in order]
    return order + rest


def _cell_text(v: Any) -> Any:
    """单元格值：None → 空；非标量 JSON 字符串化；标量原样。"""
    if v is None:
        return None
    if isinstance(v, (dict, list)):
        return json.dumps(v, ensure_ascii=False)
    return v


def export_dataset_excel(db: Session, ds: models.DataSet,
                         selected: dict[str, list[str]] | None = None) -> bytes:
    """数据集 → Excel（每个 sheet 行一个 worksheet：说明 | 字段 | 值，可自选导出字段）。

    列序与 API 平台一致：说明固定首列（解析按表头名定位列，新旧格式都兼容）。
    selected = {"sheet名": [字段, ...]}：提供时只导出勾选的字段（按 label 匹配行）；
    缺省 = 全部平铺字段。往右加「数据2」列即可多套录入（每列导入为一个新数据集）。"""
    rows = sorted(ds.rows or [], key=lambda r: r.row_index)
    names = _sheet_names(rows)
    wb = Workbook()
    wb.remove(wb.active)  # 默认空 sheet 全删，逐行建
    wrote_any = False
    for r in rows:
        name = names[r.row_index]
        wanted = set(selected.get(r.label or "", [])) if selected is not None else None
        fields = _row_fields(r)
        if wanted is not None:
            fields = [k for k in fields if k in wanted]
        if not fields and wanted is not None:
            continue  # 勾选清单里该 sheet 无一字段：不生成空 worksheet
        ws = wb.create_sheet(name)
        desc = r.field_desc or {}
        ws.append([_HEADER_DESC, _HEADER_FIELD, "值"])
        head_font, fill = Font(bold=True), PatternFill("solid", fgColor="F2F3F5")
        for col in range(1, 4):
            c = ws.cell(row=1, column=col)
            c.font, c.fill = head_font, fill
        ws.column_dimensions["A"].width = 30
        ws.column_dimensions["B"].width = 28
        ws.column_dimensions["C"].width = 34
        for f in fields:
            ws.append([desc.get(f) or None, f, _cell_text((r.data or {}).get(f))])
        wrote_any = True
    if not wrote_any:
        ws = wb.create_sheet("数据集")
        ws.append([_HEADER_DESC, _HEADER_FIELD, "值"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ============ 解析 ============

def _read_sheets(content: bytes) -> dict[str, dict]:
    """解析工作簿：worksheet 名 → {"fields": [(字段, 说明)], "sets": [ {字段: 值} 按列 ]}。

    「字段」列按表头名定位。数据形态自动识别（两种都支持）：
    - 列式（数据集页导出格式）：字段列右侧除「说明」外的列都是数据列（首列=值，即第一套）
    - 行式（API 平台格式 / 手工表格）：首行就是数据行，每行一套数据
    解析失败（损坏文件、缺表头）一律转 ValueError → 路由层 400。"""
    try:
        wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception as e:
        raise ValueError("Excel 文件无法解析，请上传平台导出的 .xlsx 文件填写后再导入") from e
    try:
        out: dict[str, dict] = {}
        for ws in wb.worksheets:
            rows = list(ws.iter_rows(values_only=True))
            if not rows or all(c is None for c in rows[0]):
                continue
            header = [str(h or "").strip() for h in rows[0]]
            field_col = next((c for c, h in enumerate(header) if h == _HEADER_FIELD), None)
            if field_col is None:
                # 行式数据（API 平台格式）：首行无「字段」表头 → 首行即数据，
                # 表头行当字段名，每个数据行一套数据
                out[ws.title] = _read_row_oriented(ws.title, header, rows[1:])
                continue
            desc_col = next((c for c, h in enumerate(header) if h == _HEADER_DESC), None)
            # 数据列 = 字段列右侧、说明列之外的连续列（首列 = 值）
            data_cols = [c for c in range(field_col + 1, len(header))
                         if c != desc_col and header[c] not in ("", _HEADER_DESC)]
            if not data_cols:
                data_cols = [field_col + 1]
            fields: list[str] = []
            descs: dict[str, str] = {}
            sets: list[dict[str, Any]] = []
            for r in rows[1:]:
                fname = "" if field_col >= len(r) or r[field_col] is None else str(r[field_col]).strip()
                if not fname:
                    continue  # 空行 / 分隔行
                if fname in fields:
                    raise ValueError(f"sheet「{ws.title}」字段「{fname}」重复出现")
                fields.append(fname)
                if desc_col is not None and desc_col < len(r) and r[desc_col] is not None:
                    s = str(r[desc_col]).strip()
                    if s:
                        descs[fname] = s
                for ci, col in enumerate(data_cols):
                    v = r[col] if col < len(r) else None
                    if v is None or (isinstance(v, str) and not v.strip()):
                        continue
                    while len(sets) <= ci:
                        sets.append({})
                    sets[ci][fname] = v
            if fields:
                out[ws.title] = {"fields": fields, "descs": descs, "sets": sets}
        return out
    except ValueError:
        raise
    except Exception as e:
        raise ValueError("Excel 文件无法解析，请上传平台导出的 .xlsx 文件填写后再导入") from e
    finally:
        wb.close()


def _norm_cell(v: Any) -> str:
    """单元格值 → 平铺字段文本：float 整数去 .0 形态，其余 str()（bool → true/false）。"""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def _read_row_oriented(title: str, header: list[str], data_rows: list) -> dict:
    """行式 sheet 解析（API 平台格式 / 手工表格）：首行表头即字段名，
    每个数据行一套数据。全空行跳过；无任何数据行 → ValueError。"""
    fields = [h for h in header if h]
    if not fields:
        raise ValueError(f"sheet「{title}」首行为空，无法识别字段名")
    # 表头重复的字段取首个出现的列（与列式解析「字段重复报错」不同：行式表格
    # 常见两列同名多值场景，报错反而挡住正常文件）
    col_of: dict[str, int] = {}
    for c, h in enumerate(header):
        if h and h not in col_of:
            col_of[h] = c
    sets: list[dict[str, Any]] = []
    for r in data_rows:
        vals = {f: r[col_of[f]] for f in fields if col_of[f] < len(r) and r[col_of[f]] is not None}
        clean: dict[str, Any] = {}
        for f, v in vals.items():
            if isinstance(v, str) and not v.strip():
                continue
            clean[f] = v
        if clean:
            sets.append(clean)
    if not sets:
        raise ValueError(f"sheet「{title}」没有数据行")
    return {"fields": fields, "descs": {}, "sets": sets}


def _import_stem(filename: str | None, n_sets: int) -> str:
    """导入生成的数据集名主干：文件名去扩展名，多套时预留 -N 后缀宽度。"""
    stem = (filename or "导入数据集").rsplit(".", 1)[0].strip() or "导入数据集"
    stem = re.sub(r"[\r\n\t]", " ", stem)
    budget = 100 if n_sets <= 1 else 100 - (len(str(n_sets)) + 1)
    return stem[:budget]


# ============ 数据集导入（每套数据一个数据集，自动绑定） ============

def import_datasets_excel(db: Session, case, filename: str | None,
                          content: bytes, user_id: int | None) -> list[models.DataSet]:
    """Excel → 多个数据集（每个数据列一套）：先全量解析+校验（零记录失败），
    再逐个创建并自动绑定为用例执行集（整组替换原绑定）。

    以第一个绑定数据集为底版：同名 sheet 的 data = 底版值 + Excel 覆盖（合并期
    field_desc 继承），底版有而文件里没有的 sheet 原样保留（跨数据集复制场景）。"""
    sheets = _read_sheets(content)
    if not sheets:
        raise ValueError("Excel 中没有可识别的数据 sheet")
    n_sets = max((len(s["sets"]) for s in sheets.values()), default=0)
    if n_sets == 0:
        raise ValueError("Excel 中没有可导入的数据（在「值」或「数据2」列填写内容）")
    if n_sets > MAX_IMPORT_SETS:
        raise ValueError(f"数据套数超过 {MAX_IMPORT_SETS} 上限，请拆分后分批导入")

    # label 校验（与数据集保存同口径）：worksheet 名还原后须可作 ${label.字段} 命名空间。
    # 还原以底版 sheet 名为参照（导出时超 31 字符的 label 被截断成 worksheet 名）
    bounds = crud.list_bound_datasets(db, case.id)
    base_ds = bounds[0] if bounds else None
    base_rows: dict[str, models.DataSetRow] = {}
    if base_ds:
        for r in sorted(base_ds.rows or [], key=lambda x: x.row_index):
            base_rows.setdefault(r.label or f"Sheet{r.row_index}", r)
    known = list(base_rows)
    labels: dict[str, str] = {}
    for ws_name in sheets:
        label = _restore_label(ws_name, known)
        try:
            svc._validate_sheet_label(len(labels) + 1, label)
        except ValueError as e:
            raise ValueError(f"sheet「{ws_name}」名称不合法：{e}") from e
        labels[ws_name] = label

    stem = _import_stem(filename, n_sets)
    created = []
    for k in range(n_sets):
        rows_data: list[dict] = []
        for ws_name, sheet in sheets.items():
            label = labels[ws_name]
            excel_set = sheet["sets"][k] if k < len(sheet["sets"]) else {}
            excel_data = {f: _norm_cell(v) for f, v in excel_set.items()}
            base = base_rows.get(label)
            if base is not None:
                # 同名 sheet：底版值打底、Excel 覆盖；desc 底版优先（Excel 说明列仅补缺）
                data = {**{kk: vv for kk, vv in (base.data or {}).items() if kk != _NODES_KEY},
                        **excel_data}
                if _NODES_KEY in (base.data or {}):
                    data[_NODES_KEY] = base.data[_NODES_KEY]  # API 节点配置原样随迁
                field_desc = {**(base.field_desc or {}), **sheet["descs"]}
                base_fields = [kk for kk in (base.data or {}) if kk != _NODES_KEY]
                field_order = sheet["fields"] + [kk for kk in base_fields
                                                 if kk not in sheet["fields"]]
            else:
                data = dict(excel_data)
                field_desc = dict(sheet["descs"])
                field_order = list(sheet["fields"])
            if not excel_data and base is None and not data:
                continue  # 该列此 sheet 无内容且无底版：跳过空 sheet
            rows_data.append({"label": label, "data": data,
                              "field_desc": field_desc or None, "field_order": field_order or None})
        # 底版有而文件里没有的 sheet：原样保留（跨数据集复用场景）
        covered = set(labels.values())
        for label, base in base_rows.items():
            if label not in covered:
                rows_data.append(svc.sheet_payload_of(base))
        if not rows_data:
            raise ValueError(f"第 {k + 1} 套数据为空（所有 sheet 都没有填「值」列内容）")
        name = stem if n_sets == 1 else f"{stem}-{k + 1}"
        obj = svc.create_dataset(db, project_id=case.project_id, name=name, user_id=user_id,
                                 case_id=case.id, rows_data=rows_data)
        created.append(obj)
    svc.set_case_binding(db, case, [o.id for o in created])
    return created


# ============ 执行方案现场 Excel：按用例名匹配成员，生成展开条目 ============

def plan_excel_expansions(db: Session, plan, filename: str | None,
                          content: bytes) -> dict[int, list[dict]]:
    """现场 Excel → {case_id: [展开条目]}，条目形状与 plan_case_expansion 一致
    （dataset_id=None 溯源、row.data = 底版+Excel 覆盖、label 标明第几套、
    sheets = 底版全 sheet 同名替换——${其他sheet.字段} 引用照常可用）。

    worksheet 名匹配成员：优先按成员绑定数据集的 sheet 名（数据集页导出的文件
    直接上传即命中）；无 sheet 命中时按成员用例名匹配（手工按用例命名的文件）。
    同名 worksheet 命中多个成员 → ValueError（歧义，请重命名用例区分）；
    未匹配的 worksheet 忽略，无任何匹配由 run_plan 报错。
    """
    sheets = _read_sheets(content)
    if not sheets:
        raise ValueError("Excel 中没有可识别的数据 sheet")
    stem = _import_stem(filename, 99)[:40]
    # 成员索引：sheet 名 → 成员用例（经各自绑定数据集）；用例名 → 成员用例
    by_sheet: dict[str, list] = {}
    by_case_name: dict[str, list] = {}
    for item in sorted(plan.items, key=lambda x: x.sort_order):
        case = crud.get_testcase(db, item.case_id)
        if case is None:
            continue
        by_case_name.setdefault(case.name, []).append(case)
        for b in crud.list_bound_datasets(db, case.id):
            for r in sorted(b.rows or [], key=lambda x: x.row_index):
                label = r.label or f"Sheet{r.row_index}"
                by_sheet.setdefault(label, []).append(case)
    expansions: dict[int, list[dict]] = {}
    for ws_name, sheet in sheets.items():
        # 优先 sheet 名匹配（导出文件直接上传）；fallback 用例名匹配（手工命名文件）
        hits = by_sheet.get(ws_name) or by_case_name.get(ws_name) or []
        if not hits and len(plan.items) == 1:
            # 单成员方案：手工文件 sheet 名往往随手起，直接归属唯一成员
            hits = [crud.get_testcase(db, plan.items[0].case_id)]
        if not hits:
            continue
        uniq = {c.id: c for c in hits}
        if len(uniq) > 1:
            raise ValueError(f"sheet「{ws_name}」同时匹配到方案里的多个成员"
                             f"（{ '、'.join(sorted({c.name for c in hits})) }），"
                             "无法判定归属，请重命名用例或数据集 sheet 后重试")
        case = next(iter(uniq.values()))
        bounds = crud.list_bound_datasets(db, case.id)
        base_ds = bounds[0] if bounds else None
        base_sheets: list[dict] = ([{"label": r.label or f"Sheet{r.row_index}", "data": dict(r.data or {})}
                        for r in sorted(base_ds.rows or [], key=lambda x: x.row_index)]
                       if base_ds else [])
        # worksheet 名还原回底版 sheet label（导出时超长/非法字符名被截断，-k 后缀同名第 k 个）
        sheet_label = _restore_label(ws_name, [s["label"] for s in base_sheets]) if base_sheets else ws_name
        items: list[dict] = []
        for k in range(len(sheet["sets"])):
            excel_data = {f: _norm_cell(v) for f, v in sheet["sets"][k].items()}
            merged = dict(excel_data)
            if base_ds is not None:
                base_same = next((s for s in base_sheets if s["label"] == sheet_label), None)
                if base_same is not None:
                    merged = {**{kk: vv for kk, vv in base_same["data"].items() if kk != _NODES_KEY},
                              **excel_data}
            sheets_payload = [dict(s) for s in base_sheets]
            hit = next((s for s in sheets_payload if s["label"] == sheet_label), None)
            if hit is not None:
                hit["data"] = merged
            else:
                sheets_payload.append({"label": sheet_label, "data": dict(merged)})
            items.append({"dataset_id": None,
                          "row": {"row_index": 1, "data": dict(merged),
                                  "label": f"{stem}-第{k + 1}套"},
                          "sheets": sheets_payload})
        if items:
            expansions[case.id] = items
    return expansions
