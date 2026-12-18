from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterable

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from modules.data_parser import (
    assess_date_model_quantity_fields,
    normalize_ocr_text,
)
from modules.price_match import normalize_shop


HEADERS = ["日期", "型号", "数量"]
INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
INVALID_SHEET_CHARS = re.compile(r"[\[\]:*?/\\]")


class ExportValidationError(ValueError):
    def __init__(self, issues: list[str]) -> None:
        self.issues = issues
        super().__init__("；".join(issues))


@dataclass
class ExportPreflight:
    shop: str | None
    exportable: list[dict[str, Any]] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)
    confirmed_count: int = 0
    unresolved_count: int = 0
    ignored_count: int = 0

    @property
    def ok(self) -> bool:
        return not self.issues and bool(self.exportable)


@dataclass
class ExportResult:
    path: Path
    filename: str
    record_count: int
    shop: str
    sheets: list[str]


def _is_deleted(record: dict[str, Any]) -> bool:
    value = record.get("is_deleted", 0)
    return bool(value) and str(value) not in {"0", "False", "false"}


def _parse_export_date(value: date | str | None) -> date:
    if value is None:
        return date.today()
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def preflight_export(
    records: Iterable[dict[str, Any]],
    shop: str | None = None,
) -> ExportPreflight:
    normalized_shop = normalize_shop(shop) if shop is not None else None
    scoped: list[dict[str, Any]] = []
    for record in records:
        record_shop = normalize_shop(record.get("shop"))
        if normalized_shop is not None and record_shop != normalized_shop:
            continue
        scoped.append(record)

    preflight = ExportPreflight(shop=normalized_shop)
    active: list[dict[str, Any]] = []
    for record in scoped:
        if _is_deleted(record):
            continue
        status = str(record.get("status") or "")
        if status == "ignored":
            preflight.ignored_count += 1
            continue
        active.append(record)

    confirmed: list[dict[str, Any]] = []
    unresolved: list[dict[str, Any]] = []
    for record in active:
        status = str(record.get("status") or "")
        field_issues = assess_date_model_quantity_fields(
            record.get("date"), record.get("model"), record.get("quantity")
        )
        confidence = float(record.get("confidence") or 0.0)
        if (
            status in {"confirmed", "pending"}
            or (status == "needs_review" and not field_issues and confidence >= 0.90)
        ):
            confirmed.append(record)
        else:
            unresolved.append(record)
    preflight.confirmed_count = len(confirmed)
    preflight.unresolved_count = len(unresolved)

    scope_label = f"店铺「{normalized_shop}」" if normalized_shop else "所选范围"
    valid_confirmed: list[dict[str, Any]] = []
    for record in confirmed:
        field_issues = assess_date_model_quantity_fields(
            record.get("date"), record.get("model"), record.get("quantity")
        )
        if field_issues:
            record_id = record.get("id", "?")
            model = record.get("model") or "无型号"
            preflight.issues.append(
                f"记录 #{record_id}（{model}）：{'、'.join(field_issues)}"
            )
        else:
            valid_confirmed.append(record)

    preflight.exportable = valid_confirmed
    if not active:
        preflight.issues.append(f"{scope_label}没有可导出的记录")
    elif not confirmed:
        preflight.issues.append(f"{scope_label}没有已确认的记录")

    duplicate_groups: dict[
        tuple[str, str, str, str, int], list[dict[str, Any]]
    ] = {}
    for record in valid_confirmed:
        key = (
            normalize_shop(record.get("shop")),
            str(record.get("image_id") or ""),
            str(record.get("date") or ""),
            normalize_ocr_text(record.get("model")),
            int(record.get("quantity")),
        )
        duplicate_groups.setdefault(key, []).append(record)
    for key, group in duplicate_groups.items():
        if len(group) <= 1:
            continue
        shop_name, image_key, date_value, model, quantity = key
        prefix = f"店铺「{shop_name or '未指定'}」" if normalized_shop is None else ""
        preflight.issues.append(
            f"{prefix}图片 {image_key or '未标记'} 内存在重复记录："
            f"日期 {date_value or '无'} / 型号 {model} / 数量 {quantity}（{len(group)} 条）"
        )

    return preflight


def _sanitize_filename_part(value: str) -> str:
    text = INVALID_FILENAME_CHARS.sub("_", str(value)).strip(" .")
    text = re.sub(r"\s+", "_", text)
    return (text or "未命名")[:60]


def _safe_sheet_title(title: str, existing: set[str]) -> str:
    cleaned = INVALID_SHEET_CHARS.sub("_", str(title)).strip("' ")
    cleaned = cleaned or "未命名店铺"
    cleaned = cleaned[:31]
    candidate = cleaned
    suffix = 2
    while candidate in existing or candidate.lower() == "history":
        suffix_text = f"_{suffix}"
        candidate = cleaned[: 31 - len(suffix_text)] + suffix_text
        suffix += 1
    existing.add(candidate)
    return candidate


def _unique_output_path(export_dir: Path, filename: str) -> Path:
    export_dir.mkdir(parents=True, exist_ok=True)
    candidate = export_dir / filename
    if not candidate.exists():
        return candidate
    stem = candidate.stem
    suffix = candidate.suffix
    index = 2
    while True:
        candidate = export_dir / f"{stem}_{index}{suffix}"
        if not candidate.exists():
            return candidate
        index += 1


def _write_sheet(sheet: Any, records: list[dict[str, Any]]) -> None:
    thin = Side(style="thin", color="B7C4D6")
    header_fill = PatternFill("solid", fgColor="305496")
    header_font = Font(bold=True, color="FFFFFF")
    header_alignment = Alignment(horizontal="center", vertical="center")

    sheet.append(HEADERS)
    sheet.row_dimensions[1].height = 24
    for column_index in range(1, len(HEADERS) + 1):
        cell = sheet.cell(row=1, column=column_index)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = header_alignment
        cell.border = Border(bottom=thin)

    ordered = sorted(
        records,
        key=lambda record: (
            str(record.get("date") or ""),
            str(record.get("model") or ""),
            int(record.get("quantity") or 0),
        ),
    )
    date_groups: list[tuple[int, int]] = []
    current_date = ""
    group_start = 0
    group_end = 0
    for record in ordered:
        raw_date = record.get("date")
        parsed_date: date | None = None
        try:
            parsed_date = date.fromisoformat(str(raw_date))
        except (TypeError, ValueError):
            parsed_date = None
        model = str(record["model"])
        quantity = int(record["quantity"])
        sheet.append(
            [
                parsed_date if parsed_date is not None else str(raw_date or ""),
                model,
                quantity,
            ]
        )
        row_index = sheet.max_row
        date_cell = sheet.cell(row=row_index, column=1)
        if parsed_date is not None:
            date_cell.number_format = 'm"月"d"日"'
        else:
            date_cell.number_format = "@"
        date_cell.alignment = Alignment(horizontal="center", vertical="center")
        model_cell = sheet.cell(row=row_index, column=2)
        model_cell.number_format = "@"
        model_cell.alignment = Alignment(horizontal="left", vertical="center")
        quantity_cell = sheet.cell(row=row_index, column=3)
        quantity_cell.number_format = "0"
        quantity_cell.alignment = Alignment(horizontal="right", vertical="center")
        for column_index in range(1, len(HEADERS) + 1):
            sheet.cell(row=row_index, column=column_index).border = Border(bottom=thin)

        date_key = (
            parsed_date.isoformat()
            if parsed_date is not None
            else str(raw_date or "").strip()
        )
        if date_key and date_key == current_date:
            group_end = row_index
        else:
            if current_date and group_end > group_start:
                date_groups.append((group_start, group_end))
            current_date = date_key
            group_start = row_index
            group_end = row_index

    if current_date and group_end > group_start:
        date_groups.append((group_start, group_end))
    for start_row, end_row in date_groups:
        sheet.merge_cells(
            start_row=start_row,
            start_column=1,
            end_row=end_row,
            end_column=1,
        )
        sheet.cell(row=start_row, column=1).alignment = Alignment(
            horizontal="center", vertical="center"
        )

    widths = {1: 14, 2: 24, 3: 10}
    for column_index, width in widths.items():
        sheet.column_dimensions[get_column_letter(column_index)].width = width
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = f"A1:C{sheet.max_row}"


def _build_workbook(
    sheets_data: list[tuple[str, list[dict[str, Any]]]],
    title: str,
) -> tuple[Workbook, list[str]]:
    workbook = Workbook()
    used_titles: set[str] = set()
    sheet_names: list[str] = []
    for index, (shop_name, rows) in enumerate(sheets_data):
        if index == 0:
            sheet = workbook.active
            sheet.title = _safe_sheet_title(shop_name, used_titles)
        else:
            sheet = workbook.create_sheet(_safe_sheet_title(shop_name, used_titles))
        sheet_names.append(sheet.title)
        _write_sheet(sheet, rows)
    workbook.properties.title = title
    workbook.properties.creator = "手写退货单识别系统"
    return workbook, sheet_names


def export_shop(
    records: Iterable[dict[str, Any]],
    export_dir: Path | str,
    shop: str,
    export_date: date | str | None = None,
) -> ExportResult:
    normalized_shop = normalize_shop(shop)
    if not normalized_shop:
        raise ValueError("导出店铺名称不能为空")
    preflight = preflight_export(records, normalized_shop)
    if preflight.issues:
        raise ExportValidationError(preflight.issues)
    stamp_date = _parse_export_date(export_date)
    filename = f"退货明细_{_sanitize_filename_part(normalized_shop)}_{stamp_date.strftime('%Y%m%d')}.xlsx"
    output_path = _unique_output_path(Path(export_dir), filename)
    workbook, sheet_names = _build_workbook(
        [(normalized_shop, preflight.exportable)],
        title=filename,
    )
    try:
        workbook.save(output_path)
    finally:
        workbook.close()
    return ExportResult(
        path=output_path,
        filename=output_path.name,
        record_count=len(preflight.exportable),
        shop=normalized_shop,
        sheets=sheet_names,
    )


def export_all_shops(
    records: Iterable[dict[str, Any]],
    export_dir: Path | str,
    export_date: date | str | None = None,
) -> ExportResult:
    record_list = list(records)
    preflight = preflight_export(record_list, None)
    if preflight.issues:
        raise ExportValidationError(preflight.issues)
    groups: dict[str, list[dict[str, Any]]] = {}
    for record in preflight.exportable:
        shop_name = normalize_shop(record.get("shop")) or "默认店铺"
        groups.setdefault(shop_name, []).append(record)
    if not groups:
        raise ExportValidationError(["没有可导出的已确认记录"])
    sheets_data = [(shop_name, groups[shop_name]) for shop_name in sorted(groups)]
    stamp_date = _parse_export_date(export_date)
    filename = f"退货明细_全部店铺_{stamp_date.strftime('%Y%m%d')}.xlsx"
    output_path = _unique_output_path(Path(export_dir), filename)
    workbook, sheet_names = _build_workbook(sheets_data, title=filename)
    try:
        workbook.save(output_path)
    finally:
        workbook.close()
    return ExportResult(
        path=output_path,
        filename=output_path.name,
        record_count=len(preflight.exportable),
        shop="全部店铺",
        sheets=sheet_names,
    )
