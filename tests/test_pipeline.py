from __future__ import annotations

import json
import shutil
from datetime import date
from pathlib import Path

import pytest
from openpyxl import load_workbook

from config import Settings
from modules.excel_export import ExportValidationError
from modules.handwriting_ocr import BaseOCRBackend, OcrResult
from modules.image_process import compute_file_hash, read_image
from modules.review_order import sort_records_for_review
from pipeline import (
    add_manual_record,
    bootstrap_database,
    delete_record,
    export_for_shop,
    ignore_record,
    recognize_image,
    restore_record,
    save_record_review,
    update_image_shop,
)
from storage import (
    create_image,
    get_recognition,
    list_cells,
    list_corrections,
    list_recognitions,
)
from tests.helpers import create_grid_image


class StubBackend(BaseOCRBackend):
    name = "stub"

    def __init__(self, values: list[str], confidence: float = 0.99):
        self.values = list(values)
        self.confidence = confidence
        self.calls = 0

    def recognize(self, image):
        self.calls += 1
        if not self.values:
            return OcrResult(backend=self.name)
        return OcrResult(
            text=self.values.pop(0),
            confidence=self.confidence,
            backend=self.name,
        )


def _register_image(
    settings: Settings,
    source: Path,
    *,
    shop: str = "奥康",
) -> tuple[int, bool]:
    destination = settings.upload_dir / source.name
    if source.resolve() != destination.resolve():
        shutil.copyfile(source, destination)
    image = read_image(destination)
    record, created = create_image(
        settings.db_path,
        destination,
        compute_file_hash(destination),
        source.name,
        shop,
        image.shape[1],
        image.shape[0],
    )
    return int(record["id"]), created


class TestRecognitionPipeline:
    def test_table_recognition_confirm_and_export(self, settings: Settings, tmp_path: Path):
        bootstrap_database(settings, reload_products=True)
        grid = create_grid_image(
            tmp_path / "pipeline_grid.png",
            {
                (0, 0): "12月14日",
                (0, 1): "82831=2",
                (1, 1): "8666=1",
                (2, 0): "12月15日",
                (2, 1): "82511=3",
            },
            x_edges=[70, 560, 1130],
            y_edges=[120, 300, 480, 660, 820],
        )
        image_id, created = _register_image(settings, grid)
        assert created
        backend = StubBackend(
            ["12月14日", "82831=2", "8666=1", "12月15日", "82511=3"]
        )

        result = recognize_image(image_id, settings, backend=backend)

        assert result["success"]
        assert result["records"] == 3
        assert result["pending"] == 0
        assert result["confirmed"] == 3
        assert result["needs_review"] == 0
        records = list_recognitions(
            settings.db_path,
            image_id=image_id,
            include_ignored=False,
        )
        assert [(row["model"], row["quantity"]) for row in records] == [
            ("82831", -2),
            ("8666", -1),
            ("82511", -3),
        ]
        assert all(row["status"] == "confirmed" for row in records)
        assert [row["date"] for row in records] == [
            "2026-12-14",
            "2026-12-14",
            "2026-12-15",
        ]
        assert all(row["price"] is None for row in records)
        assert backend.calls == 5

        first = export_for_shop(
            settings.db_path,
            settings.exports_dir,
            "奥康",
            export_date=date(2026, 12, 17),
        )
        second = export_for_shop(
            settings.db_path,
            settings.exports_dir,
            "奥康",
            export_date=date(2026, 12, 17),
        )
        assert first.filename == "退货明细_奥康_20261217.xlsx"
        assert second.filename == "退货明细_奥康_20261217_2.xlsx"
        assert first.path.exists() and second.path.exists()
        workbook = load_workbook(first.path)
        try:
            sheet = workbook["奥康"]
            assert [sheet.cell(row=1, column=column).value for column in range(1, 4)] == [
                "日期",
                "型号",
                "数量",
            ]
            assert sheet.max_row == 4
            assert {
                sheet.cell(row=row, column=2).value
                for row in range(2, 5)
            } == {"82831", "8666", "82511"}
        finally:
            workbook.close()

    def test_duplicate_upload_is_reported(self, settings: Settings, demo_image: Path):
        bootstrap_database(settings)
        first_id, first_created = _register_image(settings, demo_image)
        second_id, second_created = _register_image(settings, demo_image)
        assert first_created
        assert not second_created
        assert first_id == second_id

    def test_blank_cells_marked_empty_and_detection_metadata_saved(
        self, settings: Settings, tmp_path: Path
    ):
        bootstrap_database(settings)
        grid = create_grid_image(
            tmp_path / "pipeline_empty.png",
            {
                (0, 0): "12月14日",
                (0, 1): "82831=2",
                (1, 1): "8666=1",
                (2, 0): "12月15日",
                (2, 1): "82511=3",
            },
            x_edges=[70, 560, 1130],
            y_edges=[120, 300, 480, 660, 820],
        )
        image_id, created = _register_image(settings, grid)
        assert created
        backend = StubBackend(
            ["12月14日", "82831=2", "8666=1", "12月15日", "82511=3"]
        )

        result = recognize_image(image_id, settings, backend=backend)
        assert result["success"]
        assert backend.calls == 5

        cells = list_cells(settings.db_path, image_id)
        assert len(cells) == 8
        empty_cells = [cell for cell in cells if cell["is_empty"] == 1]
        inked_cells = [cell for cell in cells if cell["is_empty"] == 0]
        assert len(empty_cells) == 3
        assert len(inked_cells) == 5
        assert all(not cell["raw_text"] for cell in empty_cells)
        assert all(cell["cell_path"] for cell in cells)

        records = list_recognitions(settings.db_path, image_id=image_id)
        empty_cell_ids = {cell["cell_id"] for cell in empty_cells}
        assert not {record["cell_id"] for record in records} & empty_cell_ids

        metadata_path = settings.processed_dir / f"image_{image_id}_detection.json"
        assert metadata_path.exists()
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        assert metadata["success"] is True
        assert metadata["table_box"] is not None
        assert len(metadata["x_lines"]) == 3
        assert len(metadata["y_lines"]) == 5
        assert metadata["cell_count"] == 8
        assert "perspective_applied" in metadata
        assert "skew_angle" in metadata
        assert (settings.processed_dir / f"image_{image_id}_grid.png").exists()

    def test_re_recognition_updates_previous_results(self, settings: Settings, tmp_path: Path):
        bootstrap_database(settings, reload_products=True)
        grid = create_grid_image(
            tmp_path / "one_row.png",
            {(0, 0): "12月14日", (0, 1): "82831=2"},
            x_edges=[70, 560, 1130],
            y_edges=[120, 400, 700],
        )
        image_id, _ = _register_image(settings, grid)
        backend = StubBackend(["12月14日", "82831=2"])
        recognize_image(image_id, settings, backend=backend)
        recognize_image(
            image_id,
            settings,
            backend=StubBackend(["12月14日", "82831=2"]),
        )
        records = list_recognitions(settings.db_path, image_id=image_id)
        assert len(records) == 1
        assert records[0]["status"] == "confirmed"

    def test_missing_date_enters_review_instead_of_exporting_blank(
        self,
        settings: Settings,
        tmp_path: Path,
    ):
        bootstrap_database(settings, reload_products=True)
        grid = create_grid_image(
            tmp_path / "missing_date.png",
            {(0, 1): "82831=2"},
            x_edges=[70, 560, 1130],
            y_edges=[120, 400, 700],
        )
        image_id, _ = _register_image(settings, grid)
        result = recognize_image(
            image_id,
            settings,
            backend=StubBackend(["82831=2"]),
        )
        assert result["needs_review"] == 1
        record = list_recognitions(settings.db_path, image_id=image_id)[0]
        assert record["date"] is None
        assert record["status"] == "needs_review"
        assert "缺少日期" in record["issues"]


class TestReviewAndHistory:
    def test_manual_record_requires_a_valid_date(self, settings: Settings):
        bootstrap_database(settings, reload_products=True)
        placeholder = settings.upload_dir / "manual-date.png"
        placeholder.write_bytes(
            (Path(__file__).resolve().parents[1] / "samples" / "demo_slip.png").read_bytes()
        )
        image_id, _ = _register_image(settings, placeholder)
        with pytest.raises(ValueError, match="日期"):
            add_manual_record(
                settings.db_path,
                image_id,
                model_value="82831",
                quantity_value="1",
            )
        with pytest.raises(ValueError, match="日期"):
            add_manual_record(
                settings.db_path,
                image_id,
                date_value="2026-13-40",
                model_value="82831",
                quantity_value="1",
            )

    def test_manual_record_can_be_inserted_at_start_or_after_anchor(
        self,
        settings: Settings,
    ):
        bootstrap_database(settings, reload_products=True)
        placeholder = settings.upload_dir / "manual-position.png"
        placeholder.write_bytes(
            (
                Path(__file__).resolve().parents[1]
                / "samples"
                / "demo_slip.png"
            ).read_bytes()
        )
        image_id, _ = _register_image(settings, placeholder)
        base = add_manual_record(
            settings.db_path,
            image_id,
            date_value="2026-12-14",
            model_value="A100",
            quantity_value="1",
        )
        inserted = add_manual_record(
            settings.db_path,
            image_id,
            date_value="2026-12-14",
            model_value="B100",
            quantity_value="2",
            position_after=int(base["id"]),
        )
        first = add_manual_record(
            settings.db_path,
            image_id,
            date_value="2026-12-14",
            model_value="C100",
            quantity_value="3",
            position_after="start",
        )

        records = list_recognitions(
            settings.db_path,
            image_id=image_id,
            include_deleted=False,
            include_ignored=False,
        )
        assert get_recognition(
            settings.db_path, int(inserted["id"])
        )["col_index"] == base["id"]
        assert get_recognition(settings.db_path, int(first["id"]))["col_index"] == -1
        assert [
            record["model"] for record in sort_records_for_review(records)
        ] == ["C100", "A100", "B100"]

    def test_manual_record_rejects_invalid_anchor_positions(
        self,
        settings: Settings,
        tmp_path: Path,
    ):
        bootstrap_database(settings, reload_products=True)
        first_grid = create_grid_image(
            tmp_path / "anchor_first.png",
            {(0, 0): "12月14日"},
            x_edges=[70, 300, 560],
            y_edges=[120, 300, 480],
        )
        second_grid = create_grid_image(
            tmp_path / "anchor_second.png",
            {(0, 0): "12月15日"},
            x_edges=[70, 300, 560],
            y_edges=[120, 300, 480],
        )
        image_id, _ = _register_image(settings, first_grid)
        other_image_id, _ = _register_image(settings, second_grid)
        anchor = add_manual_record(
            settings.db_path,
            image_id,
            date_value="2026-12-14",
            model_value="A100",
            quantity_value="1",
        )
        other = add_manual_record(
            settings.db_path,
            other_image_id,
            date_value="2026-12-15",
            model_value="B100",
            quantity_value="1",
        )
        base_args = {
            "date_value": "2026-12-14",
            "model_value": "C100",
            "quantity_value": "1",
        }

        with pytest.raises(ValueError, match="插入位置"):
            add_manual_record(
                settings.db_path,
                image_id,
                position_after=999999,
                **base_args,
            )
        with pytest.raises(ValueError, match="插入位置"):
            add_manual_record(
                settings.db_path,
                image_id,
                position_after=int(other["id"]),
                **base_args,
            )

        ignore_record(settings.db_path, int(anchor["id"]))
        with pytest.raises(ValueError, match="插入位置"):
            add_manual_record(
                settings.db_path,
                image_id,
                position_after=int(anchor["id"]),
                **base_args,
            )

        restore_record(settings.db_path, int(anchor["id"]))
        delete_record(settings.db_path, int(anchor["id"]))
        with pytest.raises(ValueError, match="插入位置"):
            add_manual_record(
                settings.db_path,
                image_id,
                position_after=int(anchor["id"]),
                **base_args,
            )

    def test_manual_record_corrections_ignore_restore_and_delete(
        self,
        settings: Settings,
    ):
        bootstrap_database(settings, reload_products=True)
        placeholder = settings.upload_dir / "manual.png"
        image_source = read_image(
            Path(__file__).resolve().parents[1] / "samples" / "demo_slip.png"
        )
        import cv2

        cv2.imencode(".png", image_source)[1].tofile(str(placeholder))
        image_id, _ = _register_image(settings, placeholder)
        added = add_manual_record(
            settings.db_path,
            image_id,
            date_value="12月14日",
            model_value="QZ192退",
            quantity_value="1",
            default_year=2026,
        )
        assert added["date"] == "2026-12-14"
        assert added["model"] == "QZ192退"
        assert added["quantity"] == -1
        assert added["status"] == "confirmed"

        edited = save_record_review(
            settings.db_path,
            int(added["id"]),
            date_value="2026-12-15",
            model_value="82831",
            quantity_value="-2",
        )
        assert edited["date"] == "2026-12-15"
        assert edited["model"] == "82831"
        assert edited["quantity"] == -2
        assert edited["status"] == "confirmed"

        ignored = ignore_record(settings.db_path, int(added["id"]))
        assert ignored["status"] == "ignored"
        restored = restore_record(settings.db_path, int(added["id"]))
        assert restored["status"] == "confirmed"

        deleted = delete_record(settings.db_path, int(added["id"]))
        assert deleted["is_deleted"] == 1
        assert get_recognition(settings.db_path, int(added["id"]))["is_deleted"] == 1
        assert list_recognitions(
            settings.db_path,
            image_id=image_id,
            include_deleted=False,
            include_ignored=False,
        ) == []

        actions = [item["action"] for item in list_corrections(settings.db_path, int(added["id"]))]
        assert "add" in actions
        assert "edit" in actions
        assert "ignore" in actions
        assert "restore" in actions
        assert "delete" in actions

        try:
            export_for_shop(settings.db_path, settings.exports_dir, "奥康")
        except ExportValidationError:
            pass
        else:
            raise AssertionError("删除唯一记录后不应导出空文件")

    def test_shop_change_updates_records_without_price_work(self, settings: Settings):
        bootstrap_database(settings, reload_products=True)
        placeholder = settings.upload_dir / "shop.png"
        placeholder.write_bytes(
            (Path(__file__).resolve().parents[1] / "samples" / "demo_slip.png").read_bytes()
        )
        image_id, _ = _register_image(settings, placeholder, shop="奥康")
        added = add_manual_record(
            settings.db_path,
            image_id,
            date_value="2026-12-14",
            model_value="82831",
            quantity_value="-1",
        )
        result = update_image_shop(
            settings.db_path,
            image_id,
            "犀牛世佳",
        )
        assert result["updated"] == 1
        changed = get_recognition(settings.db_path, int(added["id"]))
        assert changed["shop"] == "犀牛世佳"
