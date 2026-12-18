from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Sequence

import cv2
import numpy as np

from modules.image_process import crop_box, four_point_transform, write_image


@dataclass
class DetectedCell:
    cell_id: str
    row: int
    col: int
    row_span: int
    col_span: int
    box: tuple[int, int, int, int]

    @property
    def x1(self) -> int:
        return self.box[0]

    @property
    def y1(self) -> int:
        return self.box[1]

    @property
    def x2(self) -> int:
        return self.box[2]

    @property
    def y2(self) -> int:
        return self.box[3]

    @property
    def x(self) -> int:
        return self.x1

    @property
    def y(self) -> int:
        return self.y1

    @property
    def width(self) -> int:
        return self.x2 - self.x1

    @property
    def height(self) -> int:
        return self.y2 - self.y1

    @property
    def coordinates(self) -> list[int]:
        return [int(self.box[0]), int(self.box[1]), int(self.box[2]), int(self.box[3])]

    def to_dict(self) -> dict[str, Any]:
        return {
            "cell_id": self.cell_id,
            "row": self.row,
            "col": self.col,
            "row_span": self.row_span,
            "col_span": self.col_span,
            "x": self.x,
            "y": self.y,
            "width": self.width,
            "height": self.height,
            "box": self.coordinates,
            "coordinates": self.coordinates,
        }


@dataclass
class TableDetection:
    success: bool
    cells: list[DetectedCell] = field(default_factory=list)
    x_lines: list[int] = field(default_factory=list)
    y_lines: list[int] = field(default_factory=list)
    table_box: tuple[int, int, int, int] | None = None
    reason: str | None = None
    method: str | None = None
    overlay: np.ndarray | None = None


@dataclass(frozen=True)
class GridLineModel:
    """Axis-aligned in the rectified image: x=s*y+b or y=s*x+b."""

    slope: float
    intercept: float

    def coordinate(self, axis_value: float) -> float:
        return self.slope * axis_value + self.intercept


@dataclass(frozen=True)
class GridLineTrace:
    """Sampled trajectory of one hand-drawn grid line.

    For horizontal lines the progress axis is x and the values are y. For
    vertical lines the progress axis is y and the values are x.
    """

    start: float
    step: float
    values: tuple[float, ...]

    def coordinate(self, axis_value: float) -> float:
        if not self.values:
            return 0.0
        if len(self.values) == 1:
            return float(self.values[0])
        position = (float(axis_value) - self.start) / max(self.step, 1e-6)
        last_index = len(self.values) - 1
        if position <= 0.0:
            first, second = self.values[0], self.values[1]
            return float(first + (second - first) * position)
        if position >= last_index:
            previous, last = self.values[-2], self.values[-1]
            return float(last + (last - previous) * (position - last_index))
        lower = int(math.floor(position))
        upper = min(last_index, lower + 1)
        weight = position - lower
        return float(
            self.values[lower] * (1.0 - weight) + self.values[upper] * weight
        )

    def positions(self) -> np.ndarray:
        return self.start + self.step * np.arange(
            len(self.values), dtype=float
        )


@dataclass(frozen=True)
class RectifiedGrid:
    x_models: tuple[GridLineModel, ...]
    y_models: tuple[GridLineModel, ...]
    table_box: tuple[int, int, int, int]
    image_width: int
    image_height: int
    x_traces: tuple[GridLineTrace, ...] | None = None
    y_traces: tuple[GridLineTrace, ...] | None = None

    @property
    def columns(self) -> int:
        return max(0, len(self._x_extent()) - 1)

    @property
    def rows(self) -> int:
        return max(0, len(self._y_extent()) - 1)

    def _x_extent(self) -> tuple:
        return self.x_traces if self.x_traces else self.x_models

    def _y_extent(self) -> tuple:
        return self.y_traces if self.y_traces else self.y_models

    @property
    def x_lines(self) -> list[int]:
        middle_y = self.image_height / 2.0
        return [
            int(round(item.coordinate(middle_y)))
            for item in self._x_extent()
        ]

    @property
    def y_lines(self) -> list[int]:
        middle_x = self.image_width / 2.0
        return [
            int(round(item.coordinate(middle_x)))
            for item in self._y_extent()
        ]


@dataclass(frozen=True)
class GridCell:
    cell_id: str
    row: int
    col: int
    corners: tuple[
        tuple[float, float],
        tuple[float, float],
        tuple[float, float],
        tuple[float, float],
    ]
    box: tuple[int, int, int, int]

    @property
    def x1(self) -> int:
        return self.box[0]

    @property
    def y1(self) -> int:
        return self.box[1]

    @property
    def x2(self) -> int:
        return self.box[2]

    @property
    def y2(self) -> int:
        return self.box[3]

    @property
    def coordinates(self) -> list[int]:
        return list(self.box)


def _cluster_values(values: list[tuple[float, float]], tolerance: float) -> list[int]:
    if not values:
        return []
    ordered = sorted(values, key=lambda item: item[0])
    clusters: list[list[tuple[float, float]]] = [[ordered[0]]]
    for value, weight in ordered[1:]:
        current = clusters[-1]
        mean = sum(v for v, _ in current) / len(current)
        if abs(value - mean) <= tolerance:
            current.append((value, weight))
        else:
            clusters.append([(value, weight)])
    result: list[int] = []
    for cluster in clusters:
        weight_sum = sum(weight for _, weight in cluster)
        if weight_sum <= 0:
            continue
        center = sum(value * weight for value, weight in cluster) / weight_sum
        result.append(int(round(center)))
    return result


def _extract_lines(
    horizontal_mask: np.ndarray,
    vertical_mask: np.ndarray,
    table_w: int,
    table_h: int,
) -> tuple[list[int], list[int]]:
    tolerance = max(8.0, 0.015 * max(table_w, table_h))

    count, _, stats, _ = cv2.connectedComponentsWithStats(horizontal_mask, connectivity=8)
    horizontal_values: list[tuple[float, float]] = []
    for index in range(1, count):
        x, y, width, height, area = [int(value) for value in stats[index]]
        if width < max(20, table_w * 0.18):
            continue
        if height > max(24, table_h * 0.08):
            continue
        if width < height * 2.5:
            continue
        horizontal_values.append((y + height / 2.0, float(width)))

    count, _, stats, _ = cv2.connectedComponentsWithStats(vertical_mask, connectivity=8)
    vertical_values: list[tuple[float, float]] = []
    for index in range(1, count):
        x, y, width, height, area = [int(value) for value in stats[index]]
        if height < max(20, table_h * 0.18):
            continue
        if width > max(24, table_w * 0.08):
            continue
        if height < width * 2.5:
            continue
        vertical_values.append((x + width / 2.0, float(height)))

    y_lines = _cluster_values(horizontal_values, tolerance)
    x_lines = _cluster_values(vertical_values, tolerance)

    if not y_lines:
        y_lines = [0, table_h - 1]
    elif len(y_lines) == 1:
        y_lines = [0, table_h - 1]

    if not x_lines:
        x_lines = [0, table_w - 1]
    elif len(x_lines) == 1:
        x_lines = [0, table_w - 1]
    return sorted(set(x_lines)), sorted(set(y_lines))


def _nearest_line_index(lines: list[int], coordinate: int) -> int:
    return min(range(len(lines)), key=lambda index: abs(lines[index] - coordinate))


def _attempt_detection(
    image_bgr: np.ndarray,
    gray: np.ndarray,
    binary: np.ndarray,
    method: str,
) -> TableDetection:
    image_h, image_w = gray.shape[:2]
    horizontal_kernel = cv2.getStructuringElement(
        cv2.MORPH_RECT, (max(25, image_w // 35), 1)
    )
    vertical_kernel = cv2.getStructuringElement(
        cv2.MORPH_RECT, (1, max(25, image_h // 35))
    )
    horizontal = cv2.morphologyEx(binary, cv2.MORPH_OPEN, horizontal_kernel)
    vertical = cv2.morphologyEx(binary, cv2.MORPH_OPEN, vertical_kernel)
    horizontal = cv2.morphologyEx(
        horizontal,
        cv2.MORPH_CLOSE,
        cv2.getStructuringElement(cv2.MORPH_RECT, (max(9, image_w // 100), 1)),
    )
    vertical = cv2.morphologyEx(
        vertical,
        cv2.MORPH_CLOSE,
        cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(9, image_h // 100))),
    )

    grid = cv2.bitwise_or(horizontal, vertical)
    grid = cv2.dilate(grid, np.ones((3, 3), np.uint8), iterations=1)

    count, labels, stats, _ = cv2.connectedComponentsWithStats(grid, connectivity=8)
    best_label = -1
    best_score = 0.0
    for index in range(1, count):
        x, y, width, height, area = [int(value) for value in stats[index]]
        if width < image_w * 0.18 or height < image_h * 0.12:
            continue
        score = float(width) * float(height)
        if score > best_score:
            best_score = score
            best_label = index
    if best_label < 0:
        return TableDetection(
            success=False,
            reason="未检测到表格网格（找不到横竖线组成的表格区域）",
            method=method,
        )

    x, y, width, height, _ = [int(value) for value in stats[best_label]]
    table_box = (x, y, x + width, y + height)
    if width < 80 or height < 60:
        return TableDetection(
            success=False,
            reason="检测到的表格区域过小",
            method=method,
        )

    table_horizontal = horizontal[y : y + height, x : x + width]
    table_vertical = vertical[y : y + height, x : x + width]

    local_x, local_y = _extract_lines(table_horizontal, table_vertical, width, height)

    local_x = sorted(set(local_x))
    local_y = sorted(set(local_y))
    if len(local_x) < 2 or len(local_y) < 2:
        return TableDetection(
            success=False,
            reason="表格线不足（至少需要两条横线和两条竖线）",
            method=method,
        )

    table_grid = grid[y : y + height, x : x + width]
    free = (255 - table_grid).astype(np.uint8)
    comp_count, _, comp_stats, _ = cv2.connectedComponentsWithStats(free, connectivity=4)
    min_area = max(60.0, width * height * 0.00015)
    cells: list[DetectedCell] = []
    used_ids: set[str] = set()

    for index in range(1, comp_count):
        cx, cy, cw, ch, area = [int(value) for value in comp_stats[index]]
        if cw < 12 or ch < 12 or area < min_area:
            continue
        if float(area) / float(max(1, cw * ch)) < 0.45:
            continue
        local_y1, local_y2 = cy, cy + ch
        local_x1, local_x2 = cx, cx + cw
        row_start = _nearest_line_index(local_y, local_y1)
        row_end = _nearest_line_index(local_y, local_y2)
        col_start = _nearest_line_index(local_x, local_x1)
        col_end = _nearest_line_index(local_x, local_x2)

        if row_end <= row_start:
            row_end = min(len(local_y) - 1, row_start + 1)
        if col_end <= col_start:
            col_end = min(len(local_x) - 1, col_start + 1)
        if row_end == row_start or col_end == col_start:
            continue

        global_x1 = max(x, min(x + width, x + local_x[col_start]))
        global_y1 = max(y, min(y + height, y + local_y[row_start]))
        global_x2 = max(global_x1, min(x + width, x + local_x[col_end]))
        global_y2 = max(global_y1, min(y + height, y + local_y[row_end]))
        if global_x2 - global_x1 < 12 or global_y2 - global_y1 < 12:
            continue

        base_id = f"r{row_start:02d}c{col_start:02d}"
        cell_id = base_id
        suffix = 2
        while cell_id in used_ids:
            cell_id = f"{base_id}_{suffix}"
            suffix += 1
        used_ids.add(cell_id)
        cells.append(
            DetectedCell(
                cell_id=cell_id,
                row=row_start,
                col=col_start,
                row_span=row_end - row_start,
                col_span=col_end - col_start,
                box=(global_x1, global_y1, global_x2, global_y2),
            )
        )

    if not cells:
        return TableDetection(
            success=False,
            reason="检测到表格线，但未能切出有效单元格",
            method=method,
            table_box=table_box,
        )

    cells.sort(key=lambda cell: (cell.row, cell.col, cell.y1, cell.x1))
    global_x_lines = [x + value for value in local_x]
    global_y_lines = [y + value for value in local_y]
    detection = TableDetection(
        success=True,
        cells=cells,
        x_lines=global_x_lines,
        y_lines=global_y_lines,
        table_box=table_box,
        method=method,
    )
    detection.overlay = draw_table_overlay(image_bgr, detection)
    return detection


def _threshold_variants(gray: np.ndarray) -> list[tuple[str, np.ndarray]]:
    variants: list[tuple[str, np.ndarray]] = []
    adaptive = cv2.adaptiveThreshold(
        gray,
        255,
        cv2.ADAPTIVE_THRESH_MEAN_C,
        cv2.THRESH_BINARY_INV,
        31,
        15,
    )
    variants.append(("adaptive-31-15", adaptive))
    _, otsu = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    variants.append(("otsu", otsu))
    adaptive_soft = cv2.adaptiveThreshold(
        gray,
        255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY_INV,
        41,
        11,
    )
    variants.append(("gaussian-41-11", adaptive_soft))
    return variants


def detect_table(image: np.ndarray) -> TableDetection:
    if image is None or image.size == 0:
        return TableDetection(success=False, reason="图片为空，无法检测表格")
    image_bgr = image if image.ndim == 3 else cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY)

    best: TableDetection | None = None
    for method, binary in _threshold_variants(gray):
        detection = _attempt_detection(image_bgr, gray, binary, method)
        if detection.success:
            if best is None or len(detection.cells) > len(best.cells):
                best = detection
    if best is not None:
        return best
    return TableDetection(
        success=False,
        reason="未检测到清晰的表格网格，请人工核对原图或补录",
        method="none",
    )


def crop_cell_image(image: np.ndarray, cell: DetectedCell) -> np.ndarray:
    height, width = image.shape[:2]
    box_width = cell.x2 - cell.x1
    box_height = cell.y2 - cell.y1
    inset = max(2, min(6, int(round(min(box_width, box_height) * 0.04))))
    inner = (
        min(cell.x2 - 1, cell.x1 + inset),
        min(cell.y2 - 1, cell.y1 + inset),
        max(cell.x1 + 1, cell.x2 - inset),
        max(cell.y1 + 1, cell.y2 - inset),
    )
    if inner[2] - inner[0] < 4 or inner[3] - inner[1] < 4:
        inner = cell.box
    return crop_box(image, inner)


def save_cell_crops(
    image: np.ndarray,
    detection: TableDetection,
    processed_dir: Path,
    image_id: int,
) -> dict[str, Path]:
    target_dir = processed_dir / "cells"
    target_dir.mkdir(parents=True, exist_ok=True)
    paths: dict[str, Path] = {}
    for cell in detection.cells:
        crop = crop_cell_image(image, cell)
        path = target_dir / f"image_{image_id}_{cell.cell_id}.png"
        write_image(path, crop)
        paths[cell.cell_id] = path
    return paths


TABLE_BOUNDARY_COLOR = (0, 150, 235)
GRID_LINE_COLOR = (120, 190, 120)
CELL_BOUNDARY_COLOR = (65, 145, 65)
SELECTED_CELL_COLOR = (0, 150, 235)
EMPTY_CELL_COLOR = (185, 185, 185)
CELL_LABEL_COLOR = (40, 40, 40)


def _as_bgr(image: np.ndarray) -> np.ndarray:
    if image.ndim == 2:
        return cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    return image.copy()


def _detection_table_box(
    overlay: np.ndarray,
    detection: TableDetection,
) -> tuple[int, int, int, int]:
    height, width = overlay.shape[:2]
    if detection.table_box is not None:
        x1, y1, x2, y2 = [int(value) for value in detection.table_box]
    elif detection.cells:
        x1 = min(cell.x1 for cell in detection.cells)
        y1 = min(cell.y1 for cell in detection.cells)
        x2 = max(cell.x2 for cell in detection.cells)
        y2 = max(cell.y2 for cell in detection.cells)
    else:
        x1, y1, x2, y2 = 0, 0, width - 1, height - 1
    x1 = max(0, min(width - 1, x1))
    y1 = max(0, min(height - 1, y1))
    x2 = max(x1 + 1, min(width - 1, x2))
    y2 = max(y1 + 1, min(height - 1, y2))
    if x2 <= x1:
        x2 = min(width - 1, x1 + 1)
    if y2 <= y1:
        y2 = min(height - 1, y1 + 1)
    return x1, y1, x2, y2


def _draw_boundary_rect(
    overlay: np.ndarray,
    x1: int,
    y1: int,
    x2: int,
    y2: int,
    color: tuple[int, int, int],
    thickness: int,
) -> None:
    inset = 1 if thickness >= 2 else 0
    if x2 - x1 <= inset * 2 or y2 - y1 <= inset * 2:
        inset = 0
    cv2.rectangle(
        overlay,
        (x1 + inset, y1 + inset),
        (x2 - inset, y2 - inset),
        color,
        thickness,
        cv2.LINE_8,
    )


def draw_table_boundary_overlay(
    image: np.ndarray,
    detection: TableDetection,
) -> np.ndarray:
    """Draw only the table boundary and clipped grid lines (stage B)."""

    overlay = _as_bgr(image)
    x1, y1, x2, y2 = _detection_table_box(overlay, detection)
    for value in detection.x_lines:
        x = int(round(value))
        if x1 <= x <= x2:
            cv2.line(overlay, (x, y1), (x, y2), GRID_LINE_COLOR, 1, cv2.LINE_8)
    for value in detection.y_lines:
        y = int(round(value))
        if y1 <= y <= y2:
            cv2.line(overlay, (x1, y), (x2, y), GRID_LINE_COLOR, 1, cv2.LINE_8)
    _draw_boundary_rect(
        overlay,
        x1,
        y1,
        x2,
        y2,
        TABLE_BOUNDARY_COLOR,
        2,
    )
    return overlay


def draw_cell_boundary_overlay(
    image: np.ndarray,
    detection: TableDetection,
    *,
    show_cell_ids: bool = False,
    selected_cell_id: str | None = None,
    empty_cell_ids: set[str] | None = None,
) -> np.ndarray:
    """Draw one thin outline per cell, clipped to the table boundary.

    No filled boxes and no OCR text boxes are drawn; cell ids are only added
    when explicitly requested by the inspection page.
    """

    overlay = draw_table_boundary_overlay(image, detection)
    x1, y1, x2, y2 = _detection_table_box(overlay, detection)
    empty_ids = set(empty_cell_ids or ())
    for cell in detection.cells:
        bx1 = max(x1, min(x2, int(cell.x1)))
        by1 = max(y1, min(y2, int(cell.y1)))
        bx2 = max(x1, min(x2, int(cell.x2)))
        by2 = max(y1, min(y2, int(cell.y2)))
        if bx2 <= bx1 or by2 <= by1:
            continue
        if cell.cell_id == selected_cell_id:
            color, thickness = SELECTED_CELL_COLOR, 2
        elif cell.cell_id in empty_ids:
            color, thickness = EMPTY_CELL_COLOR, 1
        else:
            color, thickness = CELL_BOUNDARY_COLOR, 1
        _draw_boundary_rect(
            overlay,
            bx1,
            by1,
            bx2,
            by2,
            color,
            thickness,
        )
        if show_cell_ids:
            cv2.putText(
                overlay,
                cell.cell_id,
                (bx1 + 3, min(by2 - 3, by1 + 14)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.38,
                CELL_LABEL_COLOR,
                1,
                cv2.LINE_AA,
            )
    return overlay


def draw_table_overlay(image: np.ndarray, detection: TableDetection) -> np.ndarray:
    """Default overlay for the formal review pages: thin cell boundaries only."""

    return draw_cell_boundary_overlay(image, detection, show_cell_ids=False)


def _oriented_long_line_mask(
    gray: np.ndarray,
    *,
    vertical_axis: bool,
) -> np.ndarray:
    """Extract long grid lines while tolerating residual tilt and bends.

    Hand-drawn tables rarely stay axis-aligned after perspective correction.
    A single horizontal opening would drop the sloped lines, so each candidate
    slope shears the binary image, applies a long horizontal opening and
    shears the result back. The union keeps every long line regardless of its
    local slope.
    """

    work = (
        cv2.rotate(gray, cv2.ROTATE_90_CLOCKWISE)
        if vertical_axis
        else gray
    )
    height, width = work.shape[:2]
    blurred = cv2.GaussianBlur(work, (3, 3), 0)
    binary = cv2.adaptiveThreshold(
        blurred,
        255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY_INV,
        41,
        13,
    )
    kernel_length = max(40, int(width * 0.045))
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (kernel_length, 1))
    accumulator = np.zeros_like(binary)
    for raw_slope in np.arange(-0.24, 0.2401, 0.007):
        slope = float(raw_slope)
        if abs(slope) < 1e-6:
            opened = cv2.morphologyEx(binary, cv2.MORPH_OPEN, kernel)
        else:
            sheared = cv2.warpAffine(
                binary,
                np.float32([[1.0, 0.0, 0.0], [slope, 1.0, 0.0]]),
                (width, height),
                flags=cv2.INTER_NEAREST,
                borderValue=0,
            )
            opened = cv2.morphologyEx(sheared, cv2.MORPH_OPEN, kernel)
            if not np.any(opened):
                continue
            opened = cv2.warpAffine(
                opened,
                np.float32([[1.0, 0.0, 0.0], [-slope, 1.0, 0.0]]),
                (width, height),
                flags=cv2.INTER_NEAREST,
                borderValue=0,
            )
        accumulator = cv2.bitwise_or(accumulator, opened)
    if vertical_axis:
        accumulator = cv2.rotate(accumulator, cv2.ROTATE_90_COUNTERCLOCKWISE)
    return accumulator


def _runs_along_vector(vector: np.ndarray, *, max_gap: int = 2) -> list[float]:
    indices = np.flatnonzero(vector)
    if indices.size == 0:
        return []
    centers: list[float] = []
    start = previous = int(indices[0])
    for raw in indices[1:]:
        current = int(raw)
        if current - previous <= max_gap + 1:
            previous = current
            continue
        centers.append((start + previous) / 2.0)
        start = previous = current
    centers.append((start + previous) / 2.0)
    return centers


def _predict_trace_value(
    entry: dict[str, np.ndarray],
    positions: np.ndarray,
    next_index: int,
    direction: int,
) -> float:
    known = np.flatnonzero(entry["observed"])
    values = entry["values"]
    if known.size >= 4:
        last = int(known[-1] if direction == 1 else known[0])
        earlier = int(known[-4] if direction == 1 else known[3])
        slope = (values[last] - values[earlier]) / (
            positions[last] - positions[earlier]
        )
        return float(
            values[last] + slope * (positions[next_index] - positions[last])
        )
    anchor = int(known[-1] if direction == 1 else known[0])
    return float(values[anchor])


def _track_line_traces(
    mask: np.ndarray,
    *,
    vertical_axis: bool,
    step: int = 4,
    tolerance: float = 16.0,
    min_coverage: float = 0.25,
) -> list[tuple[GridLineTrace, float, float]]:
    work = mask.T if vertical_axis else mask
    cross_extent, progress_extent = work.shape
    positions = np.arange(0, progress_extent, step)
    if positions.size < 2:
        return []
    sections = [
        _runs_along_vector(work[:, int(position)].astype(bool))
        for position in positions
    ]
    counts = np.asarray([len(section) for section in sections])
    lower = int(positions.size * 0.08)
    upper = max(lower + 1, int(positions.size * 0.92))
    window = counts[lower:upper]
    if window.size == 0 or int(window.max()) < 2:
        return []
    initial_index = lower + int(np.argmax(window))
    history: list[dict[str, np.ndarray]] = []
    for center in sections[initial_index]:
        history.append(
            {
                "values": np.full(positions.size, np.nan, dtype=float),
                "observed": np.zeros(positions.size, dtype=bool),
            }
        )
        history[-1]["values"][initial_index] = center
        history[-1]["observed"][initial_index] = True

    for direction in (1, -1):
        index = initial_index
        while 0 <= index + direction < positions.size:
            next_index = index + direction
            runs = sections[next_index]
            used: set[int] = set()
            predictions = [
                _predict_trace_value(entry, positions, next_index, direction)
                for entry in history
            ]
            for entry, prediction in zip(history, predictions):
                best_index = -1
                best_distance = tolerance
                for run_index, center in enumerate(runs):
                    if run_index in used:
                        continue
                    distance = abs(center - prediction)
                    if distance < best_distance:
                        best_index = run_index
                        best_distance = distance
                if best_index >= 0:
                    used.add(best_index)
                    entry["values"][next_index] = runs[best_index]
                    entry["observed"][next_index] = True
            for entry, prediction in zip(history, predictions):
                if np.isnan(entry["values"][next_index]):
                    entry["values"][next_index] = prediction
            index = next_index

    results: list[tuple[GridLineTrace, float, float]] = []
    for entry in history:
        observed = entry["observed"]
        coverage = float(observed.mean())
        if coverage < min_coverage:
            continue
        known = np.flatnonzero(observed)
        values = entry["values"]
        xs = positions.astype(float)
        filled = np.interp(xs, xs[known], values[known])
        if known[0] > 0:
            first = int(known[0])
            later = int(known[min(known.size - 1, 6)])
            slope = (values[later] - values[first]) / max(
                1.0, xs[later] - xs[first]
            )
            filled[:first] = values[first] + slope * (xs[:first] - xs[first])
        if known[-1] < xs.size - 1:
            last = int(known[-1])
            earlier = int(known[max(0, known.size - 7)])
            slope = (values[last] - values[earlier]) / max(
                1.0, xs[last] - xs[earlier]
            )
            filled[last:] = values[last] + slope * (xs[last:] - xs[last])
        filled = np.clip(filled, 0.0, float(cross_extent - 1))
        roughness = (
            float(np.median(np.abs(np.diff(filled, n=2))))
            if filled.size >= 3
            else 0.0
        )
        trace = GridLineTrace(
            start=float(positions[0]),
            step=float(step),
            values=tuple(float(value) for value in filled),
        )
        results.append((trace, coverage, roughness))
    results.sort(key=lambda item: float(np.median(np.asarray(item[0].values))))
    return results


def _mean_trace_distance(first: GridLineTrace, second: GridLineTrace) -> float:
    count = min(len(first.values), len(second.values))
    if count == 0:
        return float("inf")
    left = np.asarray(first.values[:count], dtype=float)
    right = np.asarray(second.values[:count], dtype=float)
    return float(np.median(np.abs(left - right)))


def _select_grid_traces(
    tracked: Sequence[tuple[GridLineTrace, float, float]],
    *,
    vertical_axis: bool,
    cross_extent: int,
) -> list[GridLineTrace]:
    minimum_coverage = 0.50 if vertical_axis else 0.30
    candidates = [item for item in tracked if item[1] >= minimum_coverage]
    if len(candidates) < 2:
        return []
    duplicate_distance = max(20.0, cross_extent * 0.0145)
    groups: list[list[tuple[GridLineTrace, float, float]]] = []
    for candidate in candidates:
        if (
            groups
            and _mean_trace_distance(candidate[0], groups[-1][0][0])
            <= duplicate_distance
        ):
            groups[-1].append(candidate)
            continue
        groups.append([candidate])
    if len(groups) < 2:
        return []
    medians = [
        float(np.median(np.asarray(group[0][0].values)))
        for group in groups
    ]
    selected: list[GridLineTrace] = []
    for index, group in enumerate(groups):
        if len(group) == 1:
            selected.append(group[0][0])
            continue
        expected: float | None = None
        if 0 < index < len(groups) - 1:
            expected = (medians[index - 1] + medians[index + 1]) / 2.0
        if expected is not None:
            chosen = min(
                group,
                key=lambda item: abs(
                    float(np.median(np.asarray(item[0].values))) - expected
                ),
            )
        else:
            chosen = max(group, key=lambda item: (item[1], -item[2]))
        selected.append(chosen[0])
    return selected


def _fit_line_model(trace: GridLineTrace) -> GridLineModel:
    values = np.asarray(trace.values, dtype=float)
    if values.size < 2:
        return GridLineModel(
            slope=0.0,
            intercept=float(values[0]) if values.size else 0.0,
        )
    slope, intercept = np.polyfit(trace.positions(), values, 1)
    return GridLineModel(slope=float(slope), intercept=float(intercept))


def detect_rectified_grid(
    image: np.ndarray,
    table_box: tuple[int, int, int, int],
) -> RectifiedGrid | None:
    """Detect a handwritten table grid after coarse perspective correction."""

    if image is None or image.size == 0:
        return None
    rectified = image if image.ndim == 3 else cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    height, width = rectified.shape[:2]
    left, top, right, bottom = [int(value) for value in table_box]
    left = max(0, min(width - 1, left))
    right = max(left + 1, min(width - 1, right))
    top = max(0, min(height - 1, top))
    bottom = max(top + 1, min(height - 1, bottom))
    table_width = right - left
    table_height = bottom - top
    if table_width < 80 or table_height < 80:
        return None

    gray = cv2.cvtColor(rectified, cv2.COLOR_BGR2GRAY)
    horizontal_mask = _oriented_long_line_mask(gray, vertical_axis=False)
    vertical_mask = _oriented_long_line_mask(gray, vertical_axis=True)
    horizontal_tracked = _track_line_traces(
        horizontal_mask, vertical_axis=False
    )
    vertical_tracked = _track_line_traces(
        vertical_mask, vertical_axis=True
    )
    y_traces = _select_grid_traces(
        horizontal_tracked,
        vertical_axis=False,
        cross_extent=height,
    )
    x_traces = _select_grid_traces(
        vertical_tracked,
        vertical_axis=True,
        cross_extent=width,
    )
    if len(x_traces) < 2 or len(y_traces) < 2:
        return None
    return RectifiedGrid(
        x_models=tuple(_fit_line_model(trace) for trace in x_traces),
        y_models=tuple(_fit_line_model(trace) for trace in y_traces),
        table_box=(left, top, right, bottom),
        image_width=width,
        image_height=height,
        x_traces=tuple(x_traces),
        y_traces=tuple(y_traces),
    )


def _intersect_grid_lines(
    vertical: GridLineModel,
    horizontal: GridLineModel,
) -> tuple[float, float]:
    denominator = 1.0 - vertical.slope * horizontal.slope
    if abs(denominator) < 1e-7:
        return (
            vertical.intercept,
            horizontal.intercept,
        )
    x_value = (
        vertical.slope * horizontal.intercept + vertical.intercept
    ) / denominator
    y_value = horizontal.slope * x_value + horizontal.intercept
    return float(x_value), float(y_value)


def _trace_cell_corners(
    grid: RectifiedGrid,
    row: int,
    col: int,
    *,
    outer_padding: int,
) -> tuple[
    tuple[float, float],
    tuple[float, float],
    tuple[float, float],
    tuple[float, float],
]:
    x_traces = grid.x_traces or ()
    y_traces = grid.y_traces or ()
    middle_x = grid.image_width / 2.0
    middle_y = grid.image_height / 2.0

    def x_at(index: int, y_value: float) -> float:
        value = x_traces[index].coordinate(y_value)
        if index == 0:
            return value - outer_padding
        if index == len(x_traces) - 1:
            return value + outer_padding
        return value

    def y_at(index: int, x_value: float) -> float:
        value = y_traces[index].coordinate(x_value)
        if index == 0:
            return value - outer_padding
        if index == len(y_traces) - 1:
            return value + outer_padding
        return value

    center_y = (
        grid.y_models[row].coordinate(middle_x)
        + grid.y_models[row + 1].coordinate(middle_x)
    ) / 2.0
    left_x = x_at(col, center_y)
    right_x = x_at(col + 1, center_y)
    center_x = (left_x + right_x) / 2.0

    top_left_y = y_at(row, left_x)
    top_right_y = y_at(row, right_x)
    bottom_left_y = y_at(row + 1, left_x)
    bottom_right_y = y_at(row + 1, right_x)

    top_left = (x_at(col, top_left_y), top_left_y)
    top_right = (x_at(col + 1, top_right_y), top_right_y)
    bottom_right = (x_at(col + 1, bottom_right_y), bottom_right_y)
    bottom_left = (x_at(col, bottom_left_y), bottom_left_y)
    return top_left, top_right, bottom_right, bottom_left


def build_grid_cells(grid: RectifiedGrid) -> list[GridCell]:
    outer_padding = max(
        12,
        int(round(min(grid.image_width, grid.image_height) * 0.03)),
    )
    use_traces = bool(grid.x_traces and grid.y_traces)
    x_crop_models: tuple[GridLineModel, ...] = ()
    y_crop_models: tuple[GridLineModel, ...] = ()
    if use_traces:
        row_count = len(grid.y_traces or ()) - 1
        col_count = len(grid.x_traces or ()) - 1
    else:
        left_outer = grid.x_models[0]
        right_outer = grid.x_models[-1]
        top_outer = grid.y_models[0]
        bottom_outer = grid.y_models[-1]
        x_crop_models = (
            GridLineModel(
                slope=left_outer.slope,
                intercept=left_outer.intercept - outer_padding,
            ),
            *grid.x_models[1:-1],
            GridLineModel(
                slope=right_outer.slope,
                intercept=right_outer.intercept + outer_padding,
            ),
        )
        y_crop_models = (
            GridLineModel(
                slope=top_outer.slope,
                intercept=top_outer.intercept - outer_padding,
            ),
            *grid.y_models[1:-1],
            GridLineModel(
                slope=bottom_outer.slope,
                intercept=bottom_outer.intercept + outer_padding,
            ),
        )
        row_count = len(y_crop_models) - 1
        col_count = len(x_crop_models) - 1
    cells: list[GridCell] = []
    for row in range(row_count):
        for col in range(col_count):
            if use_traces:
                corners = _trace_cell_corners(
                    grid,
                    row,
                    col,
                    outer_padding=outer_padding,
                )
            else:
                left_model = x_crop_models[col]
                right_model = x_crop_models[col + 1]
                top_model = y_crop_models[row]
                bottom_model = y_crop_models[row + 1]
                corners = (
                    _intersect_grid_lines(left_model, top_model),
                    _intersect_grid_lines(right_model, top_model),
                    _intersect_grid_lines(right_model, bottom_model),
                    _intersect_grid_lines(left_model, bottom_model),
                )
            top_left, top_right, bottom_right, bottom_left = corners
            xs = [point[0] for point in corners]
            ys = [point[1] for point in corners]
            x1 = max(0, min(grid.image_width, int(math.floor(min(xs)))))
            y1 = max(0, min(grid.image_height, int(math.floor(min(ys)))))
            x2 = max(x1, min(grid.image_width, int(math.ceil(max(xs)))))
            y2 = max(y1, min(grid.image_height, int(math.ceil(max(ys)))))
            if x2 - x1 < 8 or y2 - y1 < 8:
                continue
            cells.append(
                GridCell(
                    cell_id=f"r{row:02d}c{col:02d}",
                    row=row,
                    col=col,
                    corners=(top_left, top_right, bottom_right, bottom_left),
                    box=(x1, y1, x2, y2),
                )
            )
    return cells


def _trace_polyline(
    trace: GridLineTrace,
    *,
    limit: int,
    vertical_axis: bool,
) -> np.ndarray:
    max_progress = max(0, int(limit) - 1)
    step = max(1, int(round(trace.step)))
    positions = list(range(0, max_progress + 1, step))
    if not positions or positions[-1] != max_progress:
        positions.append(max_progress)
    if vertical_axis:
        points = [
            (trace.coordinate(float(position)), float(position))
            for position in positions
        ]
    else:
        points = [
            (float(position), trace.coordinate(float(position)))
            for position in positions
        ]
    return np.asarray(points, dtype=np.float32)


def erase_grid_lines(
    image: np.ndarray,
    grid: RectifiedGrid,
    *,
    thickness: int | None = None,
) -> np.ndarray:
    cleaned = image.copy()
    height, width = cleaned.shape[:2]
    if thickness is None:
        thickness = max(
            5,
            min(15, int(round(min(width, height) * 0.0045))),
        )
    line_mask = np.zeros((height, width), dtype=np.uint8)
    if grid.x_traces and grid.y_traces:
        for trace in grid.x_traces:
            points = _trace_polyline(
                trace, limit=height, vertical_axis=True
            )
            cv2.polylines(
                line_mask,
                [points.astype(np.int32).reshape(-1, 1, 2)],
                False,
                255,
                thickness,
                cv2.LINE_8,
            )
        for trace in grid.y_traces:
            points = _trace_polyline(
                trace, limit=width, vertical_axis=False
            )
            cv2.polylines(
                line_mask,
                [points.astype(np.int32).reshape(-1, 1, 2)],
                False,
                255,
                thickness,
                cv2.LINE_8,
            )
    else:
        for model in grid.x_models:
            start = (int(round(model.coordinate(0))), 0)
            end = (int(round(model.coordinate(height - 1))), height - 1)
            cv2.line(line_mask, start, end, 255, thickness, cv2.LINE_8)
        for model in grid.y_models:
            start = (0, int(round(model.coordinate(0))))
            end = (width - 1, int(round(model.coordinate(width - 1))))
            cv2.line(line_mask, start, end, 255, thickness, cv2.LINE_8)
    if not np.any(line_mask):
        return cleaned
    return cv2.inpaint(cleaned, line_mask, 3, cv2.INPAINT_TELEA)


def _inset_corners(
    corners: Sequence[tuple[float, float]],
    inset_pixels: int,
) -> np.ndarray:
    points = np.asarray(corners, dtype=np.float32)
    top_left, top_right, bottom_right, bottom_left = points
    width = max(
        1.0,
        float(
            max(
                np.linalg.norm(top_right - top_left),
                np.linalg.norm(bottom_right - bottom_left),
            )
        ),
    )
    height = max(
        1.0,
        float(
            max(
                np.linalg.norm(bottom_left - top_left),
                np.linalg.norm(bottom_right - top_right),
            )
        ),
    )
    horizontal = min(0.08, max(0.0, float(inset_pixels)) / width)
    vertical = min(0.15, max(0.0, float(inset_pixels)) / height)
    top_start = top_left + (top_right - top_left) * horizontal
    top_end = top_right - (top_right - top_left) * horizontal
    bottom_start = bottom_left + (bottom_right - bottom_left) * horizontal
    bottom_end = bottom_right - (bottom_right - bottom_left) * horizontal
    return np.asarray(
        [
            top_start + (bottom_start - top_start) * vertical,
            top_end + (bottom_end - top_end) * vertical,
            bottom_end - (bottom_end - top_end) * vertical,
            bottom_start - (bottom_start - top_start) * vertical,
        ],
        dtype=np.float32,
    )


def crop_grid_cell(
    image: np.ndarray,
    cell: GridCell,
    *,
    inset_pixels: int = 7,
) -> np.ndarray:
    corners = _inset_corners(cell.corners, inset_pixels)
    x1 = max(0, min(image.shape[1] - 1, int(round(float(corners[:, 0].min())))))
    y1 = max(0, min(image.shape[0] - 1, int(round(float(corners[:, 1].min())))))
    x2 = max(x1 + 1, min(image.shape[1], int(round(float(corners[:, 0].max())))))
    y2 = max(y1 + 1, min(image.shape[0], int(round(float(corners[:, 1].max())))))
    if min(x2 - x1, y2 - y1) < 80:
        return crop_box(image, (x1, y1, x2, y2))
    return four_point_transform(image, corners)


def draw_rectified_grid_overlay(
    image: np.ndarray,
    grid: RectifiedGrid,
    cells: Sequence[GridCell] | None = None,
) -> np.ndarray:
    overlay = image.copy()
    height, width = overlay.shape[:2]
    line_thickness = max(2, round(min(width, height) * 0.0015))
    if grid.x_traces and grid.y_traces:
        for trace in grid.x_traces:
            points = _trace_polyline(
                trace, limit=height, vertical_axis=True
            )
            cv2.polylines(
                overlay,
                [points.astype(np.int32).reshape(-1, 1, 2)],
                False,
                (30, 170, 30),
                line_thickness,
                cv2.LINE_AA,
            )
        for trace in grid.y_traces:
            points = _trace_polyline(
                trace, limit=width, vertical_axis=False
            )
            cv2.polylines(
                overlay,
                [points.astype(np.int32).reshape(-1, 1, 2)],
                False,
                (30, 170, 30),
                line_thickness,
                cv2.LINE_AA,
            )
    else:
        for model in grid.x_models:
            cv2.line(
                overlay,
                (int(round(model.coordinate(0))), 0),
                (int(round(model.coordinate(height - 1))), height - 1),
                (30, 170, 30),
                line_thickness,
                cv2.LINE_AA,
            )
        for model in grid.y_models:
            cv2.line(
                overlay,
                (0, int(round(model.coordinate(0)))),
                (width - 1, int(round(model.coordinate(width - 1)))),
                (30, 170, 30),
                line_thickness,
                cv2.LINE_AA,
            )
    if cells is not None:
        for cell in cells:
            polygon = np.asarray(cell.corners, dtype=np.float32).reshape(-1, 1, 2)
            cv2.polylines(
                overlay,
                [polygon.astype(np.int32)],
                True,
                (210, 120, 20),
                max(1, round(min(width, height) * 0.001)),
                cv2.LINE_AA,
            )
    return overlay
