from __future__ import annotations

from pathlib import Path

import numpy as np

from modules.inspection import (
    build_cell_inspection_rows,
    cells_from_stored,
    detection_from_metadata,
    detection_metadata_path,
    draw_ocr_result_overlay,
    load_detection_metadata,
    reconstruct_detection,
    write_detection_metadata,
)
from modules.table_detect import (
    DetectedCell,
    TableDetection,
    draw_cell_boundary_overlay,
    draw_table_boundary_overlay,
    draw_table_overlay,
)


def make_detection() -> TableDetection:
    cells = [
        DetectedCell("r00c00", 0, 0, 1, 1, (120, 140, 320, 220)),
        DetectedCell("r00c01", 0, 1, 1, 1, (320, 140, 520, 220)),
        DetectedCell("r01c00", 1, 0, 1, 1, (120, 220, 320, 300)),
        DetectedCell("r01c01", 1, 1, 1, 1, (320, 220, 520, 300)),
    ]
    return TableDetection(
        success=True,
        cells=cells,
        x_lines=[120, 320, 520],
        y_lines=[140, 220, 300],
        table_box=(120, 140, 520, 300),
        method="adaptive-31-15",
    )


def make_stored_cells() -> list[dict]:
    return [
        {
            "cell_id": "r00c00",
            "row_index": 0,
            "col_index": 0,
            "row_span": 1,
            "col_span": 1,
            "coordinates": [120, 140, 320, 220],
            "cell_path": "cells/r00c00.png",
            "raw_text": "82831=2",
            "confidence": 0.96,
            "date": "2026-12-14",
            "is_empty": 0,
            "is_header": 0,
        },
        {
            "cell_id": "r00c01",
            "row_index": 0,
            "col_index": 1,
            "row_span": 1,
            "col_span": 1,
            "coordinates": [320, 140, 520, 220],
            "cell_path": "cells/r00c01.png",
            "raw_text": "",
            "confidence": 0.0,
            "date": None,
            "is_empty": 1,
            "is_header": 0,
        },
        {
            "cell_id": "r01c00",
            "row_index": 1,
            "col_index": 0,
            "row_span": 1,
            "col_span": 1,
            "coordinates": [120, 220, 320, 300],
            "cell_path": "cells/r01c00.png",
            "raw_text": "",
            "confidence": 0.0,
            "date": None,
            "is_empty": 1,
            "is_header": 0,
        },
        {
            "cell_id": "r01c01",
            "row_index": 1,
            "col_index": 1,
            "row_span": 1,
            "col_span": 1,
            "coordinates": [320, 220, 520, 300],
            "cell_path": "cells/r01c01.png",
            "raw_text": "8666=1",
            "confidence": 0.91,
            "date": "2026-12-14",
            "is_empty": 0,
            "is_header": 0,
        },
    ]


def test_detection_metadata_roundtrip(tmp_path: Path):
    path = detection_metadata_path(tmp_path, 9)
    assert path.name == "image_9_detection.json"
    assert load_detection_metadata(path) is None

    written = write_detection_metadata(
        path,
        make_detection(),
        perspective_applied=True,
        skew_angle=1.25,
    )
    assert path.exists()
    assert written["table_box"] == [120, 140, 520, 300]
    assert written["x_lines"] == [120, 320, 520]
    assert written["y_lines"] == [140, 220, 300]
    assert written["cell_count"] == 4
    assert written["perspective_applied"] is True
    assert written["skew_angle"] == 1.25
    assert written["generated_at"]

    loaded = load_detection_metadata(path)
    assert loaded is not None
    assert loaded["method"] == "adaptive-31-15"
    assert loaded["table_box"] == [120, 140, 520, 300]

    path.write_text("{not-json", encoding="utf-8")
    assert load_detection_metadata(path) is None


def test_reconstruct_detection_from_metadata_and_stored_cells(tmp_path: Path):
    stored = make_stored_cells()
    metadata = write_detection_metadata(
        detection_metadata_path(tmp_path, 3),
        make_detection(),
    )
    assert metadata["success"] is True

    detection = reconstruct_detection(metadata, stored)
    assert detection is not None
    assert detection.success is True
    assert detection.table_box == (120, 140, 520, 300)
    assert detection.x_lines == [120, 320, 520]
    assert detection.y_lines == [140, 220, 300]
    assert [cell.cell_id for cell in detection.cells] == [
        "r00c00",
        "r00c01",
        "r01c00",
        "r01c01",
    ]
    assert detection.method == "adaptive-31-15"

    rebuilt = reconstruct_detection(None, stored)
    assert rebuilt is not None
    assert rebuilt.method == "stored-cells"
    assert rebuilt.table_box == (120, 140, 520, 300)
    assert rebuilt.x_lines == [120, 320, 520]
    assert rebuilt.y_lines == [140, 220, 300]
    assert len(rebuilt.cells) == 4
    assert reconstruct_detection(None, []) is None

    header_cells = [
        {**stored[0], "cell_id": "header_00", "is_header": 1},
        {**stored[0], "cell_id": "bad", "coordinates": [1, 2, 3]},
    ]
    assert [cell.cell_id for cell in cells_from_stored(header_cells)] == []


def test_cell_inspection_rows_include_geometry_empty_state_and_corrections():
    stored = make_stored_cells()
    recognitions = [
        {
            "id": 11,
            "cell_id": "r00c00",
            "date": "2026-12-14",
            "model": "82831",
            "quantity": -2,
            "raw_text": "82831=2",
            "confidence": 0.96,
            "status": "confirmed",
            "issues": [],
        },
        {
            "id": 12,
            "cell_id": "manual",
            "date": "2026-12-14",
            "model": "99999",
            "quantity": -1,
            "raw_text": "",
            "confidence": 1.0,
            "status": "confirmed",
            "issues": [],
        },
    ]
    corrections = [
        {
            "id": 1,
            "recognition_id": 11,
            "field": "model",
            "original_value": "82831",
            "corrected_value": "82832",
            "action": "edit",
            "correction_time": "2026-12-17 10:00:00",
        },
        {
            "id": 2,
            "recognition_id": 11,
            "field": "quantity",
            "original_value": "-2",
            "corrected_value": "-3",
            "action": "edit",
            "correction_time": "2026-12-17 10:05:00",
        },
        {
            "id": 3,
            "recognition_id": 12,
            "field": "model",
            "original_value": "",
            "corrected_value": "99999",
            "action": "edit",
            "correction_time": "2026-12-17 10:10:00",
        },
    ]

    rows = build_cell_inspection_rows(stored, recognitions, corrections)
    assert len(rows) == 4
    by_id = {row["cell_id"]: row for row in rows}

    first = by_id["r00c00"]
    assert first["x"] == 120 and first["y"] == 140
    assert first["width"] == 200 and first["height"] == 80
    assert first["coordinates"] == [120, 140, 320, 220]
    assert first["is_empty"] is False
    assert first["raw_text"] == "82831=2"
    assert first["confidence"] == 0.96
    assert first["cell_path"] == "cells/r00c00.png"
    assert len(first["records"]) == 1
    assert first["records"][0]["model"] == "82831"
    assert [entry["id"] for entry in first["corrections"]] == [2, 1]
    assert first["latest_correction"]["field"] == "quantity"
    assert first["latest_correction"]["corrected_value"] == "-3"

    empty = by_id["r00c01"]
    assert empty["is_empty"] is True
    assert empty["raw_text"] == ""
    assert empty["records"] == []
    assert empty["latest_correction"] is None

    assert by_id["r01c01"]["is_empty"] is False


def test_overlay_stays_inside_table_box_and_only_labels_on_request():
    image = np.full((420, 640, 3), 255, dtype=np.uint8)
    detection = make_detection()
    x1, y1, x2, y2 = detection.table_box
    outside = np.ones(image.shape[:2], dtype=bool)
    outside[y1 : y2 + 1, x1 : x2 + 1] = False

    boundary = draw_table_boundary_overlay(image, detection)
    assert np.array_equal(boundary[outside], image[outside])
    assert not np.array_equal(boundary, image)

    default_overlay = draw_table_overlay(image, detection)
    unlabeled = draw_cell_boundary_overlay(
        image, detection, show_cell_ids=False
    )
    assert np.array_equal(default_overlay, unlabeled)
    assert np.array_equal(default_overlay[outside], image[outside])
    assert np.array_equal(image, np.full((420, 640, 3), 255, dtype=np.uint8))

    labelled = draw_cell_boundary_overlay(
        image, detection, show_cell_ids=True
    )
    assert not np.array_equal(labelled, default_overlay)
    selected = draw_cell_boundary_overlay(
        image,
        detection,
        selected_cell_id="r00c00",
        empty_cell_ids={"r00c01", "r01c00"},
    )
    assert not np.array_equal(selected, default_overlay)
    assert np.array_equal(selected[outside], image[outside])

    rows = build_cell_inspection_rows(
        make_stored_cells(),
        [
            {
                "id": 1,
                "cell_id": "r00c00",
                "model": "82831",
                "quantity": -2,
                "status": "confirmed",
            }
        ],
        [],
    )
    ocr_overlay = draw_ocr_result_overlay(image, detection, rows)
    assert not np.array_equal(ocr_overlay, default_overlay)
    assert np.array_equal(ocr_overlay[outside], image[outside])


def test_debug_page_registered_and_contains_four_stages(project_root: Path):
    app_source = (project_root / "app.py").read_text(encoding="utf-8")
    debug_source = (project_root / "pages" / "debug.py").read_text(encoding="utf-8")
    review_source = (project_root / "pages" / "review.py").read_text(encoding="utf-8")
    upload_source = (project_root / "pages" / "upload.py").read_text(encoding="utf-8")

    assert "pages/debug.py" in app_source
    assert "检测调试" in app_source
    assert "[upload_page, review_page, export_page, debug_page]" in app_source
    for stage in (
        "A · 原始图片",
        "B · 表格边界图",
        "C · 单元格切割图",
        "D · OCR 识别结果",
    ):
        assert stage in debug_source
    for expected in (
        "单元格编号",
        "裁切图",
        "OCR 原始结果",
        "识别置信度",
        "人工修正结果",
        "原始上传照片",
        "show_cell_ids=True",
        "draw_table_boundary_overlay",
        "draw_ocr_result_overlay",
    ):
        assert expected in debug_source
    assert "查看单元格边界图" in review_source
    assert "查看单元格边界图" in upload_source
    assert "查看表格网格叠加图" not in review_source
