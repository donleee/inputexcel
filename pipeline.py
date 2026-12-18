from __future__ import annotations

import json
import math
import uuid
from datetime import date
from pathlib import Path
from typing import Any

import cv2

from config import Settings
from modules.data_parser import (
    assess_date_model_quantity_fields,
    assess_record_fields,
    is_valid_iso_date,
    is_valid_model,
    normalize_model,
    normalize_ocr_text,
    normalize_quantity,
    parse_cell_text,
)
from modules.date_parser import (
    associate_dates,
    extract_inline_date,
    normalize_date_input,
    parse_date_cell,
)
from modules.excel_export import (
    ExportPreflight,
    ExportResult,
    export_all_shops,
    export_shop,
    preflight_export,
)
from modules.handwriting_ocr import (
    BaseOCRBackend,
    OcrResult,
    cell_has_ink,
    create_backend,
    recognize_cell,
)
from modules.image_process import (
    crop_box,
    preprocess_image,
    read_image,
    write_image,
)
from modules.inspection import (
    detection_metadata_path,
    write_detection_metadata,
)
from modules.price_match import PriceMatcher, load_price_entries, normalize_shop
from modules.table_detect import (
    DetectedCell,
    TableDetection,
    crop_cell_image,
    detect_table,
    save_cell_crops,
)
from storage import (
    add_export_log,
    add_manual_recognition,
    apply_recognition_change,
    count_products,
    get_image,
    get_recognition,
    init_db,
    list_products,
    list_recognitions,
    now_iso,
    replace_image_cells_and_recognitions,
    replace_products,
    update_image,
)


LOW_CONFIDENCE_ISSUE = "低置信度（<90%），需人工确认"
NO_GRID_ISSUE = "未检测到表格网格，请人工核对或补录"


def bootstrap_database(
    settings: Settings,
    *,
    reload_products: bool = False,
) -> dict[str, Any]:
    settings.ensure_directories()
    init_db(settings.db_path)
    result: dict[str, Any] = {
        "db_path": str(settings.db_path),
        "products_loaded": 0,
        "warning": None,
    }
    migrate_confirmation_flow(settings.db_path)
    return result


def reload_products(db_path: Path | str, products_file: Path | str) -> int:
    entries = load_price_entries(products_file)
    return replace_products(db_path, entries)


def get_price_matcher(db_path: Path | str) -> PriceMatcher:
    return PriceMatcher(list_products(db_path))


def _dedupe_issues(values: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        text = str(value).strip()
        if text and text not in seen:
            seen.add(text)
            result.append(text)
    return result


def assess_simple_issues(
    date_value: Any,
    model: Any,
    quantity: Any,
    confidence: float | None,
    *,
    medium_threshold: float = 0.90,
) -> list[str]:
    issues = _dedupe_issues(
        assess_date_model_quantity_fields(date_value, model, quantity)
    )
    if float(confidence or 0.0) < medium_threshold:
        issues.append(LOW_CONFIDENCE_ISSUE)
    return _dedupe_issues(issues)


def migrate_confirmation_flow(
    db_path: Path | str,
    *,
    medium_threshold: float = 0.90,
) -> int:
    changed = 0
    records = list_recognitions(
        db_path,
        include_deleted=False,
        include_ignored=False,
    )
    for record in records:
        if record.get("status") == "confirmed":
            continue
        issues = assess_simple_issues(
            record.get("date"),
            record.get("model"),
            record.get("quantity"),
            record.get("confidence"),
            medium_threshold=medium_threshold,
        )
        if issues:
            continue
        apply_recognition_change(
            db_path,
            int(record["id"]),
            {"status": "confirmed", "issues": []},
        )
        changed += 1
    return changed


def assess_auto_issues(
    date_value: Any,
    model: Any,
    quantity: Any,
    confidence: float | None,
    price: Any,
    *,
    price_issue: str | None = None,
    medium_threshold: float = 0.90,
) -> list[str]:
    field_issues = assess_record_fields(date_value, model, quantity, price)
    if price_issue:
        field_issues = [issue for issue in field_issues if issue != "未匹配单价"]
        field_issues.append(price_issue)
    issues = _dedupe_issues(field_issues)
    if float(confidence or 0.0) < medium_threshold:
        issues.append(LOW_CONFIDENCE_ISSUE)
    return _dedupe_issues(issues)


def _recognition_order(record: dict[str, Any]) -> tuple[Any, ...]:
    return (
        record.get("row_index") if record.get("row_index") is not None else 999999,
        record.get("col_index") if record.get("col_index") is not None else 999999,
        record.get("sub_index") or 0,
        record.get("id") or 0,
    )


def _header_band_cells(
    image: Any,
    detection: TableDetection,
    settings: Settings,
    backend: BaseOCRBackend,
    image_id: int,
    cell_dir: Path,
) -> list[dict[str, Any]]:
    if not detection.table_box or len(detection.x_lines) < 2:
        return []
    table_x1, table_y1, table_x2, table_y2 = detection.table_box
    if table_y1 < 12:
        return []
    heights = [
        detection.y_lines[index + 1] - detection.y_lines[index]
        for index in range(len(detection.y_lines) - 1)
        if detection.y_lines[index + 1] > detection.y_lines[index]
    ]
    row_height = int(round(sum(heights) / len(heights))) if heights else 80
    band_top = max(0, table_y1 - max(24, int(round(row_height * 0.95))))
    if table_y1 - band_top < 12:
        return []

    header_cells: list[dict[str, Any]] = []
    for index in range(len(detection.x_lines) - 1):
        x_left = max(table_x1, detection.x_lines[index])
        x_right = min(table_x2, detection.x_lines[index + 1])
        if x_right - x_left < 16:
            continue
        box = (
            max(0, x_left + 4),
            max(0, band_top),
            min(image.shape[1], x_right - 4),
            max(0, table_y1 - 3),
        )
        if box[2] - box[0] < 8 or box[3] - box[1] < 8:
            continue
        crop = crop_box(image, box)
        if not cell_has_ink(crop):
            continue
        ocr_result = recognize_cell(backend, crop, settings.medium_confidence)
        if ocr_result.is_empty:
            continue
        cell_id = f"header_{index:02d}"
        crop_path = cell_dir / f"image_{image_id}_{cell_id}.png"
        write_image(crop_path, cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY) if crop.ndim == 3 else crop)
        header_cells.append(
            {
                "cell_id": cell_id,
                "row": -1,
                "col": index,
                "row_span": 0,
                "col_span": 1,
                "text": ocr_result.text,
                "confidence": ocr_result.confidence,
                "coordinates": [int(value) for value in box],
                "cell_path": str(crop_path),
                "is_header_band": True,
                "ocr": ocr_result,
            }
        )
    return header_cells


def _recognize_detected_table(
    image: Any,
    detection: TableDetection,
    settings: Settings,
    backend: BaseOCRBackend,
    image_id: int,
    cell_paths: dict[str, Path],
    header_cells: list[dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    cell_entries: list[dict[str, Any]] = []
    for cell in detection.cells:
        crop = crop_cell_image(image, cell)
        cell_path = cell_paths.get(cell.cell_id)
        has_ink = cell_has_ink(crop)
        if has_ink:
            ocr_result = recognize_cell(backend, crop, settings.medium_confidence)
        else:
            ocr_result = OcrResult(backend=backend.name)
        raw_text = normalize_ocr_text(ocr_result.text)
        parsed = parse_cell_text(raw_text)
        date_result = parse_date_cell(raw_text, settings.default_year) if raw_text else None
        is_pure_date = bool(date_result and date_result.is_date_cell)
        is_data = (not is_pure_date) and parsed.kind in {"records", "unresolved"}

        cell_entries.append(
            {
                "cell": cell,
                "ocr": ocr_result,
                "raw_text": raw_text,
                "parsed": parsed,
                "is_pure_date": is_pure_date,
                "is_data": is_data,
                "has_ink": has_ink,
                "cell_path": str(cell_path) if cell_path else None,
            }
        )

    association_cells: list[dict[str, Any]] = []
    for entry in cell_entries:
        cell: DetectedCell = entry["cell"]
        association_cells.append(
            {
                "cell_id": cell.cell_id,
                "row": cell.row,
                "col": cell.col,
                "row_span": cell.row_span,
                "col_span": cell.col_span,
                "text": entry["raw_text"],
                "is_data": entry["is_data"],
                "is_header_band": False,
            }
        )
    for header_cell in header_cells or []:
        association_cells.append(
            {
                "cell_id": header_cell["cell_id"],
                "row": header_cell.get("row", -1),
                "col": header_cell.get("col", 0),
                "row_span": header_cell.get("row_span", 1),
                "col_span": header_cell.get("col_span", 1),
                "text": header_cell.get("text", ""),
                "is_data": False,
                "is_header_band": True,
            }
        )
    date_map = associate_dates(association_cells, settings.default_year)

    stored_cells: list[dict[str, Any]] = []
    recognitions: list[dict[str, Any]] = []
    for entry in cell_entries:
        cell: DetectedCell = entry["cell"]
        raw_text = entry["raw_text"]
        ocr_result: OcrResult = entry["ocr"]
        parsed = entry["parsed"]
        cell_date = date_map.get(cell.cell_id)
        inline_date = extract_inline_date(raw_text, settings.default_year)
        if inline_date:
            cell_date = inline_date
        stored_cells.append(
            {
                "cell_id": cell.cell_id,
                "date": cell_date,
                "row_index": cell.row,
                "col_index": cell.col,
                "row_span": cell.row_span,
                "col_span": cell.col_span,
                "coordinates": cell.coordinates,
                "cell_path": entry["cell_path"],
                "raw_text": raw_text,
                "confidence": ocr_result.confidence if raw_text else 0.0,
                "is_header": 0,
                "is_empty": 0 if entry["has_ink"] else 1,
            }
        )
        if entry["is_pure_date"] or parsed.kind in {"blank", "ignored"}:
            continue

        for parsed_record in parsed.records:
            if (
                parsed_record.model is None
                and parsed_record.quantity is None
                and parse_date_cell(
                    parsed_record.raw_text, settings.default_year
                ).is_date_cell
            ):
                continue
            model = parsed_record.model
            quantity = parsed_record.quantity
            confidence = float(ocr_result.confidence or 0.0)
            issues = list(parsed_record.issues)
            issues.extend(
                assess_simple_issues(
                    cell_date,
                    model,
                    quantity,
                    confidence,
                    medium_threshold=settings.medium_confidence,
                )
            )
            issues = _dedupe_issues(issues)
            status = "confirmed" if not issues else "needs_review"
            recognitions.append(
                {
                    "cell_id": cell.cell_id,
                    "date": cell_date,
                    "model": model,
                    "quantity": quantity,
                    "price": None,
                    "price_source": None,
                    "raw_text": raw_text,
                    "confidence": confidence,
                    "coordinates": cell.coordinates,
                    "cell_path": entry["cell_path"],
                    "row_index": cell.row,
                    "col_index": cell.col,
                    "sub_index": parsed_record.sub_index,
                    "status": status,
                    "issues": issues,
                    "is_deleted": 0,
                }
            )
    return stored_cells, recognitions


def recognize_image(
    image_id: int,
    settings: Settings,
    *,
    db_path: Path | str | None = None,
    backend: BaseOCRBackend | None = None,
) -> dict[str, Any]:
    database = Path(db_path) if db_path is not None else settings.db_path
    image_row = get_image(database, image_id)
    if image_row is None:
        raise KeyError(f"图片记录不存在：{image_id}")
    original = read_image(image_row["image_path"])
    pre_result = preprocess_image(original, settings, image_id)
    processed_image = pre_result.image
    quality = pre_result.quality
    warnings = []
    if quality:
        warnings.extend(quality.warnings)
    warnings.extend(pre_result.notes)

    if backend is None:
        backend = create_backend(settings.ocr_backend)

    try:
        detection = detect_table(processed_image)
        write_detection_metadata(
            detection_metadata_path(settings.processed_dir, image_id),
            detection,
            perspective_applied=pre_result.perspective_applied,
            skew_angle=pre_result.skew_angle,
        )
        overlay_path: Path | None = None
        if detection.overlay is not None:
            overlay_path = settings.processed_dir / f"image_{image_id}_grid.png"
            write_image(overlay_path, detection.overlay)

        image_fields = {
            "processed_path": str(pre_result.processed_path),
            "status": "processed",
            "width": int(processed_image.shape[1]),
            "height": int(processed_image.shape[0]),
            "blur_score": quality.blur_score if quality else None,
            "warnings": warnings,
            "error_message": None,
            "processed_time": now_iso(),
        }

        if not detection.success:
            height, width = processed_image.shape[:2]
            fallback_ocr = backend.recognize(processed_image)
            raw_text = normalize_ocr_text(fallback_ocr.text)
            cells = [
                {
                    "cell_id": "full_image",
                    "date": None,
                    "row_index": 0,
                    "col_index": 0,
                    "row_span": 1,
                    "col_span": 1,
                    "coordinates": [0, 0, width - 1, height - 1],
                    "cell_path": str(pre_result.processed_path),
                    "raw_text": raw_text,
                    "confidence": fallback_ocr.confidence,
                    "is_header": 0,
                    "is_empty": 0,
                }
            ]
            recognitions: list[dict[str, Any]] = []
            if raw_text:
                recognitions.append(
                    {
                        "cell_id": "full_image",
                        "date": None,
                        "model": None,
                        "quantity": None,
                        "price": None,
                        "price_source": None,
                        "raw_text": raw_text,
                        "confidence": float(fallback_ocr.confidence or 0.0),
                        "coordinates": [0, 0, width - 1, height - 1],
                        "cell_path": str(pre_result.processed_path),
                        "row_index": 0,
                        "col_index": 0,
                        "sub_index": 0,
                        "status": "needs_review",
                        "issues": [NO_GRID_ISSUE],
                        "is_deleted": 0,
                    }
                )
            image_fields["status"] = "failed"
            image_fields["error_message"] = detection.reason or NO_GRID_ISSUE
            replace_image_cells_and_recognitions(
                database, image_id, cells, recognitions, image_fields
            )
            return {
                "success": False,
                "image_id": image_id,
                "cells": len(cells),
                "records": len(recognitions),
                "pending": 0,
                "confirmed": 0,
                "needs_review": len(recognitions),
                "warnings": warnings + [detection.reason or NO_GRID_ISSUE],
                "processed_path": str(pre_result.processed_path),
                "overlay_path": None,
                "message": detection.reason or NO_GRID_ISSUE,
            }

        cell_paths = save_cell_crops(
            processed_image, detection, settings.processed_dir, image_id
        )
        header_cells = _header_band_cells(
            processed_image,
            detection,
            settings,
            backend,
            image_id,
            settings.processed_dir,
        )
        stored_cells, recognitions = _recognize_detected_table(
            processed_image,
            detection,
            settings,
            backend,
            image_id,
            cell_paths,
            header_cells=header_cells,
        )
        replace_image_cells_and_recognitions(
            database, image_id, stored_cells, recognitions, image_fields
        )
        pending = 0
        confirmed = sum(
            1 for record in recognitions if record["status"] == "confirmed"
        )
        needs_review = sum(
            1 for record in recognitions if record["status"] == "needs_review"
        )
        return {
            "success": True,
            "image_id": image_id,
            "cells": len(stored_cells),
            "records": len(recognitions),
            "pending": pending,
            "confirmed": confirmed,
            "needs_review": needs_review,
            "warnings": warnings,
            "processed_path": str(pre_result.processed_path),
            "overlay_path": str(overlay_path) if overlay_path else None,
            "message": "识别完成",
        }
    except Exception as exc:
        update_image(
            database,
            image_id,
            {
                "status": "failed",
                "error_message": str(exc)[:500],
                "processed_path": str(pre_result.processed_path),
                "processed_time": now_iso(),
                "warnings": warnings,
            },
        )
        raise


def rematch_prices(
    db_path: Path | str,
    *,
    matcher: PriceMatcher | None = None,
    image_id: int | None = None,
    medium_threshold: float = 0.90,
) -> dict[str, int]:
    matcher = matcher or get_price_matcher(db_path)
    records = list_recognitions(
        db_path,
        image_id=image_id,
        include_deleted=False,
        include_ignored=False,
    )
    updated = 0
    pending = 0
    needs_review = 0
    for record in records:
        if record.get("status") == "confirmed":
            continue
        date_value = record.get("date")
        model = record.get("model")
        quantity = record.get("quantity")
        confidence = float(record.get("confidence") or 0.0)
        manual_price = record.get("price_source") == "manual"
        price_issue: str | None = None

        if manual_price:
            new_price = record.get("price")
            new_source = "manual" if new_price is not None else None
        elif model and is_valid_iso_date(date_value):
            match = matcher.match(record.get("shop"), model, date_value)
            if match.status == "matched" and match.price is not None:
                new_price = match.price
                new_source = "auto"
            else:
                new_price = None
                new_source = None
                price_issue = match.reason or "未匹配单价"
        else:
            new_price = None
            new_source = None

        issues = assess_auto_issues(
            date_value,
            model,
            quantity,
            confidence,
            new_price,
            price_issue=price_issue,
            medium_threshold=medium_threshold,
        )
        new_status = (
            "pending"
            if not issues and confidence >= medium_threshold
            else "needs_review"
        )
        changes: dict[str, Any] = {}
        if _float_diff(new_price, record.get("price")):
            changes["price"] = new_price
        if new_source != record.get("price_source"):
            changes["price_source"] = new_source
        if issues != (record.get("issues") or []):
            changes["issues"] = issues
        if new_status != record.get("status"):
            changes["status"] = new_status
        if changes:
            apply_recognition_change(db_path, int(record["id"]), changes)
            updated += 1
        if new_status == "pending":
            pending += 1
        else:
            needs_review += 1
    return {
        "updated": updated,
        "pending": pending,
        "needs_review": needs_review,
        "scanned": len(records),
    }


def _float_diff(left: Any, right: Any, tolerance: float = 1e-9) -> bool:
    if left is None and right is None:
        return False
    if left is None or right is None:
        return True
    try:
        return abs(float(left) - float(right)) > tolerance
    except (TypeError, ValueError):
        return left != right


def batch_confirm(
    db_path: Path | str,
    *,
    image_id: int | None = None,
    medium_threshold: float = 0.90,
) -> dict[str, int]:
    records = list_recognitions(
        db_path,
        image_id=image_id,
        include_deleted=False,
        include_ignored=False,
    )
    confirmed_ids: list[int] = []
    skipped_low_confidence = 0
    for record in records:
        if record.get("status") == "confirmed":
            continue
        confidence = float(record.get("confidence") or 0.0)
        if confidence < medium_threshold:
            skipped_low_confidence += 1
            continue
        field_issues = assess_date_model_quantity_fields(
            record.get("date"),
            record.get("model"),
            record.get("quantity"),
        )
        if field_issues:
            continue
        apply_recognition_change(
            db_path,
            int(record["id"]),
            {"status": "confirmed", "issues": []},
            [
                {
                    "field": "status",
                    "original_value": record.get("status") or "",
                    "corrected_value": "confirmed",
                    "action": "confirm",
                }
            ],
        )
        confirmed_ids.append(int(record["id"]))

    remaining = [
        record
        for record in list_recognitions(
            db_path,
            image_id=image_id,
            include_deleted=False,
            include_ignored=False,
        )
        if record.get("status") != "confirmed"
    ]
    return {
        "confirmed": len(confirmed_ids),
        "skipped_low_confidence": skipped_low_confidence,
        "remaining": len(remaining),
    }


def _parse_price_input(value: Any) -> float | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        number = float(text)
    except ValueError as exc:
        raise ValueError("单价必须是数字") from exc
    if not math.isfinite(number) or number < 0:
        raise ValueError("单价必须是非负数字")
    return number


def _format_value_for_correction(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float):
        return f"{value:g}"
    return str(value)


def save_record_review(
    db_path: Path | str,
    recognition_id: int,
    *,
    model_value: Any,
    quantity_value: Any,
    date_value: Any = None,
    default_year: int | None = None,
) -> dict[str, Any]:
    record = get_recognition(db_path, recognition_id)
    if record is None:
        raise KeyError(f"识别记录不存在：{recognition_id}")
    if record.get("is_deleted"):
        raise ValueError("已删除的记录不能修改")

    if date_value is None:
        date_value = record.get("date") or ""
    new_date = normalize_date_input(
        date_value,
        default_year if default_year is not None else date.today().year,
    )
    if not new_date:
        raise ValueError("日期格式无效：请填写 YYYY-MM-DD、12月14日或 12/14")

    new_model = normalize_model(model_value)
    if not new_model or not is_valid_model(new_model):
        raise ValueError("型号格式无效：请填写字母、数字或中文后缀，长度 1-40")

    quantity_text = "" if quantity_value is None else str(quantity_value).strip()
    if quantity_text == "":
        raise ValueError("数量不能为空")
    new_quantity = normalize_quantity(quantity_text)
    if new_quantity is None or new_quantity == 0:
        raise ValueError("数量必须是非0整数")

    old_model = record.get("model") or ""
    old_date = record.get("date") or ""

    corrections: list[dict[str, Any]] = []
    if old_date != new_date:
        corrections.append(
            {
                "field": "date",
                "original_value": old_date,
                "corrected_value": new_date,
                "action": "edit",
            }
        )
    if old_model != new_model:
        corrections.append(
            {
                "field": "model",
                "original_value": old_model,
                "corrected_value": new_model,
                "action": "edit",
            }
        )
    if record.get("quantity") != new_quantity:
        corrections.append(
            {
                "field": "quantity",
                "original_value": _format_value_for_correction(record.get("quantity")),
                "corrected_value": _format_value_for_correction(new_quantity),
                "action": "edit",
            }
        )
    if record.get("status") != "confirmed":
        corrections.append(
            {
                "field": "status",
                "original_value": record.get("status") or "",
                "corrected_value": "confirmed",
                "action": "confirm",
            }
        )

    return apply_recognition_change(
        db_path,
        recognition_id,
        {
            "date": new_date,
            "model": new_model,
            "quantity": new_quantity,
            "price": None,
            "price_source": None,
            "status": "confirmed",
            "issues": [],
        },
        corrections,
    )


def add_manual_record(
    db_path: Path | str,
    image_id: int,
    *,
    model_value: Any,
    quantity_value: Any,
    date_value: Any = None,
    default_year: int | None = None,
    position_after: str | int | None = None,
) -> dict[str, Any]:
    image = get_image(db_path, image_id)
    if image is None:
        raise KeyError(f"图片记录不存在：{image_id}")
    position_row: int | None = None
    position_col: int | None = None
    if position_after is not None:
        if position_after == "start":
            position_col = -1
        elif isinstance(position_after, int) and not isinstance(position_after, bool):
            anchor = get_recognition(db_path, position_after)
            if (
                anchor is None
                or int(anchor.get("image_id") or 0) != int(image_id)
                or bool(anchor.get("is_deleted"))
                or anchor.get("status") == "ignored"
            ):
                raise ValueError("插入位置无效：请选择当前图片中未删除、未忽略的记录")
            position_col = position_after
        else:
            raise ValueError("插入位置无效：仅支持 start 或当前图片的记录 ID")
    new_date = normalize_date_input(
        date_value,
        default_year if default_year is not None else date.today().year,
    )
    if not new_date:
        raise ValueError("日期格式无效：请填写 YYYY-MM-DD、12月14日或 12/14")
    model = normalize_model(model_value)
    if not is_valid_model(model):
        raise ValueError("型号格式无效：允许字母、数字、._- 及中文后缀（如“退”），长度 1-40")
    quantity = normalize_quantity(quantity_value)
    if quantity is None or quantity == 0:
        raise ValueError("数量必须是非0整数")
    cell_id = f"manual_{uuid.uuid4().hex[:8]}"
    raw_record = {
        "cell_id": cell_id,
        "date": new_date,
        "model": model,
        "quantity": quantity,
        "price": None,
        "price_source": None,
        "raw_text": "人工补录",
        "confidence": 1.0,
        "coordinates": [],
        "cell_path": None,
        "row_index": position_row,
        "col_index": position_col,
        "sub_index": 0,
        "status": "confirmed",
        "issues": [],
        "is_deleted": 0,
    }
    return add_manual_recognition(
        db_path,
        image_id,
        raw_record,
        corrections=[
            {
                "field": "record",
                "original_value": "",
                "corrected_value": json.dumps(raw_record, ensure_ascii=False),
                "action": "add",
            }
        ],
    )


def ignore_record(db_path: Path | str, recognition_id: int) -> dict[str, Any]:
    record = get_recognition(db_path, recognition_id)
    if record is None:
        raise KeyError(f"识别记录不存在：{recognition_id}")
    if record.get("status") == "ignored":
        return record
    corrections = [
        {
            "field": "status",
            "original_value": record.get("status") or "",
            "corrected_value": "ignored",
            "action": "ignore",
        }
    ]
    return apply_recognition_change(
        db_path,
        recognition_id,
        {"status": "ignored"},
        corrections,
    )


def delete_record(db_path: Path | str, recognition_id: int) -> dict[str, Any]:
    record = get_recognition(db_path, recognition_id)
    if record is None:
        raise KeyError(f"识别记录不存在：{recognition_id}")
    summary = {
        "model": record.get("model"),
        "quantity": record.get("quantity"),
        "raw_text": record.get("raw_text"),
    }
    corrections = [
        {
            "field": "record",
            "original_value": json.dumps(summary, ensure_ascii=False),
            "corrected_value": "",
            "action": "delete",
        }
    ]
    return apply_recognition_change(
        db_path,
        recognition_id,
        {"is_deleted": 1, "status": "ignored"},
        corrections,
    )


def restore_record(db_path: Path | str, recognition_id: int) -> dict[str, Any]:
    record = get_recognition(db_path, recognition_id)
    if record is None:
        raise KeyError(f"识别记录不存在：{recognition_id}")
    if record.get("is_deleted"):
        raise ValueError("已删除记录不能恢复；请重新补录")
    if record.get("status") != "ignored":
        return record
    issues = assess_simple_issues(
        record.get("date"),
        record.get("model"),
        record.get("quantity"),
        record.get("confidence"),
        medium_threshold=0.90,
    )
    new_status = "confirmed" if not issues else "needs_review"
    corrections = [
        {
            "field": "status",
            "original_value": "ignored",
            "corrected_value": new_status,
            "action": "restore",
        }
    ]
    return apply_recognition_change(
        db_path,
        recognition_id,
        {"status": new_status, "issues": issues},
        corrections,
    )


def update_image_shop(
    db_path: Path | str,
    image_id: int,
    new_shop: str,
    *,
    matcher: PriceMatcher | None = None,
    medium_threshold: float = 0.90,
) -> dict[str, Any]:
    shop = normalize_shop(new_shop)
    if not shop:
        raise ValueError("店铺名称不能为空")
    records = list_recognitions(db_path, image_id=image_id, include_deleted=False)
    update_image(db_path, image_id, {"shop": shop})
    return {
        "updated": len(records),
        "scanned": len(records),
        "pending": 0,
        "needs_review": sum(
            1 for record in records if record.get("status") == "needs_review"
        ),
    }


def get_preflight(
    db_path: Path | str,
    shop: str | None = None,
) -> ExportPreflight:
    records = list_recognitions(db_path, include_deleted=False, include_ignored=True)
    return preflight_export(records, shop)


def export_for_shop(
    db_path: Path | str,
    export_dir: Path | str,
    shop: str,
    export_date: Any = None,
) -> ExportResult:
    records = list_recognitions(db_path, include_deleted=False, include_ignored=True)
    result = export_shop(records, export_dir, shop, export_date=export_date)
    add_export_log(db_path, result.path, result.record_count, result.shop, result.filename)
    return result


def export_all_shops_file(
    db_path: Path | str,
    export_dir: Path | str,
    export_date: Any = None,
) -> ExportResult:
    records = list_recognitions(db_path, include_deleted=False, include_ignored=True)
    result = export_all_shops(records, export_dir, export_date=export_date)
    add_export_log(db_path, result.path, result.record_count, "全部店铺", result.filename)
    return result
