from __future__ import annotations

import os
from pathlib import Path
from typing import Iterable

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont


def _find_font(candidates: Iterable[str], fallback: str) -> str:
    fonts_dir = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    for candidate in candidates:
        path = Path(candidate)
        if path.exists():
            return str(path)
    for name in (fallback, "arial.ttf"):
        path = fonts_dir / name
        if path.exists():
            return str(path)
    raise FileNotFoundError("找不到测试用字体")


def text_font_path(text: str) -> str:
    if any(char in text for char in "月日合计汇总"):
        return _find_font(
            [r"C:\Windows\Fonts\simkai.ttf", r"C:\Windows\Fonts\simsun.ttc"],
            "simsun.ttc",
        )
    return _find_font(
        [r"C:\Windows\Fonts\segoepr.ttf", r"C:\Windows\Fonts\arial.ttf"],
        "segoepr.ttf",
    )


def create_grid_image(
    path: Path | str,
    cells: dict[tuple[int, int], str | list[str]],
    *,
    width: int = 1200,
    height: int = 900,
    x_edges: list[int] | None = None,
    y_edges: list[int] | None = None,
    missing_segments: set[tuple[str, int, int]] | None = None,
    paper_color: tuple[int, int, int] = (250, 249, 244),
    font_size: int = 54,
) -> Path:
    """Create a handwritten-style grid image.

    missing_segments entries: ("v", col_line_index, row_index) or
    ("h", row_line_index, col_index).
    """
    file_path = Path(path)
    file_path.parent.mkdir(parents=True, exist_ok=True)
    x_edges = x_edges or [70, 600, 1130]
    y_edges = y_edges or [120, 300, 480, 660, 820]
    missing = missing_segments or set()
    rows = len(y_edges) - 1
    cols = len(x_edges) - 1
    image = Image.new("RGB", (width, height), paper_color)
    draw = ImageDraw.Draw(image)
    line_color = (25, 27, 32)

    for col_index, x in enumerate(x_edges):
        for row_index in range(rows):
            if ("v", col_index, row_index) in missing:
                continue
            draw.line(
                [(x, y_edges[row_index]), (x, y_edges[row_index + 1])],
                fill=line_color,
                width=4,
            )
    for row_index, y in enumerate(y_edges):
        for col_index in range(cols):
            if ("h", row_index, col_index) in missing:
                continue
            draw.line(
                [(x_edges[col_index], y), (x_edges[col_index + 1], y)],
                fill=line_color,
                width=4,
            )

    for (row, col), content in cells.items():
        lines = content.splitlines() if isinstance(content, str) else list(content)
        if not lines:
            continue
        font_path = text_font_path("".join(lines))
        size = min(font_size, 46) if len(lines) > 1 else font_size
        font = ImageFont.truetype(font_path, size)
        x1, y1, x2, y2 = (
            x_edges[col],
            y_edges[row],
            x_edges[col + 1],
            y_edges[row + 1],
        )
        center_x = (x1 + x2) / 2
        center_y = (y1 + y2) / 2
        spacing = size + 8
        first_y = center_y - spacing * (len(lines) - 1) / 2
        for index, line in enumerate(lines):
            draw.text(
                (center_x, first_y + index * spacing),
                line,
                font=font,
                fill=(20, 22, 30),
                anchor="mm",
            )
    image.save(file_path)
    return file_path


def create_photographed_paper(
    grid_image_path: Path | str,
    output_path: Path | str,
    *,
    angle_degrees: float = 0.0,
) -> Path:
    paper = cv2.imdecode(
        np.fromfile(str(grid_image_path), dtype=np.uint8), cv2.IMREAD_COLOR
    )
    if paper is None:
        raise ValueError("无法读取网格图片")
    height, width = paper.shape[:2]
    canvas_w, canvas_h = int(width * 1.35), int(height * 1.35)
    canvas = np.full((canvas_h, canvas_w, 3), (55, 58, 64), dtype=np.uint8)
    src = np.array(
        [[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]],
        dtype=np.float32,
    )
    margin_x = width * 0.12
    margin_y = height * 0.10
    dst = np.array(
        [
            [margin_x + width * 0.04, margin_y + height * 0.07],
            [canvas_w - margin_x - width * 0.02, margin_y],
            [canvas_w - margin_x, canvas_h - margin_y - height * 0.03],
            [margin_x, canvas_h - margin_y],
        ],
        dtype=np.float32,
    )
    matrix = cv2.getPerspectiveTransform(src, dst)
    warped = cv2.warpPerspective(
        paper,
        matrix,
        (canvas_w, canvas_h),
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(55, 58, 64),
    )
    mask = cv2.warpPerspective(
        np.full((height, width), 255, dtype=np.uint8),
        matrix,
        (canvas_w, canvas_h),
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=0,
    )
    canvas[mask > 0] = warped[mask > 0]
    if abs(angle_degrees) > 0.01:
        rotation = cv2.getRotationMatrix2D(
            (canvas_w / 2, canvas_h / 2), angle_degrees, 1.0
        )
        canvas = cv2.warpAffine(
            canvas,
            rotation,
            (canvas_w, canvas_h),
            borderMode=cv2.BORDER_CONSTANT,
            borderValue=(55, 58, 64),
        )
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    success, encoded = cv2.imencode(output.suffix or ".png", canvas)
    if not success:
        raise ValueError("无法保存测试图片")
    encoded.tofile(str(output))
    return output
