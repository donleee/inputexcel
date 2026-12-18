from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Sequence

import cv2
import numpy as np

from modules.table_detect import (
    DetectedCell,
    TableDetection,
    draw_cell_boundary_overlay,
)


def detection_metadata_path(processed_dir: Path | str, image_id: int) -> Path:
    return Path(processed_dir) / f"image_{int(image_id)}_detection.json"


def write_detection_metadata(
    path: Path | str,
    detection: TableDetection,
    *,
    perspective_applied: bool = False,
    skew_angle: float = 0.0,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "success": bool(detection.success),
        "reason": detection.reason,
        "method": detection.method,
        "table_box": (
            [int(value) for value in detection.table_box]
            if detection.table_box is not None
            else None
        ),
        "x_lines": [int(round(value)) for value in detection.x_lines],
        "y_lines": [int(round(value)) for value in detection.y_lines],
        "cell_count": len(detection.cells),
        "perspective_applied": bool(perspective_applied),
        "skew_angle": round(float(skew_angle or 0.0), 4),
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return payload


def load_detection_metadata(path: Path | str) -> dict[str, Any] | None:
    source = Path(path)
    if not source.exists():
        return None
    try:
        payload = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError):
        return None
    return payload if isinstance(payload, dict) else None


def cells_from_stored(stored_cells: Sequence[dict[str, Any]]) -> list[DetectedCell]:
    cells: list[DetectedCell] = []
    for cell in stored_cells:
        if int(cell.get("is_header") or 0):
            continue
        coordinates = cell.get("coordinates") or []
        if not isinstance(coordinates, (list, tuple)) or len(coordinates) != 4:
            continue
        try:
            x1, y1, x2, y2 = [int(round(float(value))) for value in coordinates]
        except (TypeError, ValueError):
            continue
        if x2 <= x1 or y2 <= y1:
            continue
        cells.append(
            DetectedCell(
                cell_id=str(cell.get("cell_id") or ""),
                row=int(cell.get("row_index") or 0),
                col=int(cell.get("col_index") or 0),
                row_span=int(cell.get("row_span") or 1),
                col_span=int(cell.get("col_span") or 1),
                box=(x1, y1, x2, y2),
            )
        )
    cells.sort(key=lambda cell: (cell.row, cell.col, cell.y1, cell.x1))
    return cells


def detection_from_metadata(
    metadata: dict[str, Any],
    cells: Sequence[DetectedCell] | None = None,
) -> TableDetection:
    table_box_value = metadata.get("table_box")
    table_box: tuple[int, int, int, int] | None = None
    if (
        isinstance(table_box_value, (list, tuple))
        and len(table_box_value) == 4
    ):
        try:
            table_box = tuple(
                int(round(float(value))) for value in table_box_value
            )
        except (TypeError, ValueError):
            table_box = None
    x_lines = [
        int(round(float(value)))
        for value in (metadata.get("x_lines") or [])
        if isinstance(value, (int, float))
    ]
    y_lines = [
        int(round(float(value)))
        for value in (metadata.get("y_lines") or [])
        if isinstance(value, (int, float))
    ]
    cell_list = list(cells or [])
    return TableDetection(
        success=bool(metadata.get("success")) and bool(cell_list),
        cells=cell_list,
        x_lines=x_lines,
        y_lines=y_lines,
        table_box=table_box,
        reason=metadata.get("reason"),
        method=metadata.get("method"),
    )


def reconstruct_detection(
    metadata: dict[str, Any] | None,
    stored_cells: Sequence[dict[str, Any]],
) -> TableDetection | None:
    cells = cells_from_stored(stored_cells)
    if metadata is not None:
        return detection_from_metadata(metadata, cells)
    if not cells:
        return None
    x1 = min(cell.x1 for cell in cells)
    y1 = min(cell.y1 for cell in cells)
    x2 = max(cell.x2 for cell in cells)
    y2 = max(cell.y2 for cell in cells)
    x_lines = sorted(
        {
            value
            for cell in cells
            for value in (cell.x1, cell.x2)
        }
    )
    y_lines = sorted(
        {
            value
            for cell in cells
            for value in (cell.y1, cell.y2)
        }
    )
    return TableDetection(
        success=True,
        cells=cells,
        x_lines=x_lines,
        y_lines=y_lines,
        table_box=(x1, y1, x2, y2),
        method="stored-cells",
    )


def build_cell_inspection_rows(
    cells: Sequence[dict[str, Any]],
    recognitions: Sequence[dict[str, Any]],
    corrections: Sequence[dict[str, Any]],
) -> list[dict[str, Any]]:
    records_by_cell: dict[str, list[dict[str, Any]]] = {}
    cell_by_recognition: dict[int, str] = {}
    for record in recognitions:
        cell_id = str(record.get("cell_id") or "")
        records_by_cell.setdefault(cell_id, []).append(record)
        if record.get("id") is not None:
            try:
                cell_by_recognition[int(record["id"])] = cell_id
            except (TypeError, ValueError):
                continue

    corrections_by_cell: dict[str, list[dict[str, Any]]] = {}
    ordered_corrections = sorted(
        corrections,
        key=lambda item: int(item.get("id") or 0),
        reverse=True,
    )
    for correction in ordered_corrections:
        recognition_id = correction.get("recognition_id")
        try:
            cell_id = cell_by_recognition.get(int(recognition_id))
        except (TypeError, ValueError):
            cell_id = None
        if cell_id is None:
            continue
        corrections_by_cell.setdefault(cell_id, []).append(correction)

    rows: list[dict[str, Any]] = []
    for cell in cells:
        coordinates = cell.get("coordinates") or []
        if isinstance(coordinates, (list, tuple)) and len(coordinates) == 4:
            x1, y1, x2, y2 = [int(round(float(value))) for value in coordinates]
        else:
            x1 = y1 = x2 = y2 = 0
        cell_id = str(cell.get("cell_id") or "")
        cell_records = records_by_cell.get(cell_id, [])
        cell_corrections = corrections_by_cell.get(cell_id, [])
        rows.append(
            {
                "cell_id": cell_id,
                "row_index": int(cell.get("row_index") or 0),
                "column_index": int(cell.get("col_index") or 0),
                "row_span": int(cell.get("row_span") or 1),
                "col_span": int(cell.get("col_span") or 1),
                "x": x1,
                "y": y1,
                "width": max(0, x2 - x1),
                "height": max(0, y2 - y1),
                "coordinates": [x1, y1, x2, y2],
                "cell_path": cell.get("cell_path"),
                "is_empty": bool(int(cell.get("is_empty") or 0)),
                "raw_text": str(cell.get("raw_text") or ""),
                "confidence": float(cell.get("confidence") or 0.0),
                "date": cell.get("date"),
                "is_header": bool(cell.get("is_header")),
                "records": cell_records,
                "corrections": cell_corrections,
                "latest_correction": (
                    cell_corrections[0] if cell_corrections else None
                ),
            }
        )
    return rows


def draw_ocr_result_overlay(
    image: np.ndarray,
    detection: TableDetection,
    rows: Sequence[dict[str, Any]],
) -> np.ndarray:
    overlay = draw_cell_boundary_overlay(
        image,
        detection,
        show_cell_ids=False,
    )
    for row in rows:
        records = row.get("records") or []
        if not records:
            continue
        coordinates = row.get("coordinates") or []
        if not isinstance(coordinates, (list, tuple)) or len(coordinates) != 4:
            continue
        x1, y1, x2, y2 = [int(round(float(value))) for value in coordinates]
        labels = []
        for record in records:
            model = str(record.get("model") or "?").strip()
            quantity = record.get("quantity")
            labels.append(
                f"{model} {int(quantity)}"
                if quantity is not None
                else model
            )
        text = " | ".join(labels)[:28]
        (text_width, text_height), _ = cv2.getTextSize(
            text,
            cv2.FONT_HERSHEY_SIMPLEX,
            0.42,
            1,
        )
        tag_left = x1 + 3
        tag_top = y1 + 3
        tag_right = min(
            max(x1 + 3, x2 - 2),
            tag_left + text_width + 6,
        )
        tag_bottom = min(
            max(y1 + 3, y2 - 2),
            tag_top + text_height + 7,
        )
        cv2.rectangle(
            overlay,
            (tag_left, tag_top),
            (tag_right, tag_bottom),
            (255, 255, 255),
            -1,
        )
        cv2.putText(
            overlay,
            text,
            (tag_left + 2, tag_bottom - 3),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.42,
            (130, 60, 20),
            1,
            cv2.LINE_AA,
        )
    return overlay
