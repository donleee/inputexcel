from __future__ import annotations

import argparse
import csv
import hashlib
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

import cv2
import numpy as np
from PIL import Image, ImageOps


PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from modules.data_parser import normalize_ocr_text
from modules.handwriting_ocr import (
    BaseOCRBackend,
    create_backend,
)
from modules.image_process import (
    compute_file_hash,
    detect_table_corners,
    order_points,
    read_image,
    rectify_table_region,
    write_image,
)
from modules.table_detect import (
    RectifiedGrid,
    build_grid_cells,
    crop_grid_cell,
    detect_table,
    detect_rectified_grid,
    draw_rectified_grid_overlay,
    erase_grid_lines,
)


SUPPORTED_EXTENSIONS = {".jpg", ".jpeg", ".png"}
FALLBACK_DETECTION_WIDTH = 1200
TABLE_TOP_MARGIN = 0.02
TABLE_SIDE_MARGIN = 0.04
TABLE_BOTTOM_MARGIN = 0.02
SALES_LIST_LAYOUT = "sales-list"
GRID_LAYOUT = "grid"
SALES_LIST_LAYOUTS = {GRID_LAYOUT, SALES_LIST_LAYOUT}
SALES_LIST_PRINTED_COLUMNS = 7
SALES_LIST_WIDE_COLUMN = 1
SALES_LIST_MIN_COLUMN_ROWS = 3
SALES_LIST_SPLIT_GAP_PX = 26
CSV_COLUMNS = [
    "image_id",
    "cell_id",
    "crop_path",
    "row",
    "col",
    "x1",
    "y1",
    "x2",
    "y2",
    "ocr_text",
    "ocr_confidence",
    "label_text",
    "label_status",
]


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def normalize_orientation(source: Path, target: Path) -> tuple[int, int, bool]:
    target.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(source) as original:
        orientation = int(original.getexif().get(274, 1) or 1)
        normalized = ImageOps.exif_transpose(original).convert("RGB")
        normalized.save(
            target,
            format="JPEG",
            quality=95,
            subsampling=0,
            optimize=True,
        )
        return normalized.width, normalized.height, orientation != 1


def _resize_to_width(image: np.ndarray, width: int) -> np.ndarray:
    height, current_width = image.shape[:2]
    if current_width == width:
        return image.copy()
    target_height = max(1, int(round(height * width / current_width)))
    return cv2.resize(
        image,
        (width, target_height),
        interpolation=cv2.INTER_AREA,
    )


def auto_detect_table_quad(image: np.ndarray) -> np.ndarray | None:
    work = _resize_to_width(image, FALLBACK_DETECTION_WIDTH)
    corners = detect_table_corners(work)
    if corners is not None:
        return order_points(corners)
    detection = detect_table(work)
    if detection.success and detection.table_box is not None:
        x1, y1, x2, y2 = detection.table_box
        return order_points(
            [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]
        )
    return None


def load_calibrations(
    path: Path,
) -> tuple[int, dict[str, tuple[tuple[float, float], ...]]]:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    reference_width = int(payload.get("reference_width", 1200))
    entries = payload.get("images", [])
    calibrations: dict[str, tuple[tuple[float, float], ...]] = {}
    if isinstance(entries, list):
        for entry in entries:
            sha256 = str(entry["sha256"]).lower()
            points = tuple(
                (float(point[0]), float(point[1]))
                for point in entry["points"]
            )
            if len(points) != 4:
                raise ValueError(f"校准四角必须为 4 个点：{sha256}")
            calibrations[sha256] = points
    elif isinstance(entries, dict):
        for sha256, raw_points in entries.items():
            points = tuple(
                (float(point[0]), float(point[1]))
                for point in raw_points
            )
            if len(points) != 4:
                raise ValueError(f"校准四角必须为 4 个点：{sha256}")
            calibrations[str(sha256).lower()] = points
    else:
        raise ValueError("校准文件的 images 必须是列表或对象")
    return reference_width, calibrations


def _resolve_quad(
    image: np.ndarray,
    *,
    source: Path,
    source_hash: str,
    table_quads: Mapping[str, Sequence[Sequence[float]]] | None,
    reference_width: int,
) -> tuple[np.ndarray | None, str]:
    points: Sequence[Sequence[float]] | None = None
    if table_quads:
        points = table_quads.get(source_hash) or table_quads.get(source.name)
    if points is not None:
        scaled = np.asarray(points, dtype=np.float32).copy()
        scale = image.shape[1] / float(reference_width)
        scaled *= scale
        return order_points(scaled), "calibration"
    corners = auto_detect_table_quad(image)
    if corners is None:
        return None, "failed"
    scale = image.shape[1] / float(FALLBACK_DETECTION_WIDTH)
    return order_points(corners.astype(np.float32) * scale), "auto"


def _rectified_table_box(
    width: int,
    height: int,
) -> tuple[int, int, int, int]:
    left = int(
        round(width * TABLE_SIDE_MARGIN / (1.0 + 2.0 * TABLE_SIDE_MARGIN))
    )
    top = int(
        round(
            height
            * TABLE_TOP_MARGIN
            / (1.0 + TABLE_TOP_MARGIN + TABLE_BOTTOM_MARGIN)
        )
    )
    right = width - 1 - left
    bottom = height - 1 - top
    return left, top, right, bottom


def _grid_metadata(grid: RectifiedGrid) -> dict[str, Any]:
    return {
        "rows": grid.rows,
        "columns": grid.columns,
        "x_lines": grid.x_lines,
        "y_lines": grid.y_lines,
        "table_box": list(grid.table_box),
    }


def _extract_ink_crop(crop: np.ndarray) -> np.ndarray | None:
    if crop is None or crop.size == 0:
        return None
    gray = (
        cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        if crop.ndim == 3
        else crop
    )
    kernel_size = max(
        15,
        min(41, int(round(min(gray.shape[:2]) * 0.35))),
    )
    if kernel_size % 2 == 0:
        kernel_size += 1
    background = cv2.morphologyEx(
        gray,
        cv2.MORPH_CLOSE,
        cv2.getStructuringElement(
            cv2.MORPH_ELLIPSE,
            (kernel_size, kernel_size),
        ),
    )
    difference = background.astype(np.int16) - gray.astype(np.int16)
    binary = cv2.adaptiveThreshold(
        gray,
        255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY_INV,
        31,
        11,
    )
    line_mask = np.zeros_like(binary)
    thickness = max(3, min(9, int(round(min(gray.shape[:2]) * 0.035))))
    horizontal_segments = cv2.HoughLinesP(
        binary,
        1,
        np.pi / 1800,
        threshold=20,
        minLineLength=max(20, int(gray.shape[1] * 0.42)),
        maxLineGap=max(8, int(gray.shape[1] * 0.10)),
    )
    if horizontal_segments is not None:
        for x1, y1, x2, y2 in np.asarray(horizontal_segments).reshape(-1, 4):
            dx = abs(int(x2) - int(x1))
            dy = abs(int(y2) - int(y1))
            if dx > 0 and dy / dx <= 0.14:
                cv2.line(
                    line_mask,
                    (int(x1), int(y1)),
                    (int(x2), int(y2)),
                    255,
                    thickness,
                )
    vertical_segments = cv2.HoughLinesP(
        binary,
        1,
        np.pi / 1800,
        threshold=20,
        minLineLength=max(18, int(gray.shape[0] * 0.42)),
        maxLineGap=max(8, int(gray.shape[0] * 0.10)),
    )
    if vertical_segments is not None:
        for x1, y1, x2, y2 in np.asarray(vertical_segments).reshape(-1, 4):
            dx = abs(int(x2) - int(x1))
            dy = abs(int(y2) - int(y1))
            if dy > 0 and dx / dy <= 0.14:
                cv2.line(
                    line_mask,
                    (int(x1), int(y1)),
                    (int(x2), int(y2)),
                    255,
                    thickness,
                )
    horizontal_lines = cv2.morphologyEx(
        binary,
        cv2.MORPH_OPEN,
        cv2.getStructuringElement(
            cv2.MORPH_RECT,
            (max(20, int(gray.shape[1] * 0.32)), 1),
        ),
    )
    vertical_lines = cv2.morphologyEx(
        binary,
        cv2.MORPH_OPEN,
        cv2.getStructuringElement(
            cv2.MORPH_RECT,
            (1, max(16, int(gray.shape[0] * 0.32))),
        ),
    )
    height, width = gray.shape[:2]
    top_bottom_band = max(8, int(round(height * 0.09)))
    left_right_band = max(8, int(round(width * 0.05)))
    edge_mask = np.zeros_like(binary)
    edge_mask[: min(height, top_bottom_band), :] = 255
    edge_mask[max(0, height - top_bottom_band):, :] = 255
    edge_mask[:, : min(width, left_right_band)] = 255
    edge_mask[:, max(0, width - left_right_band):] = 255
    line_mask = cv2.bitwise_and(line_mask, edge_mask)
    morphological_lines = cv2.dilate(
        cv2.bitwise_or(horizontal_lines, vertical_lines),
        np.ones((5, 5), np.uint8),
        iterations=1,
    )
    morphological_lines = cv2.bitwise_and(morphological_lines, edge_mask)
    line_mask = cv2.bitwise_or(line_mask, morphological_lines)
    ink_mask = (
        (difference >= 28) & (line_mask == 0)
    ).astype(np.uint8)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(
        ink_mask,
        connectivity=8,
    )
    area = float(gray.shape[0] * gray.shape[1])
    minimum_component = max(6, int(round(area * 0.00015)))
    ink_pixels = 0
    kept_labels: list[int] = []
    for index in range(1, count):
        component_area = int(stats[index, cv2.CC_STAT_AREA])
        if component_area >= minimum_component:
            ink_pixels += component_area
            kept_labels.append(index)
    if ink_pixels / max(1.0, area) < 0.0025:
        return None
    if not kept_labels:
        return None
    kept_mask = np.isin(labels, kept_labels)
    ys, xs = np.where(kept_mask)
    if ys.size == 0 or xs.size == 0:
        return None
    ink_height = int(ys.max() - ys.min() + 1)
    ink_width = int(xs.max() - xs.min() + 1)
    if ink_height < max(20, int(round(gray.shape[0] * 0.18))):
        return None
    if ink_width < max(12, int(round(gray.shape[1] * 0.05))):
        return None
    padding = max(8, int(round(min(gray.shape[:2]) * 0.04)))
    y1 = max(0, int(ys.min()) - padding)
    y2 = min(crop.shape[0], int(ys.max()) + padding + 1)
    x1 = max(0, int(xs.min()) - padding)
    x2 = min(crop.shape[1], int(xs.max()) + padding + 1)
    return crop[y1:y2, x1:x2].copy()


def _split_wide_ink_crop(crop: np.ndarray | None) -> list[np.ndarray]:
    """Split the printed 名称及规格 cell into its two handwritten columns."""
    if crop is None or crop.size == 0:
        return []
    gray = (
        cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        if crop.ndim == 3
        else crop
    )
    _, binary = cv2.threshold(
        gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU
    )
    profile = (binary > 0).sum(axis=0).astype(np.int64)
    active = np.where(profile >= 2)[0]
    if active.size == 0:
        return [crop]
    width = crop.shape[1]
    margin = max(8, int(round(width * 0.03)))
    interior = active[(active >= margin) & (active < width - margin)]
    if interior.size == 0:
        interior = active
    start, end = int(interior[0]), int(interior[-1])
    positions = active[(active >= start) & (active <= end)]
    if positions.size == 0:
        return [crop]
    best_gap = 0
    best_span: tuple[int, int] | None = None
    previous = int(positions[0])
    for position in positions[1:]:
        position = int(position)
        gap = position - previous - 1
        if gap > best_gap:
            best_gap = gap
            best_span = (previous, position)
        previous = position
    padding = max(8, int(round(min(crop.shape[:2]) * 0.04)))
    if best_span is None or best_gap < SALES_LIST_SPLIT_GAP_PX:
        trimmed = crop[
            :,
            max(0, start - padding) : min(width, end + 1 + padding),
        ]
        return [trimmed.copy()]
    left_end, right_start = best_span
    left = crop[
        :,
        max(0, start - padding) : min(width, left_end + 1 + padding),
    ].copy()
    right = crop[
        :,
        max(0, right_start - padding) : min(width, end + 1 + padding),
    ].copy()
    return [part for part in (left, right) if part.size > 0]


def _build_sales_list_targets(
    cleaned: np.ndarray,
    cells: Sequence[Any],
) -> list[tuple[int, int, str, np.ndarray, tuple[int, int, int, int]]]:
    """Build single-record cell crops for the 销售清单 layout.

    Handwritten records live in the two halves of the printed 名称及规格
    column plus the printed 单位/数量/单价/金额 columns. The printed 备注
    column is included only when the page actually writes records in it.
    """
    printed = [
        cell for cell in cells if cell.col < SALES_LIST_PRINTED_COLUMNS
    ]
    by_row: dict[int, dict[int, Any]] = {}
    for cell in printed:
        by_row.setdefault(cell.row, {})[cell.col] = cell
    ink_cache: dict[tuple[int, int], np.ndarray | None] = {}

    def ink(row: int, col: int) -> np.ndarray | None:
        key = (row, col)
        if key not in ink_cache:
            cell = by_row.get(row, {}).get(col)
            ink_cache[key] = (
                _extract_ink_crop(
                    crop_grid_cell(cleaned, cell, inset_pixels=2)
                )
                if cell is not None
                else None
            )
        return ink_cache[key]

    row_indexes = sorted(by_row)
    if len(row_indexes) < 3:
        return []
    header_row = row_indexes[0]
    for row in row_indexes:
        if all(
            ink(row, col) is not None
            for col in range(SALES_LIST_PRINTED_COLUMNS)
        ):
            header_row = row
            break
    last_row = row_indexes[-1]
    data_rows = [
        row for row in row_indexes if header_row < row < last_row
    ]
    right_columns = [
        col
        for col in range(2, SALES_LIST_PRINTED_COLUMNS)
        if sum(1 for row in data_rows if ink(row, col) is not None)
        >= SALES_LIST_MIN_COLUMN_ROWS
    ]

    targets: list[
        tuple[int, int, str, np.ndarray, tuple[int, int, int, int]]
    ] = []
    for row in data_rows:
        wide_cell = by_row[row].get(SALES_LIST_WIDE_COLUMN)
        wide_ink = ink(row, SALES_LIST_WIDE_COLUMN)
        if wide_cell is not None and wide_ink is not None:
            parts = _split_wide_ink_crop(wide_ink)
            for index, part in enumerate(parts[:2]):
                targets.append(
                    (
                        row,
                        index,
                        f"r{row:02d}c{index:02d}",
                        part,
                        wide_cell.box,
                    )
                )
        for logical_col, printed_col in enumerate(right_columns, start=2):
            cell = by_row[row].get(printed_col)
            crop = ink(row, printed_col)
            if cell is not None and crop is not None:
                targets.append(
                    (
                        row,
                        logical_col,
                        f"r{row:02d}c{logical_col:02d}",
                        crop,
                        cell.box,
                    )
                )
    return targets


def _discover_images(source_dir: Path, explicit: Sequence[Path] | None) -> list[Path]:
    if explicit:
        paths = [Path(value).expanduser().resolve() for value in explicit]
    else:
        paths = sorted(
            path.resolve()
            for path in source_dir.iterdir()
            if path.is_file() and path.suffix.lower() in SUPPORTED_EXTENSIONS
        )
    missing = [path for path in paths if not path.is_file()]
    if missing:
        raise FileNotFoundError(f"训练图片不存在：{missing[0]}")
    if not paths:
        raise ValueError("没有找到可导入的 JPG/JPEG/PNG 图片")
    return paths


def _safe_name(image_id: str, source: Path) -> str:
    return f"{image_id}_{source.name}"


def import_training_images(
    sources: Sequence[Path],
    output_dir: Path,
    *,
    dataset_name: str,
    backend: BaseOCRBackend | None = None,
    run_ocr: bool = True,
    default_year: int = 2026,
    table_quads: Mapping[str, Sequence[Sequence[float]]] | None = None,
    calibration_reference_width: int = 1200,
    layout: str = GRID_LAYOUT,
) -> dict[str, Any]:
    if layout not in SALES_LIST_LAYOUTS:
        raise ValueError(f"未知版式：{layout}")
    output = Path(output_dir).resolve()
    manifest_path = output / "manifest.json"
    if manifest_path.exists():
        raise FileExistsError(f"训练数据集已存在：{manifest_path}")
    raw_dir = output / "raw"
    images_dir = output / "images"
    cells_dir = output / "cells"
    rectified_dir = output / "rectified"
    overlays_dir = output / "overlays"
    for directory in (
        raw_dir,
        images_dir,
        cells_dir,
        rectified_dir,
        overlays_dir,
    ):
        directory.mkdir(parents=True, exist_ok=True)

    ocr_backend = create_backend("rapidocr") if run_ocr and backend is None else backend
    annotations: list[dict[str, Any]] = []
    manifest_images: list[dict[str, Any]] = []
    total_grid_cells = 0
    detected_tables = 0

    for index, source_path in enumerate(sources, start=1):
        source = Path(source_path).resolve()
        image_id = f"{index:03d}"
        raw_target = raw_dir / _safe_name(image_id, source)
        normalized_target = images_dir / f"{image_id}_upright.jpg"
        shutil.copyfile(source, raw_target)
        source_hash = compute_file_hash(source)
        normalized_width, normalized_height, orientation_applied = normalize_orientation(
            source, normalized_target
        )
        image = read_image(normalized_target)
        quad, quad_source = _resolve_quad(
            image,
            source=source,
            source_hash=source_hash,
            table_quads=table_quads,
            reference_width=calibration_reference_width,
        )
        grid: RectifiedGrid | None = None
        exported = 0
        rectified_path = rectified_dir / f"{image_id}_rectified.jpg"
        clean_path = rectified_dir / f"{image_id}_clean.jpg"
        overlay_path = overlays_dir / f"{image_id}_grid.jpg"
        grid_cell_count = 0
        if quad is not None:
            rectified = rectify_table_region(
                image,
                quad,
                top_margin_ratio=TABLE_TOP_MARGIN,
                side_margin_ratio=TABLE_SIDE_MARGIN,
                bottom_margin_ratio=TABLE_BOTTOM_MARGIN,
            )
            write_image(rectified_path, rectified)
            rectified_height, rectified_width = rectified.shape[:2]
            grid = detect_rectified_grid(
                rectified,
                _rectified_table_box(
                    rectified_width,
                    rectified_height,
                ),
            )
        if grid is not None:
            detected_tables += 1
            cells = build_grid_cells(grid)
            grid_cell_count = len(cells)
            total_grid_cells += grid_cell_count
            cleaned = erase_grid_lines(rectified, grid)
            write_image(clean_path, cleaned)
            write_image(
                overlay_path,
                draw_rectified_grid_overlay(rectified, grid, cells),
            )
            if layout == SALES_LIST_LAYOUT:
                prepared = _build_sales_list_targets(cleaned, cells)
            else:
                prepared = []
                for cell in cells:
                    crop = _extract_ink_crop(
                        crop_grid_cell(cleaned, cell, inset_pixels=2)
                    )
                    if crop is None:
                        continue
                    prepared.append(
                        (
                            cell.row,
                            cell.col,
                            cell.cell_id,
                            crop,
                            cell.box,
                        )
                    )
            for row_index, col_index, cell_id, crop, box in prepared:
                crop_name = f"{image_id}_{cell_id}.png"
                crop_path = cells_dir / crop_name
                write_image(crop_path, crop)
                ocr_text = ""
                ocr_confidence = 0.0
                if ocr_backend is not None:
                    result = ocr_backend.recognize_cell_line(crop)
                    ocr_text = normalize_ocr_text(result.text)
                    ocr_confidence = round(
                        float(result.confidence or 0.0), 4
                    )
                annotations.append(
                    {
                        "image_id": image_id,
                        "cell_id": cell_id,
                        "crop_path": f"cells/{crop_name}",
                        "row": row_index,
                        "col": col_index,
                        "x1": box[0],
                        "y1": box[1],
                        "x2": box[2],
                        "y2": box[3],
                        "ocr_text": ocr_text,
                        "ocr_confidence": ocr_confidence,
                        "label_text": "",
                        "label_status": (
                            "needs_review" if ocr_text else "needs_label"
                        ),
                    }
                )
                exported += 1
        detection_info = {
            "success": grid is not None,
            "method": "rectified-grid" if grid is not None else "none",
            "quad_source": quad_source,
            "grid_cells": grid_cell_count,
            "grid": _grid_metadata(grid) if grid is not None else None,
            "rectified_path": (
                f"rectified/{rectified_path.name}"
                if rectified_path.exists()
                else None
            ),
            "overlay_path": (
                f"overlays/{overlay_path.name}"
                if overlay_path.exists()
                else None
            ),
        }
        manifest_images.append(
            {
                "id": image_id,
                "source_name": source.name,
                "source_sha256": source_hash,
                "raw_path": f"raw/{raw_target.name}",
                "normalized_path": f"images/{normalized_target.name}",
                "normalized_sha256": _sha256(normalized_target),
                "width": normalized_width,
                "height": normalized_height,
                "orientation_applied": orientation_applied,
                "detection": detection_info,
                "exported_cells": exported,
            }
        )

    manifest = {
        "dataset": dataset_name,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "default_year": default_year,
        "layout": layout,
        "label_policy": "ocr_prefill_requires_human_review",
        "calibration_reference_width": calibration_reference_width,
        "images": manifest_images,
        "totals": {
            "images": len(manifest_images),
            "table_detected_images": detected_tables,
            "grid_cells": total_grid_cells,
            "exported_cells": len(annotations),
        },
    }
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    with (output / "annotations.jsonl").open("w", encoding="utf-8") as handle:
        for row in annotations:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    with (output / "annotations.csv").open(
        "w", encoding="utf-8-sig", newline=""
    ) as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        writer.writerows(annotations)
    image_ids = [entry["id"] for entry in manifest_images]
    if len(image_ids) >= 6:
        split_payload = {
            "train": image_ids[:-2],
            "validation": image_ids[-2:-1],
            "test": image_ids[-1:],
        }
    elif len(image_ids) >= 2:
        split_payload = {
            "train": image_ids[:-1],
            "validation": [],
            "test": image_ids[-1:],
        }
    else:
        split_payload = {
            "train": image_ids,
            "validation": [],
            "test": [],
        }
    (output / "splits.json").write_text(
        json.dumps(split_payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (output / "README.md").write_text(
        "\n".join(
            [
                f"# {dataset_name}",
                "",
                f"- 图片数：{len(manifest_images)}",
                f"- 矫正并检测表格：{detected_tables} 张",
                f"- 网格单元格：{total_grid_cells}",
                f"- 导出非空单格：{len(annotations)}",
                f"- 版式：{'销售清单（名称及规格拆两列，备注列有内容时保留）' if layout == SALES_LIST_LAYOUT else '按印刷网格裁切'}",
                "- `raw/`：用户原图副本，字节保持不变。",
                "- `images/`：按 EXIF 转正后的 JPEG。",
                "- `rectified/`：透视矫正图及擦除网格线后的裁切源图。",
                "- `overlays/`：网格检测叠加图，供抽检。",
                "- `cells/`：按网格交点裁切、无网格线的单格图。",
                "- `annotations.csv` / `annotations.jsonl`：OCR 预标注结果。",
                "- `splits.json`：按整页划分的 train / validation / test，避免同页泄漏。",
                "",
                "## 标注规则",
                "",
                "- `ocr_text` 只是当前 OCR 预填，不能视为人工真值。",
                "- 人工核对后将最终文本写入 `label_text`，并把 `label_status` 改为 `verified`。",
                "- 斜线、涂改无法确认或非记录格可标为 `ignore`。",
                "- 在完成人工校对前，不得将本目录直接用于模型微调或验收。",
                "",
            ]
        ),
        encoding="utf-8",
    )
    return manifest


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass
    parser = argparse.ArgumentParser(description="导入手写单训练图片并生成待校对预标注")
    parser.add_argument("--source-dir", type=Path, default=Path("."))
    parser.add_argument("--images", nargs="*", type=Path, default=None)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--dataset-name", default="return_slips_training")
    parser.add_argument("--year", type=int, default=2026)
    parser.add_argument("--no-ocr", action="store_true")
    parser.add_argument(
        "--layout",
        choices=sorted(SALES_LIST_LAYOUTS),
        default=GRID_LAYOUT,
        help="grid=按印刷网格直接裁切；sales-list=销售清单（名称及规格拆两列）",
    )
    parser.add_argument(
        "--calibrations",
        type=Path,
        default=None,
        help="可选的表格四角校准 JSON（按原图 SHA-256 匹配）",
    )
    args = parser.parse_args()

    sources = _discover_images(args.source_dir, args.images)
    reference_width = 1200
    table_quads = None
    if args.calibrations is not None:
        reference_width, table_quads = load_calibrations(
            args.calibrations
        )
    manifest = import_training_images(
        sources,
        args.output_dir,
        dataset_name=args.dataset_name,
        run_ocr=not args.no_ocr,
        default_year=args.year,
        table_quads=table_quads,
        calibration_reference_width=reference_width,
        layout=args.layout,
    )
    totals = manifest["totals"]
    print(
        f"已导入 {totals['images']} 张图片，检测 {totals['grid_cells']} 格，"
        f"导出 {totals['exported_cells']} 个非空单格预标注。"
    )
    print(f"输出目录：{args.output_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
