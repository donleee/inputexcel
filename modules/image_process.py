from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

import cv2
import numpy as np

from config import SUPPORTED_IMAGE_EXTENSIONS, Settings


@dataclass
class QualityAssessment:
    blur_score: float
    brightness: float
    width: int
    height: int
    warnings: list[str] = field(default_factory=list)


@dataclass
class PreprocessResult:
    image: np.ndarray
    original_image: np.ndarray
    processed_path: Path
    perspective_applied: bool
    skew_angle: float
    notes: list[str] = field(default_factory=list)
    quality: QualityAssessment | None = None


def read_image(path: Path | str) -> np.ndarray:
    file_path = Path(path)
    if not file_path.exists():
        raise FileNotFoundError(f"图片不存在：{file_path}")
    data = np.fromfile(str(file_path), dtype=np.uint8)
    image = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError(f"无法解码图片：{file_path}")
    return image


imread_unicode = read_image


def decode_image_bytes(data: bytes) -> np.ndarray:
    if not data:
        raise ValueError("图片内容为空")
    array = np.frombuffer(data, dtype=np.uint8)
    image = cv2.imdecode(array, cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("无法解码上传的图片内容")
    return image


def write_image(path: Path | str, image: np.ndarray) -> Path:
    file_path = Path(path)
    file_path.parent.mkdir(parents=True, exist_ok=True)
    suffix = file_path.suffix.lower() or ".png"
    if suffix not in {".png", ".jpg", ".jpeg"}:
        raise ValueError(f"不支持的图片输出格式：{suffix}")
    success, encoded = cv2.imencode(suffix, image)
    if not success:
        raise ValueError(f"无法编码并保存图片：{file_path}")
    encoded.tofile(str(file_path))
    return file_path


def compute_hash_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def compute_file_hash(path: Path | str) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_upload(
    filename: str,
    data: bytes,
    max_mb: int = 20,
) -> tuple[bool, str, np.ndarray | None]:
    suffix = Path(filename).suffix.lower()
    if suffix not in SUPPORTED_IMAGE_EXTENSIONS:
        return False, "仅支持 JPG、JPEG、PNG 图片", None
    if not data:
        return False, "文件内容为空", None
    max_bytes = max_mb * 1024 * 1024
    if len(data) > max_bytes:
        return False, f"文件超过大小限制（{max_mb} MB）", None
    try:
        image = decode_image_bytes(data)
    except ValueError as exc:
        return False, str(exc), None
    height, width = image.shape[:2]
    if width < 160 or height < 120:
        return False, "图片分辨率过低（至少 160×120）", None
    return True, "", image


def assess_image_quality(image: np.ndarray) -> QualityAssessment:
    if image is None or image.size == 0:
        raise ValueError("图片为空，无法评估质量")
    height, width = image.shape[:2]
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
    max_side = max(height, width)
    if max_side > 1400:
        scale = 1400 / max_side
        gray = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    blur_score = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    brightness = float(gray.mean())
    warnings: list[str] = []
    if blur_score < 45:
        warnings.append("图片较模糊，建议重新拍摄或逐条仔细核对")
    if brightness < 45:
        warnings.append("图片偏暗，可能影响识别")
    elif brightness > 246 and float(gray.std()) < 8:
        warnings.append("图片接近空白，请确认图片内容")
    if width < 600 or height < 400:
        warnings.append("图片分辨率偏低，建议使用更高分辨率原图")
    return QualityAssessment(
        blur_score=round(blur_score, 2),
        brightness=round(brightness, 2),
        width=width,
        height=height,
        warnings=warnings,
    )


def order_points(points: Iterable[Any]) -> np.ndarray:
    pts = np.asarray(list(points), dtype=np.float32).reshape(4, 2)
    ordered = np.zeros((4, 2), dtype=np.float32)
    sums = pts.sum(axis=1)
    diffs = np.diff(pts, axis=1).reshape(-1)
    ordered[0] = pts[np.argmin(sums)]
    ordered[2] = pts[np.argmax(sums)]
    ordered[1] = pts[np.argmin(diffs)]
    ordered[3] = pts[np.argmax(diffs)]
    return ordered


def detect_document_corners(image: np.ndarray) -> np.ndarray | None:
    if image is None or image.size == 0:
        return None
    height, width = image.shape[:2]
    max_side = max(height, width)
    scale = min(1.0, 1200.0 / max_side)
    if scale < 1.0:
        small = cv2.resize(
            image,
            (int(round(width * scale)), int(round(height * scale))),
            interpolation=cv2.INTER_AREA,
        )
    else:
        small = image.copy()
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY) if small.ndim == 3 else small
    gray = cv2.GaussianBlur(gray, (5, 5), 0)
    edges = cv2.Canny(gray, 40, 140)
    kernel = np.ones((5, 5), np.uint8)
    edges = cv2.dilate(edges, kernel, iterations=1)
    edges = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, kernel, iterations=2)

    contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None
    small_area = small.shape[0] * small.shape[1]
    contours = sorted(contours, key=cv2.contourArea, reverse=True)[:10]

    for contour in contours:
        area = cv2.contourArea(contour)
        if area < small_area * 0.18:
            continue
        perimeter = cv2.arcLength(contour, True)
        approx = cv2.approxPolyDP(contour, 0.022 * perimeter, True)
        if len(approx) != 4 or not cv2.isContourConvex(approx):
            continue
        corners = approx.reshape(4, 2).astype(np.float32) / scale
        corners = order_points(corners)
        top_width = np.linalg.norm(corners[1] - corners[0])
        bottom_width = np.linalg.norm(corners[2] - corners[3])
        left_height = np.linalg.norm(corners[3] - corners[0])
        right_height = np.linalg.norm(corners[2] - corners[1])
        if min(top_width, bottom_width) < width * 0.25:
            continue
        if min(left_height, right_height) < height * 0.25:
            continue
        return corners
    return None


def _fit_line_from_points(
    points: list[tuple[float, float]],
    weights: list[float] | None = None,
) -> np.ndarray | None:
    array = np.asarray(points, dtype=np.float64)
    if len(array) < 2:
        return None
    weight_array = (
        np.ones(len(array), dtype=np.float64)
        if weights is None
        else np.asarray(weights, dtype=np.float64)
    )
    mean = np.average(array, axis=0, weights=weight_array)
    centered = array - mean
    covariance = (centered * weight_array[:, None]).T @ centered
    values, vectors = np.linalg.eigh(covariance)
    direction = vectors[:, int(np.argmax(values))]
    normal = np.array([-direction[1], direction[0]], dtype=np.float64)
    offset = -float(np.dot(normal, mean))
    return np.array([normal[0], normal[1], offset], dtype=np.float64)


def _fit_x_of_y(
    points: list[tuple[float, float]],
    weights: list[float],
) -> tuple[float, float]:
    ys = np.asarray([point[1] for point in points], dtype=np.float64)
    xs = np.asarray([point[0] for point in points], dtype=np.float64)
    weight_array = np.asarray(weights, dtype=np.float64)
    mean_y = float(np.average(ys, weights=weight_array))
    mean_x = float(np.average(xs, weights=weight_array))
    denominator = float(np.sum(weight_array * (ys - mean_y) ** 2))
    slope = (
        float(np.sum(weight_array * (ys - mean_y) * (xs - mean_x)) / denominator)
        if denominator
        else 0.0
    )
    return slope, float(mean_x - slope * mean_y)


def _line_intersection(line_a: np.ndarray, line_b: np.ndarray) -> np.ndarray | None:
    point = np.cross(line_a, line_b)
    if abs(float(point[2])) < 1e-7:
        return None
    return point[:2] / point[2]


def _detect_grid_line_segments(
    gray: np.ndarray,
) -> tuple[list[tuple[float, float, float, float, float]], list[tuple[float, float, float, float, float, float]]]:
    height, width = gray.shape[:2]
    enhanced = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(
        cv2.GaussianBlur(gray, (3, 3), 0)
    )
    try:
        detector = cv2.createLineSegmentDetector(cv2.LSD_REFINE_STD)
        raw_lines = detector.detect(enhanced)[0]
    except cv2.error:
        raw_lines = None
    if raw_lines is None:
        return [], []
    segments = np.asarray(raw_lines, dtype=np.float64).reshape(-1, 4)
    vertical_segments: list[tuple[float, float, float, float, float]] = []
    horizontal_segments: list[tuple[float, float, float, float, float, float]] = []
    for x1, y1, x2, y2 in segments:
        dx = x2 - x1
        dy = y2 - y1
        length = math.hypot(dx, dy)
        angle = math.degrees(math.atan2(dy, dx))
        if angle > 90:
            angle -= 180
        elif angle < -90:
            angle += 180
        if length < max(24.0, height * 0.012):
            continue
        if max(y1, y2) < height * 0.18 or min(y1, y2) > height * 0.99:
            continue
        if 55 <= abs(angle) <= 89.5:
            vertical_segments.append((x1, y1, x2, y2, length))
        elif abs(angle) <= 15 and length >= max(36.0, width * 0.032):
            horizontal_segments.append((x1, y1, x2, y2, length, angle))
    return vertical_segments, horizontal_segments


def _vertical_grid_models(
    vertical_segments: list[tuple[float, float, float, float, float]],
    width: int,
    height: int,
) -> list[tuple[float, float, float, float]]:
    probe_y = height * 0.62
    projected: list[tuple[float, float, tuple[float, float, float, float]]] = []
    for x1, y1, x2, y2, length in vertical_segments:
        if abs(y2 - y1) < 1e-6:
            continue
        probe_x = x1 + (probe_y - y1) * (x2 - x1) / (y2 - y1)
        if -0.05 * width <= probe_x <= width * 1.05:
            projected.append((probe_x, length, (x1, y1, x2, y2)))
    projected.sort(key=lambda item: item[0])

    clusters: list[list[tuple[float, float, tuple[float, float, float, float]]]] = []
    tolerance = width * 0.018
    for item in projected:
        if not clusters:
            clusters.append([item])
            continue
        current = clusters[-1]
        weight = sum(entry[1] for entry in current)
        center = sum(entry[0] * entry[1] for entry in current) / weight
        if abs(item[0] - center) <= tolerance:
            current.append(item)
        else:
            clusters.append([item])

    models: list[tuple[float, float, float, float]] = []
    for cluster in clusters:
        total_length = sum(item[1] for item in cluster)
        if len(cluster) < 2 or total_length < height * 0.12:
            continue
        points: list[tuple[float, float]] = []
        weights: list[float] = []
        for _, length, (x1, y1, x2, y2) in cluster:
            points.extend([(x1, y1), (x2, y2)])
            weights.extend([length, length])
        slope, intercept = _fit_x_of_y(points, weights)
        probe_x = slope * probe_y + intercept
        if -0.12 * width <= probe_x <= width * 1.12:
            models.append((probe_x, total_length, slope, intercept))
    return models


def _row_grid_models(
    horizontal_segments: list[tuple[float, float, float, float, float, float]],
    left_model: tuple[float, float, float, float],
    right_model: tuple[float, float, float, float],
    width: int,
    height: int,
) -> list[tuple[float, float, float, np.ndarray]]:
    left_slope, left_intercept = left_model[2], left_model[3]
    right_slope, right_intercept = right_model[2], right_model[3]

    def table_x(y: float) -> tuple[float, float]:
        return left_slope * y + left_intercept, right_slope * y + right_intercept

    row_segments: list[tuple[float, float, float, float, float, float]] = []
    for x1, y1, x2, y2, length, _ in horizontal_segments:
        mid_x = (x1 + x2) / 2.0
        mid_y = (y1 + y2) / 2.0
        left_x, right_x = table_x(mid_y)
        margin = (right_x - left_x) * 0.03
        if not (left_x + margin <= mid_x <= right_x - margin):
            continue
        center_x = (left_x + right_x) / 2.0
        slope = (y2 - y1) / (x2 - x1) if abs(x2 - x1) > 1e-6 else 0.0
        normalized_y = mid_y + slope * (center_x - mid_x)
        left, right = sorted((x1, x2))
        row_segments.append(
            (normalized_y, left, right, length, slope, y1 - slope * x1)
        )

    row_segments.sort(key=lambda item: item[0])
    row_groups: list[list[tuple[float, float, float, float, float, float]]] = []
    tolerance = height * 0.018
    for segment in row_segments:
        if not row_groups:
            row_groups.append([segment])
            continue
        group = row_groups[-1]
        total_weight = sum(item[3] for item in group)
        average = sum(item[0] * item[3] for item in group) / total_weight
        if abs(segment[0] - average) <= tolerance:
            group.append(segment)
        else:
            row_groups.append([segment])

    models: list[tuple[float, float, float, np.ndarray]] = []
    for group in row_groups:
        intervals = sorted((item[1], item[2]) for item in group)
        chains: list[list[float]] = []
        for start, end in intervals:
            if not chains or start - chains[-1][1] > width * 0.025:
                chains.append([start, end])
            else:
                chains[-1][1] = max(chains[-1][1], end)
        span = max((end - start for start, end in chains), default=0.0)
        if span < width * 0.28 or len(group) < 2:
            continue
        total_weight = sum(item[3] for item in group)
        average_y = sum(item[0] * item[3] for item in group) / total_weight
        points: list[tuple[float, float]] = []
        weights: list[float] = []
        for _, left, right, length, slope, intercept in group:
            for x_value in (left, right):
                y_value = slope * x_value + intercept
                left_x, right_x = table_x(y_value)
                if left_x - 0.02 * width <= x_value <= right_x + 0.02 * width:
                    points.append((x_value, y_value))
                    weights.append(length)
        line = _fit_line_from_points(points, weights)
        if line is not None:
            models.append((average_y, span, total_weight, line))
    models.sort(key=lambda item: item[0])
    return models


def detect_table_corners(image: np.ndarray) -> np.ndarray | None:
    """Detect a perspective-skewed table quadrilateral inside a photographed page."""

    if image is None or image.size == 0:
        return None
    original_height, original_width = image.shape[:2]
    scale = min(1.0, 1600.0 / max(original_height, original_width))
    if scale < 1.0:
        work = cv2.resize(
            image,
            (
                max(1, int(round(original_width * scale))),
                max(1, int(round(original_height * scale))),
            ),
            interpolation=cv2.INTER_AREA,
        )
    else:
        work = image.copy()
    gray = cv2.cvtColor(work, cv2.COLOR_BGR2GRAY) if work.ndim == 3 else work
    height, width = gray.shape[:2]
    vertical_segments, horizontal_segments = _detect_grid_line_segments(gray)
    vertical_models = _vertical_grid_models(vertical_segments, width, height)

    pair_candidates: list[tuple[float, tuple[float, float, float, float], tuple[float, float, float, float]]] = []
    for left_index, left_model in enumerate(vertical_models):
        for right_model in vertical_models[left_index + 1 :]:
            separation = right_model[0] - left_model[0]
            if separation < width * 0.35 or separation > width * 0.95:
                continue
            score = separation * math.sqrt(left_model[1] * right_model[1])
            pair_candidates.append((score, left_model, right_model))
    pair_candidates.sort(key=lambda item: item[0], reverse=True)

    for _, left_model, right_model in pair_candidates[:16]:
        left_slope, left_intercept = left_model[2], left_model[3]
        right_slope, right_intercept = right_model[2], right_model[3]
        width_top = (right_slope - left_slope) * height * 0.25 + (
            right_intercept - left_intercept
        )
        width_bottom = (right_slope - left_slope) * height * 0.95 + (
            right_intercept - left_intercept
        )
        if min(width_top, width_bottom) <= 0:
            continue
        width_ratio = max(width_top, width_bottom) / min(width_top, width_bottom)
        if abs(left_slope - right_slope) < 0.035 or width_ratio < 1.06:
            continue
        row_models = _row_grid_models(
            horizontal_segments,
            left_model,
            right_model,
            width,
            height,
        )
        if len(row_models) >= 4:
            gaps = [
                row_models[index + 1][0] - row_models[index][0]
                for index in range(len(row_models) - 1)
            ]
            median_gap = float(np.median(gaps))
            max_gap = max(median_gap * 1.75, height * 0.035)
            dense_groups: list[list[tuple[float, float, float, np.ndarray]]] = [
                [row_models[0]]
            ]
            for previous, current in zip(row_models, row_models[1:]):
                if current[0] - previous[0] > max_gap:
                    dense_groups.append([current])
                else:
                    dense_groups[-1].append(current)
            row_models = max(
                dense_groups,
                key=lambda group: (
                    len(group),
                    sum(item[2] for item in group),
                ),
            )
        if len(row_models) < 4:
            continue
        top_model = row_models[0]
        bottom_model = row_models[-1]
        if bottom_model[0] - top_model[0] < height * 0.30:
            continue

        left_line = np.array([1.0, -left_slope, -left_intercept], dtype=np.float64)
        right_line = np.array([1.0, -right_slope, -right_intercept], dtype=np.float64)
        points = [
            _line_intersection(left_line, top_model[3]),
            _line_intersection(right_line, top_model[3]),
            _line_intersection(right_line, bottom_model[3]),
            _line_intersection(left_line, bottom_model[3]),
        ]
        if any(point is None for point in points):
            continue
        corners = np.asarray(points, dtype=np.float32).reshape(4, 2)
        if (
            np.min(corners[:, 0]) < -width * 0.12
            or np.max(corners[:, 0]) > width * 1.12
            or np.min(corners[:, 1]) < 0
            or np.max(corners[:, 1]) > height * 1.05
        ):
            continue
        return order_points(corners / scale)
    return None


def four_point_transform(image: np.ndarray, points: Iterable[Any]) -> np.ndarray:
    rect = order_points(points)
    top_left, top_right, bottom_right, bottom_left = rect
    width_a = np.linalg.norm(bottom_right - bottom_left)
    width_b = np.linalg.norm(top_right - top_left)
    height_a = np.linalg.norm(top_right - bottom_right)
    height_b = np.linalg.norm(top_left - bottom_left)
    destination_width = int(round(max(width_a, width_b)))
    destination_height = int(round(max(height_a, height_b)))
    if destination_width < 80 or destination_height < 80:
        return image.copy()
    destination = np.array(
        [
            [0, 0],
            [destination_width - 1, 0],
            [destination_width - 1, destination_height - 1],
            [0, destination_height - 1],
        ],
        dtype=np.float32,
    )
    matrix = cv2.getPerspectiveTransform(rect, destination)
    return cv2.warpPerspective(
        image,
        matrix,
        (destination_width, destination_height),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(255, 255, 255),
    )


def rectify_table_region(
    image: np.ndarray,
    points: Iterable[Any],
    *,
    top_margin_ratio: float = 0.10,
    side_margin_ratio: float = 0.04,
    bottom_margin_ratio: float = 0.05,
) -> np.ndarray:
    rect = order_points(points)
    top_left, top_right, bottom_right, bottom_left = rect
    table_width = max(
        float(np.linalg.norm(bottom_right - bottom_left)),
        float(np.linalg.norm(top_right - top_left)),
    )
    table_height = max(
        float(np.linalg.norm(top_right - bottom_right)),
        float(np.linalg.norm(top_left - bottom_left)),
    )
    if table_width < 80 or table_height < 80:
        return image.copy()
    top_margin = int(round(table_height * top_margin_ratio))
    side_margin = int(round(table_width * side_margin_ratio))
    bottom_margin = int(round(table_height * bottom_margin_ratio))
    destination_width = int(round(table_width)) + side_margin * 2
    destination_height = int(round(table_height)) + top_margin + bottom_margin
    destination = np.array(
        [
            [side_margin, top_margin],
            [destination_width - 1 - side_margin, top_margin],
            [destination_width - 1 - side_margin, destination_height - 1 - bottom_margin],
            [side_margin, destination_height - 1 - bottom_margin],
        ],
        dtype=np.float32,
    )
    matrix = cv2.getPerspectiveTransform(rect, destination)
    return cv2.warpPerspective(
        image,
        matrix,
        (destination_width, destination_height),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(255, 255, 255),
    )


def correct_perspective(image: np.ndarray) -> tuple[np.ndarray, bool, np.ndarray | None]:
    corners = detect_document_corners(image)
    if corners is not None:
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
        mask = np.zeros(gray.shape, dtype=np.uint8)
        cv2.fillConvexPoly(mask, corners.astype(np.int32), 255)
        inside_values = gray[mask > 0]
        outside_values = gray[mask == 0]
        if inside_values.size > 0 and outside_values.size > 0:
            inside_mean = float(inside_values.mean())
            outside_mean = float(outside_values.mean())
            if outside_mean >= inside_mean * 0.82 and abs(outside_mean - inside_mean) < 28:
                corners = None
    if corners is not None:
        warped = four_point_transform(image, corners)
    else:
        table_corners = detect_table_corners(image)
        if table_corners is None:
            return image.copy(), False, None
        corners = table_corners
        warped = rectify_table_region(image, corners)
    if warped.shape[0] < 100 or warped.shape[1] < 100:
        return image.copy(), False, None
    return warped, True, corners


def _estimate_skew_angle(image: np.ndarray, max_angle: float = 15.0) -> float:
    height, width = image.shape[:2]
    max_side = max(height, width)
    scale = min(1.0, 1600.0 / max_side)
    if scale < 1.0:
        work = cv2.resize(
            image,
            (int(round(width * scale)), int(round(height * scale))),
            interpolation=cv2.INTER_AREA,
        )
    else:
        work = image
    gray = cv2.cvtColor(work, cv2.COLOR_BGR2GRAY) if work.ndim == 3 else work
    work_h, work_w = gray.shape[:2]
    binary = cv2.adaptiveThreshold(
        gray,
        255,
        cv2.ADAPTIVE_THRESH_MEAN_C,
        cv2.THRESH_BINARY_INV,
        31,
        15,
    )
    horizontal_kernel = cv2.getStructuringElement(
        cv2.MORPH_RECT, (max(25, work_w // 30), 1)
    )
    horizontal = cv2.morphologyEx(binary, cv2.MORPH_OPEN, horizontal_kernel)

    def collect_angles(mask: np.ndarray, min_length_ratio: float) -> tuple[list[float], list[float]]:
        lines = cv2.HoughLinesP(
            mask,
            rho=1,
            theta=math.pi / 1800,
            threshold=60,
            minLineLength=max(40, int(work_w * min_length_ratio)),
            maxLineGap=max(12, work_w // 80),
        )
        angles: list[float] = []
        weights: list[float] = []
        if lines is None:
            return angles, weights
        array = np.asarray(lines)
        if array.ndim == 3:
            array = array[:, 0, :]
        array = array.reshape(-1, 4)
        for line in array:
            x1, y1, x2, y2 = [float(value) for value in line]
            dx, dy = x2 - x1, y2 - y1
            length = math.hypot(dx, dy)
            if length <= 0:
                continue
            angle = math.degrees(math.atan2(dy, dx))
            if angle > 90:
                angle -= 180
            elif angle < -90:
                angle += 180
            if abs(angle) <= max_angle:
                angles.append(angle)
                weights.append(length)
        return angles, weights

    angles, weights = collect_angles(horizontal, 0.18)
    if not angles:
        edges = cv2.Canny(gray, 50, 150)
        angles, weights = collect_angles(edges, 0.25)
    if not angles:
        return 0.0

    pairs = sorted(zip(angles, weights), key=lambda item: item[0])
    total_weight = sum(weight for _, weight in pairs)
    cumulative = 0.0
    for angle, weight in pairs:
        cumulative += weight
        if cumulative >= total_weight / 2:
            return float(angle)
    return float(pairs[-1][0])


def rotate_image(image: np.ndarray, angle: float) -> np.ndarray:
    if abs(angle) < 0.01:
        return image.copy()
    height, width = image.shape[:2]
    center = (width / 2.0, height / 2.0)
    matrix = cv2.getRotationMatrix2D(center, angle, 1.0)
    cos = abs(matrix[0, 0])
    sin = abs(matrix[0, 1])
    new_width = int(round(height * sin + width * cos))
    new_height = int(round(height * cos + width * sin))
    matrix[0, 2] += new_width / 2.0 - center[0]
    matrix[1, 2] += new_height / 2.0 - center[1]
    border_value = (255, 255, 255)
    return cv2.warpAffine(
        image,
        matrix,
        (new_width, new_height),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=border_value,
    )


def deskew_image(
    image: np.ndarray,
    max_angle: float = 15.0,
    min_correction_angle: float = 0.12,
) -> tuple[np.ndarray, float]:
    angle = _estimate_skew_angle(image, max_angle=max_angle)
    if abs(angle) < min_correction_angle:
        return image.copy(), 0.0
    return rotate_image(image, angle), round(angle, 3)


def enhance_image(image: np.ndarray) -> np.ndarray:
    if image.ndim == 2:
        gray = image
    else:
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    denoised = cv2.bilateralFilter(gray, d=5, sigmaColor=45, sigmaSpace=45)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    enhanced = clahe.apply(denoised)
    return cv2.cvtColor(enhanced, cv2.COLOR_GRAY2BGR)


def preprocess_image(
    image: np.ndarray,
    settings: Settings,
    image_id: int,
) -> PreprocessResult:
    quality = assess_image_quality(image)
    notes: list[str] = []
    warped, perspective_applied, _ = correct_perspective(image)
    if not perspective_applied:
        notes.append("未检测到完整纸张边界，使用整张图片继续识别")
    deskewed, skew_angle = deskew_image(warped)
    if abs(skew_angle) >= 0.12:
        notes.append(f"已自动倾斜矫正 {skew_angle:+.2f}°")
    enhanced = enhance_image(deskewed)
    output_path = settings.processed_dir / f"image_{image_id}_processed.png"
    write_image(output_path, enhanced)
    return PreprocessResult(
        image=enhanced,
        original_image=image,
        processed_path=output_path,
        perspective_applied=perspective_applied,
        skew_angle=skew_angle,
        notes=notes,
        quality=quality,
    )


def clip_box(box: Iterable[float], width: int, height: int) -> tuple[int, int, int, int]:
    x1, y1, x2, y2 = [int(round(float(value))) for value in box]
    x1 = max(0, min(width - 1, x1))
    y1 = max(0, min(height - 1, y1))
    x2 = max(x1 + 1, min(width, x2))
    y2 = max(y1 + 1, min(height, y2))
    return x1, y1, x2, y2


def crop_box(image: np.ndarray, box: Iterable[float], padding: int = 0) -> np.ndarray:
    height, width = image.shape[:2]
    x1, y1, x2, y2 = clip_box(box, width, height)
    x1 = max(0, x1 - padding)
    y1 = max(0, y1 - padding)
    x2 = min(width, x2 + padding)
    y2 = min(height, y2 + padding)
    return image[y1:y2, x1:x2].copy()


def make_annotated_image(
    image: np.ndarray,
    box: Iterable[float] | None,
    color: tuple[int, int, int] = (0, 0, 255),
    thickness: int = 2,
    padding: int = 2,
) -> np.ndarray:
    annotated = image.copy()
    if box is not None:
        height, width = annotated.shape[:2]
        x1, y1, x2, y2 = clip_box(box, width, height)
        offset = max(0, int(padding))
        x1 = max(0, x1 - offset)
        y1 = max(0, y1 - offset)
        x2 = min(width - 1, x2 + offset)
        y2 = min(height - 1, y2 + offset)
        cv2.rectangle(
            annotated,
            (x1, y1),
            (x2, y2),
            color,
            max(1, int(thickness)),
            lineType=cv2.LINE_AA,
        )
    return annotated


def make_zoom_crop(
    image: np.ndarray,
    box: Iterable[float] | None,
    padding: int = 10,
    min_height: int = 220,
    max_scale: float = 4.0,
) -> np.ndarray | None:
    if box is None:
        return None
    crop = crop_box(image, box, padding=padding)
    if crop.size == 0:
        return None
    height, width = crop.shape[:2]
    if height <= 0 or width <= 0:
        return None
    scale = min(max_scale, max(1.0, min_height / height))
    if scale > 1.01:
        crop = cv2.resize(
            crop,
            (max(1, int(round(width * scale))), max(1, int(round(height * scale)))),
            interpolation=cv2.INTER_CUBIC,
        )
    return crop
