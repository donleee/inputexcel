from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from config import Settings
from modules.image_process import (
    _estimate_skew_angle,
    assess_image_quality,
    compute_file_hash,
    compute_hash_bytes,
    correct_perspective,
    deskew_image,
    detect_document_corners,
    make_annotated_image,
    make_zoom_crop,
    preprocess_image,
    read_image,
    rotate_image,
    validate_upload,
    write_image,
)
from modules.table_detect import (
    crop_cell_image,
    detect_table,
    save_cell_crops,
)
from tests.helpers import create_grid_image, create_photographed_paper


GRID_CELLS = {
    (0, 0): "12月14日",
    (0, 1): "12月15日",
    (1, 0): "82831=2",
    (1, 1): "82511=3",
    (2, 0): "BG23569=1",
    (2, 1): "",
    (3, 0): "/",
    (3, 1): "KD8818=1",
}


class TestImageIO:
    def test_unicode_and_brackets_path_roundtrip(self, tmp_path: Path):
        source = tmp_path / "手写单据 [1].png"
        image = np.full((160, 240, 3), 255, dtype=np.uint8)
        cv2.line(image, (10, 10), (200, 140), (0, 0, 0), 3)
        write_image(source, image)
        loaded = read_image(source)
        assert loaded.shape == image.shape
        target = tmp_path / "输出 副本 [2].png"
        write_image(target, loaded)
        reloaded = read_image(target)
        assert np.array_equal(loaded, reloaded)
        assert compute_file_hash(source) == compute_hash_bytes(source.read_bytes())

    def test_validate_upload_rejects_bad_inputs(self, demo_image):
        data = demo_image.read_bytes()
        ok, reason, decoded = validate_upload("slip.png", data, max_mb=20)
        assert ok and decoded is not None and reason == ""

        ok, reason, decoded = validate_upload("slip.txt", data)
        assert not ok and decoded is None and "JPG" in reason

        ok, reason, decoded = validate_upload("slip.png", b"")
        assert not ok and decoded is None

        ok, reason, decoded = validate_upload("slip.png", b"not an image")
        assert not ok and decoded is None

        ok, reason, decoded = validate_upload(
            "slip.png", b"x" * (2 * 1024 * 1024), max_mb=1
        )
        assert not ok and "大小限制" in reason

    def test_quality_warnings(self, demo_image):
        image = read_image(demo_image)
        quality = assess_image_quality(image)
        assert quality.blur_score > 45
        assert quality.warnings == []

        blurred = cv2.GaussianBlur(image, (61, 61), 0)
        blurred_quality = assess_image_quality(blurred)
        assert any("模糊" in warning for warning in blurred_quality.warnings)

        blank = np.full((500, 800, 3), 252, dtype=np.uint8)
        blank_quality = assess_image_quality(blank)
        assert any("空白" in warning for warning in blank_quality.warnings)

    def test_annotated_image_and_zoom(self):
        image = np.full((200, 300, 3), 255, dtype=np.uint8)
        annotated = make_annotated_image(
            image,
            [40, 50, 140, 110],
            thickness=2,
            padding=3,
        )
        assert not np.array_equal(annotated, image)
        assert np.array_equal(annotated[50, 40], image[50, 40])
        assert not np.array_equal(annotated[50, 37], image[50, 37])
        zoom = make_zoom_crop(image, [40, 50, 140, 110], min_height=220)
        assert zoom is not None and zoom.shape[0] >= 220


class TestPerspectiveAndDeskew:
    def test_perspective_correction_on_photographed_paper(self, tmp_path: Path):
        grid_path = create_grid_image(tmp_path / "grid.png", GRID_CELLS)
        photo_path = create_photographed_paper(grid_path, tmp_path / "photo.png")
        photo = read_image(photo_path)
        corners = detect_document_corners(photo)
        assert corners is not None
        warped, applied, used_corners = correct_perspective(photo)
        assert applied and used_corners is not None
        assert warped.shape[0] > 300 and warped.shape[1] > 500
        assert detect_table(warped).success

    def test_flat_scan_does_not_crop_to_table_border(self, tmp_path: Path):
        grid_path = create_grid_image(tmp_path / "flat.png", GRID_CELLS)
        flat = read_image(grid_path)
        warped, applied, _ = correct_perspective(flat)
        assert not applied
        assert warped.shape == flat.shape

    def test_real_reference_slip_table_is_rectified_and_split(self):
        sample = Path(__file__).resolve().parents[1] / "samples" / "real" / "real_slip_1.jpg"
        if not sample.exists():
            return
        image = read_image(sample)
        warped, applied, corners = correct_perspective(image)
        assert applied and corners is not None
        detection = detect_table(warped)
        assert detection.success
        assert len(detection.x_lines) == 9
        assert len(detection.y_lines) >= 20
        assert len(detection.cells) >= 180
        rows = {cell.row for cell in detection.cells}
        cols = {cell.col for cell in detection.cells}
        assert len(cols) == 8
        assert len(rows) >= 20

    def test_deskew_reduces_rotation(self, tmp_path: Path):
        grid_path = create_grid_image(tmp_path / "grid_skew.png", GRID_CELLS)
        grid = read_image(grid_path)
        rotated = rotate_image(grid, 4.0)
        before = abs(_estimate_skew_angle(rotated))
        deskewed, correction = deskew_image(rotated)
        after = abs(_estimate_skew_angle(deskewed))
        assert before > 3.0
        assert abs(correction) > 2.5
        assert after < 1.0
        assert after < before

    def test_preprocess_saves_processed_image(self, tmp_path: Path, demo_image):
        settings = Settings.for_base_dir(tmp_path)
        settings.ensure_directories()
        image = read_image(demo_image)
        result = preprocess_image(image, settings, image_id=7)
        assert result.processed_path.exists()
        assert read_image(result.processed_path).shape == result.image.shape
        assert result.quality is not None


class TestTableDetection:
    def test_full_grid_cells(self, tmp_path: Path):
        grid_path = create_grid_image(tmp_path / "table.png", GRID_CELLS)
        image = read_image(grid_path)
        detection = detect_table(image)
        assert detection.success
        assert len(detection.cells) == 8
        assert len(detection.x_lines) == 3
        assert len(detection.y_lines) == 5
        rows = sorted({cell.row for cell in detection.cells})
        cols = sorted({cell.col for cell in detection.cells})
        assert rows == [0, 1, 2, 3]
        assert cols == [0, 1]
        top_left = min(detection.cells, key=lambda cell: (cell.row, cell.col))
        assert top_left.row == 0 and top_left.col == 0
        assert top_left.x1 < 200 and top_left.y1 < 200
        assert top_left.x2 > top_left.x1 and top_left.y2 > top_left.y1
        assert detection.overlay is not None and detection.overlay.shape == image.shape

    def test_cells_stay_inside_table_box_and_overlay_does_not_spill_outside(
        self, tmp_path: Path
    ):
        grid_path = create_grid_image(tmp_path / "table_clean.png", GRID_CELLS)
        image = read_image(grid_path)
        detection = detect_table(image)
        assert detection.success and detection.table_box is not None
        x1, y1, x2, y2 = detection.table_box
        height, width = image.shape[:2]
        for cell in detection.cells:
            assert x1 <= cell.x1 < cell.x2 <= min(x2, width)
            assert y1 <= cell.y1 < cell.y2 <= min(y2, height)
            assert cell.x == cell.x1 and cell.y == cell.y1
            assert cell.width == cell.x2 - cell.x1
            assert cell.height == cell.y2 - cell.y1
            payload = cell.to_dict()
            assert payload["x"] == cell.x
            assert payload["y"] == cell.y
            assert payload["width"] == cell.width
            assert payload["height"] == cell.height

        overlay = detection.overlay
        assert overlay is not None
        clamped_x2 = min(width - 1, x2)
        clamped_y2 = min(height - 1, y2)
        outside = np.ones((height, width), dtype=bool)
        outside[y1 : clamped_y2 + 1, x1 : clamped_x2 + 1] = False
        assert np.array_equal(overlay[outside], image[outside])

    def test_merged_cell_detected(self, tmp_path: Path):
        cells = dict(GRID_CELLS)
        cells[(0, 0)] = "12月14日"
        cells.pop((0, 1), None)
        grid_path = create_grid_image(
            tmp_path / "merged.png",
            cells,
            missing_segments={("v", 1, 0)},
        )
        detection = detect_table(read_image(grid_path))
        assert detection.success
        merged = [cell for cell in detection.cells if cell.col_span == 2]
        assert len(merged) == 1
        assert merged[0].row == 0 and merged[0].col == 0
        assert len(detection.cells) == 7

    def test_blank_and_borderless_image_fail_cleanly(self):
        blank = np.full((500, 700, 3), 255, dtype=np.uint8)
        result = detect_table(blank)
        assert not result.success
        assert result.reason and result.cells == []

        canvas = np.full((500, 700, 3), 255, dtype=np.uint8)
        cv2.putText(
            canvas,
            "82831=2",
            (60, 250),
            cv2.FONT_HERSHEY_SIMPLEX,
            1.4,
            (20, 20, 20),
            3,
            cv2.LINE_AA,
        )
        result = detect_table(canvas)
        assert not result.success

    def test_cell_crops_and_save(self, tmp_path: Path):
        grid_path = create_grid_image(tmp_path / "table.png", GRID_CELLS)
        image = read_image(grid_path)
        detection = detect_table(image)
        assert detection.success
        first_crop = crop_cell_image(image, detection.cells[0])
        assert first_crop.size > 0
        paths = save_cell_crops(image, detection, tmp_path / "processed", image_id=3)
        assert len(paths) == len(detection.cells)
        for path in paths.values():
            assert path.exists()
