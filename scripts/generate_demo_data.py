from __future__ import annotations

import argparse
import os
from datetime import date
from pathlib import Path

from openpyxl import Workbook
from PIL import Image, ImageDraw, ImageFont


PROJECT_ROOT = Path(__file__).resolve().parent.parent

PRODUCT_ROWS = [
    ("奥康", "BG23569", 85, "2026-01-01"),
    ("奥康", "CSM26801-1", 85, "2026-01-01"),
    ("奥康", "KD8818", 58, "2026-01-01"),
    ("奥康", "HM8216", 95, "2026-01-01"),
    ("奥康", "82831", 85, "2026-01-01"),
    ("奥康", "8666", 85, "2026-01-01"),
    ("奥康", "82511", 76, "2026-01-01"),
    ("犀牛世佳", "BG23569", 88, "2026-01-01"),
    ("犀牛世佳", "KD8818", 60, "2026-01-01"),
    ("犀牛世佳", "82831", 87, "2026-01-01"),
    ("犀牛世佳", "8666", 87, "2026-01-01"),
    ("犀牛世佳", "82511", 78, "2026-01-01"),
    ("犀牛世佳", "HM8216", 98, "2026-01-01"),
]


def _font_path(candidates: list[str], fallback: str) -> str:
    for candidate in candidates:
        if Path(candidate).exists():
            return candidate
    for name in (fallback, "simsun.ttc", "msyh.ttc", "arial.ttf"):
        path = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / name
        if path.exists():
            return str(path)
    raise FileNotFoundError("未找到可用字体，无法生成演示图片")


def _paragraph_font() -> str:
    return _font_path(
        [
            r"C:\Windows\Fonts\segoepr.ttf",
            r"C:\Windows\Fonts\Inkfree.ttf",
            r"C:\Windows\Fonts\comic.ttf",
        ],
        "segoepr.ttf",
    )


def _date_font() -> str:
    return _font_path(
        [
            r"C:\Windows\Fonts\simkai.ttf",
            r"C:\Windows\Fonts\simsun.ttc",
            r"C:\Windows\Fonts\msyh.ttc",
        ],
        "simkai.ttf",
    )


def write_products_workbook(path: Path, *, force: bool = False) -> Path:
    if path.exists() and not force:
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "商品价格"
    sheet.append(["店铺", "型号", "单价", "生效日期"])
    for shop, model, price, effective_date in PRODUCT_ROWS:
        sheet.append([shop, str(model), price, date.fromisoformat(effective_date)])
    for row in sheet.iter_rows(min_row=2, min_col=2, max_col=2):
        row[0].number_format = "@"
    for row in sheet.iter_rows(min_row=2, min_col=4, max_col=4):
        row[0].number_format = "yyyy-mm-dd"
    for cell in sheet[1]:
        cell.font = cell.font.copy(bold=True)
    widths = {"A": 14, "B": 20, "C": 10, "D": 14}
    for column, width in widths.items():
        sheet.column_dimensions[column].width = width
    sheet.freeze_panes = "A2"
    workbook.save(path)
    workbook.close()
    return path


def _draw_centered(draw: ImageDraw.ImageDraw, box: tuple[int, int, int, int], lines: list[str], font_path: str, font_size: int) -> None:
    if len(lines) > 1:
        font_size = min(font_size, 46)
    font = ImageFont.truetype(font_path, font_size)
    x1, y1, x2, y2 = box
    center_x = (x1 + x2) / 2
    center_y = (y1 + y2) / 2
    spacing = font_size + 8
    first_y = center_y - spacing * (len(lines) - 1) / 2
    for index, line in enumerate(lines):
        draw.text(
            (center_x, first_y + index * spacing),
            line,
            font=font,
            fill=(22, 24, 34),
            anchor="mm",
        )


def create_demo_slip(path: Path, *, force: bool = False) -> Path:
    if path.exists() and not force:
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    width, height = 1400, 1080
    image = Image.new("RGB", (width, height), (250, 249, 244))
    draw = ImageDraw.Draw(image)

    x_edges = [110, 710, 1310]
    y_edges = [180, 340, 500, 660, 820, 980]
    line_color = (30, 32, 38)
    for x in x_edges:
        draw.line([(x, y_edges[0]), (x, y_edges[-1])], fill=line_color, width=4)
    for y in y_edges:
        draw.line([(x_edges[0], y), (x_edges[-1], y)], fill=line_color, width=4)

    date_font = _date_font()
    record_font = _paragraph_font()
    cells: dict[tuple[int, int], list[str]] = {
        (0, 0): ["12月14日"],
        (0, 1): ["12月15日"],
        (1, 0): ["82831=2"],
        (1, 1): ["82511=3"],
        (2, 0): ["BG23569=1", "8666=2"],
        (3, 0): ["/"],
        (3, 1): ["KD8818=1"],
        (4, 0): ["合计"],
        (4, 1): ["37"],
    }
    for (row, col), lines in cells.items():
        box = (x_edges[col], y_edges[row], x_edges[col + 1], y_edges[row + 1])
        if row == 0:
            _draw_centered(draw, box, lines, date_font, 58)
        elif (row, col) == (4, 0):
            _draw_centered(draw, box, lines, date_font, 48)
        else:
            _draw_centered(draw, box, lines, record_font, 56)

    image.save(path, format="PNG")
    return path


def main() -> None:
    parser = argparse.ArgumentParser(description="生成示例价格表和合成演示单据")
    parser.add_argument(
        "--products",
        type=Path,
        default=PROJECT_ROOT / "data" / "products.xlsx",
    )
    parser.add_argument(
        "--demo",
        type=Path,
        default=PROJECT_ROOT / "samples" / "demo_slip.png",
    )
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    products_path = write_products_workbook(args.products, force=args.force)
    demo_path = create_demo_slip(args.demo, force=args.force)
    print(f"products: {products_path}")
    print(f"demo_slip: {demo_path}")


if __name__ == "__main__":
    main()
