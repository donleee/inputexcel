from __future__ import annotations

import csv
import json
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from modules.handwriting_ocr import BaseOCRBackend, OcrResult
from modules.table_detect import (
    GridLineModel,
    RectifiedGrid,
    build_grid_cells,
    erase_grid_lines,
)
from scripts.import_training_images import (
    _build_sales_list_targets,
    _split_wide_ink_crop,
    import_training_images,
    normalize_orientation,
)
from tests.helpers import create_grid_image


class StubTrainingBackend(BaseOCRBackend):
    name = "stub"

    def __init__(self, values: list[str]):
        self.values = list(values)

    def recognize(self, image):
        if not self.values:
            return OcrResult(backend=self.name)
        return OcrResult(
            text=self.values.pop(0),
            confidence=0.99,
            backend=self.name,
        )


def test_normalize_orientation_applies_exif_rotation(tmp_path: Path):
    source = tmp_path / "rotated.jpg"
    image = Image.new("RGB", (500, 300), (255, 255, 255))
    exif = Image.Exif()
    exif[274] = 6
    image.save(source, exif=exif.tobytes())
    target = tmp_path / "upright.jpg"

    width, height, applied = normalize_orientation(source, target)

    assert applied is True
    assert (width, height) == (300, 500)
    with Image.open(target) as normalized:
        assert normalized.size == (300, 500)
        assert int(normalized.getexif().get(274, 1) or 1) == 1


def test_import_training_images_writes_crops_and_preannotations(tmp_path: Path):
    source = create_grid_image(
        tmp_path / "slip.png",
        {
            (0, 0): "6687=2",
            (1, 1): "6281=1",
        },
        width=1200,
        height=900,
        x_edges=[250, 450, 650, 850, 1050],
        y_edges=[160, 280, 400, 520, 640, 760],
        font_size=42,
    )
    output = tmp_path / "dataset"
    backend = StubTrainingBackend(["6687=2", "6281=1"])

    manifest = import_training_images(
        [source],
        output,
        dataset_name="unit-test",
        backend=backend,
        run_ocr=True,
    )

    assert manifest["totals"]["images"] == 1
    assert manifest["totals"]["exported_cells"] == 2
    image_entry = manifest["images"][0]
    assert image_entry["source_sha256"] == image_entry["source_sha256"].lower()
    assert (output / image_entry["raw_path"]).read_bytes() == source.read_bytes()
    assert (output / image_entry["normalized_path"]).exists()
    assert (output / "manifest.json").exists()
    assert (output / "README.md").exists()

    with (output / "annotations.csv").open(
        encoding="utf-8-sig", newline=""
    ) as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 2
    assert {row["ocr_text"] for row in rows} == {"6687=2", "6281=1"}
    assert all(row["label_text"] == "" for row in rows)
    assert all(row["label_status"] == "needs_review" for row in rows)
    assert all((output / row["crop_path"]).exists() for row in rows)

    lines = (output / "annotations.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(line)["ocr_text"] for line in lines] == ["6687=2", "6281=1"]


def test_build_grid_cells_keeps_outer_margin_for_edge_writing():
    grid = RectifiedGrid(
        x_models=(
            GridLineModel(0.0, 150.0),
            GridLineModel(0.0, 600.0),
            GridLineModel(0.0, 900.0),
        ),
        y_models=(
            GridLineModel(0.0, 100.0),
            GridLineModel(0.0, 800.0),
        ),
        table_box=(150, 100, 900, 800),
        image_width=1000,
        image_height=900,
    )

    cells = build_grid_cells(grid)

    padding = max(12, round(900 * 0.03))
    assert cells[0].box[0] == 150 - padding
    assert cells[-1].box[2] == 900 + padding


def test_erase_grid_lines_uses_local_paper_color():
    image = np.full((120, 200, 3), 245, dtype=np.uint8)
    cv2.line(image, (50, 0), (50, 119), (30, 30, 30), 3)
    image[:, 100:] = 30
    grid = RectifiedGrid(
        x_models=(
            GridLineModel(0.0, 50.0),
            GridLineModel(0.0, 199.0),
        ),
        y_models=(
            GridLineModel(0.0, 0.0),
            GridLineModel(0.0, 119.0),
        ),
        table_box=(50, 0, 199, 119),
        image_width=200,
        image_height=120,
    )

    cleaned = erase_grid_lines(image, grid)

    line_color = int(cleaned[60, 50].mean())
    nearby_paper = int(cleaned[60, 55].mean())
    dark_region = int(cleaned[60, 150].mean())
    assert abs(line_color - nearby_paper) < 25
    assert line_color > 180
    assert dark_region < 80


def test_split_wide_ink_crop_separates_two_handwritten_columns():
    crop = np.full((60, 300, 3), 245, dtype=np.uint8)
    crop[12:50, 8:70] = 30
    crop[12:50, 180:270] = 30

    parts = _split_wide_ink_crop(crop)

    assert len(parts) == 2
    assert parts[0].shape[1] == 77
    assert parts[1].shape[1] == 106
    assert int((parts[0] < 100).any(axis=2).sum()) == 38 * 62
    assert int((parts[1] < 100).any(axis=2).sum()) == 38 * 90


def test_split_wide_ink_crop_keeps_single_column():
    crop = np.full((60, 300, 3), 245, dtype=np.uint8)
    crop[12:50, 20:140] = 30

    parts = _split_wide_ink_crop(crop)

    assert len(parts) == 1
    assert parts[0].shape == (60, 136, 3)
    assert int((parts[0] < 100).any(axis=2).sum()) == 38 * 120


def test_split_wide_ink_crop_ignores_edge_grid_line_residue():
    crop = np.full((60, 300, 3), 245, dtype=np.uint8)
    crop[12:50, 10:60] = 30
    crop[12:50, 150:230] = 30
    crop[:, 296:299] = 30

    parts = _split_wide_ink_crop(crop)

    assert len(parts) == 2
    assert parts[0].shape[1] == 66
    assert parts[1].shape[1] == 96
    assert int((parts[0] < 100).any(axis=2).sum()) == 38 * 50
    assert int((parts[1] < 100).any(axis=2).sum()) == 38 * 80


def test_build_sales_list_targets_splits_wide_column_and_skips_header_footer():
    image = np.full((500, 900, 3), 245, dtype=np.uint8)
    grid = RectifiedGrid(
        x_models=tuple(
            GridLineModel(0.0, float(value))
            for value in (40, 100, 420, 490, 560, 640, 720, 810)
        ),
        y_models=tuple(
            GridLineModel(0.0, float(value))
            for value in (40, 100, 160, 220, 280, 340, 400, 460)
        ),
        table_box=(40, 40, 810, 460),
        image_width=900,
        image_height=500,
    )
    cells = build_grid_cells(grid)
    header_cells = [cell for cell in cells if cell.row == 0]
    for cell in header_cells:
        image[cell.y1 + 20 : cell.y1 + 44, cell.x1 + 8 : cell.x2 - 8] = 30
    for row in (1, 2, 3):
        row_cells = {cell.col: cell for cell in cells if cell.row == row}
        wide = row_cells[1]
        image[wide.y1 + 14 : wide.y1 + 46, wide.x1 + 6 : wide.x1 + 60] = 30
        image[wide.y1 + 14 : wide.y1 + 46, wide.x1 + 190 : wide.x1 + 280] = 30
        for col in (2, 3, 4, 5):
            cell = row_cells[col]
            image[
                cell.y1 + 16 : cell.y1 + 44,
                cell.x1 + 8 : cell.x2 - 8,
            ] = 30
    footer_cells = [cell for cell in cells if cell.row == 6]
    for cell in footer_cells:
        image[cell.y1 + 20 : cell.y1 + 44, cell.x1 + 8 : cell.x2 - 8] = 30

    targets = _build_sales_list_targets(image, cells)

    assert len(targets) == 3 * 6
    assert {row for row, *_ in targets} == {1, 2, 3}
    assert sorted({col for _, col, *_ in targets}) == [0, 1, 2, 3, 4, 5]
    assert len({cell_id for _, _, cell_id, *_ in targets}) == 18
