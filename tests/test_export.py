from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from openpyxl import load_workbook

from modules.excel_export import (
    ExportValidationError,
    export_all_shops,
    export_shop,
    preflight_export,
)


def make_record(
    record_id: int,
    *,
    shop: str = "奥康",
    image_id: int = 1,
    model: str = "82831",
    quantity: int = -2,
    status: str = "confirmed",
    is_deleted: int = 0,
    confidence: float = 0.99,
    date: str = "2026-12-14",
) -> dict:
    return {
        "id": record_id,
        "shop": shop,
        "image_id": image_id,
        "date": date,
        "model": model,
        "quantity": quantity,
        "status": status,
        "is_deleted": is_deleted,
        "confidence": confidence,
        "raw_text": f"{model}={abs(quantity)}",
    }


class TestPreflight:
    def test_confirmed_valid_records_pass(self):
        records = [make_record(1), make_record(2, model="82511", quantity=-3)]
        result = preflight_export(records, "奥康")
        assert result.ok
        assert result.issues == []
        assert result.confirmed_count == 2
        assert result.unresolved_count == 0
        assert len(result.exportable) == 2

    def test_unresolved_is_skipped_without_blocking(self):
        records = [
            make_record(1),
            make_record(2, model="8666", status="pending"),
            make_record(3, model="KD8818", status="needs_review", confidence=0.5),
        ]
        result = preflight_export(records, "奥康")
        assert result.ok
        assert result.confirmed_count == 2
        assert result.unresolved_count == 1
        assert len(result.exportable) == 2
        assert {row["model"] for row in result.exportable} == {"82831", "8666"}

    def test_price_is_not_required(self):
        record = make_record(1)
        record.pop("price", None)
        result = preflight_export([record], "奥康")
        assert result.ok
        assert len(result.exportable) == 1

    def test_missing_date_blocks_confirmed_export(self):
        record = make_record(1, date=None)
        result = preflight_export([record], "奥康")
        assert not result.ok
        assert any("缺少日期" in issue for issue in result.issues)

    def test_positive_quantity_and_missing_model_block(self):
        records = [
            make_record(1, quantity=2),
            make_record(2, model="", status="confirmed"),
        ]
        result = preflight_export(records, "奥康")
        assert not result.ok
        joined = "；".join(result.issues)
        assert "退货数量必须为负数" in joined
        assert "缺少型号" in joined

    def test_ignored_and_deleted_records_excluded(self):
        records = [
            make_record(1),
            make_record(2, model="8666", status="ignored"),
            make_record(3, model="KD8818", status="confirmed", is_deleted=1),
        ]
        result = preflight_export(records, "奥康")
        assert result.ok
        assert result.ignored_count == 1
        assert len(result.exportable) == 1
        assert result.exportable[0]["id"] == 1

    def test_shop_filter_skips_noise_in_other_shop(self):
        records = [
            make_record(1, shop="奥康"),
            make_record(
                2,
                shop="犀牛世佳",
                model="8666",
                status="needs_review",
                confidence=0.5,
            ),
        ]
        assert preflight_export(records, "奥康").ok
        rhino = preflight_export(records, "犀牛世佳")
        assert rhino.unresolved_count == 1
        assert rhino.exportable == []
        all_shops = preflight_export(records, None)
        assert all_shops.ok
        assert all_shops.unresolved_count == 1
        assert len(all_shops.exportable) == 1

    def test_duplicate_within_same_image_blocks(self):
        records = [
            make_record(1, image_id=5),
            make_record(2, image_id=5),
        ]
        result = preflight_export(records, "奥康")
        assert not result.ok
        assert any("重复记录" in issue for issue in result.issues)

    def test_same_model_across_different_images_is_allowed(self):
        records = [
            make_record(1, image_id=5),
            make_record(2, image_id=6),
        ]
        assert preflight_export(records, "奥康").ok

    def test_same_model_and_quantity_on_different_dates_is_allowed(self):
        records = [
            make_record(1, image_id=5, date="2026-12-14"),
            make_record(2, image_id=5, date="2026-12-15"),
        ]
        assert preflight_export(records, "奥康").ok

    def test_empty_scope_reports_issue(self):
        result = preflight_export([], "奥康")
        assert not result.ok
        assert any("没有可导出的记录" in issue for issue in result.issues)


class TestShopExport:
    def test_export_content_formats_and_filename(self, tmp_path: Path):
        records = [
            make_record(1, model="82511", quantity=-3),
            make_record(2, model="82831", quantity=-2),
            make_record(3, model="BG23569", quantity=-1),
        ]
        original_snapshot = [dict(record) for record in records]
        result = export_shop(records, tmp_path, "奥康", export_date="2026-12-17")
        assert result.filename == "退货明细_奥康_20261217.xlsx"
        assert result.path.exists()
        assert result.record_count == 3
        assert result.shop == "奥康"
        assert result.sheets == ["奥康"]
        assert records == original_snapshot

        workbook = load_workbook(result.path)
        try:
            sheet = workbook["奥康"]
            assert [cell.value for cell in sheet[1]] == ["日期", "型号", "数量"]
            rows = list(sheet.iter_rows(min_row=2, values_only=False))
            assert len(rows) == 3
            assert rows[0][0].value.date() == date(2026, 12, 14)
            assert rows[1][0].value is None
            assert rows[2][0].value is None
            assert [
                str(cell_range) for cell_range in sheet.merged_cells.ranges
            ] == ["A2:A4"]
            assert [row[1].value for row in rows] == ["82511", "82831", "BG23569"]
            assert [row[2].value for row in rows] == [-3, -2, -1]

            date_cell = rows[0][0]
            model_cell = rows[0][1]
            quantity_cell = rows[0][2]
            assert date_cell.number_format == 'm"月"d"日"'
            assert isinstance(model_cell.value, str)
            assert model_cell.number_format == "@"
            assert quantity_cell.number_format == "0"
            assert sheet.freeze_panes == "A2"
            assert sheet.auto_filter.ref == "A1:C4"
        finally:
            workbook.close()

    def test_same_date_rows_merge_and_different_dates_stay_separate(
        self, tmp_path: Path
    ):
        records = [
            make_record(1, model="A", date="2026-12-14"),
            make_record(2, model="B", date="2026-12-15"),
            make_record(3, model="C", date="2026-12-14"),
            make_record(4, model="D", date="2026-12-15"),
        ]
        result = export_shop(records, tmp_path, "奥康", export_date="2026-12-17")
        workbook = load_workbook(result.path)
        try:
            sheet = workbook["奥康"]
            assert sorted(
                str(cell_range) for cell_range in sheet.merged_cells.ranges
            ) == ["A2:A3", "A4:A5"]
            assert sheet["A2"].value.date() == date(2026, 12, 14)
            assert sheet["A4"].value.date() == date(2026, 12, 15)
            assert sheet["B2"].value == "A"
            assert sheet["B3"].value == "C"
            assert sheet["B4"].value == "B"
            assert sheet["B5"].value == "D"
        finally:
            workbook.close()

    def test_second_export_does_not_overwrite(self, tmp_path: Path):
        records = [make_record(1)]
        first = export_shop(records, tmp_path, "奥康", export_date="2026-12-17")
        first_bytes = first.path.read_bytes()
        second = export_shop(records, tmp_path, "奥康", export_date="2026-12-17")
        third = export_shop(records, tmp_path, "奥康", export_date="2026-12-17")
        assert first.filename == "退货明细_奥康_20261217.xlsx"
        assert second.filename == "退货明细_奥康_20261217_2.xlsx"
        assert third.filename == "退货明细_奥康_20261217_3.xlsx"
        assert first.path.read_bytes() == first_bytes
        assert len(list(tmp_path.glob("*.xlsx"))) == 3

    def test_unresolved_records_are_skipped_and_not_exported(self, tmp_path: Path):
        records = [
            make_record(1),
            make_record(2, model="8666", status="needs_review", confidence=0.5),
        ]
        result = export_shop(records, tmp_path, "奥康", export_date="2026-12-17")
        assert result.record_count == 1
        workbook = load_workbook(result.path)
        try:
            values = [
                (row[0].value.date(), row[1].value, row[2].value)
                for row in workbook["奥康"].iter_rows(min_row=2)
            ]
            assert values == [(date(2026, 12, 14), "82831", -2)]
        finally:
            workbook.close()

    def test_filename_and_sheet_sanitization(self, tmp_path: Path):
        shop = "奥康/特卖:1"
        records = [make_record(1, shop=shop)]
        result = export_shop(records, tmp_path, shop, export_date="2026-12-17")
        assert "/" not in result.filename
        assert ":" not in result.filename
        assert result.filename.endswith(".xlsx")
        workbook = load_workbook(result.path)
        try:
            assert len(workbook.sheetnames) == 1
            assert "/" not in workbook.sheetnames[0]
            assert ":" not in workbook.sheetnames[0]
        finally:
            workbook.close()

    def test_empty_shop_rejected(self, tmp_path: Path):
        with pytest.raises(ValueError):
            export_shop([make_record(1)], tmp_path, "   ")


class TestAllShopsExport:
    def test_multi_shop_sheets(self, tmp_path: Path):
        records = [
            make_record(1, shop="奥康", image_id=1),
            make_record(2, shop="奥康", model="8666", quantity=-1, image_id=2),
            make_record(3, shop="犀牛世佳", model="82831", image_id=3),
            make_record(4, shop="奥康", model="KD8818", status="ignored"),
        ]
        result = export_all_shops(records, tmp_path, export_date="2026-12-17")
        assert result.filename == "退货明细_全部店铺_20261217.xlsx"
        assert result.record_count == 3
        assert result.shop == "全部店铺"
        assert sorted(result.sheets) == sorted(["奥康", "犀牛世佳"])
        workbook = load_workbook(result.path)
        try:
            assert workbook.sheetnames == sorted(["奥康", "犀牛世佳"])
            assert workbook["奥康"].max_row == 3
            assert workbook["犀牛世佳"].max_row == 2
            aokang_models = {
                workbook["奥康"].cell(row=row, column=2).value
                for row in range(2, workbook["奥康"].max_row + 1)
            }
            assert aokang_models == {"82831", "8666"}
            assert workbook["犀牛世佳"].cell(row=2, column=2).value == "82831"
            assert workbook["犀牛世佳"].cell(row=2, column=3).value == -2
        finally:
            workbook.close()

    def test_unresolved_in_one_shop_is_skipped_for_all_shops(self, tmp_path: Path):
        records = [
            make_record(1, shop="奥康", image_id=1),
            make_record(
                2,
                shop="犀牛世佳",
                model="82831",
                status="needs_review",
                confidence=0.4,
                image_id=2,
            ),
        ]
        result = export_all_shops(records, tmp_path, export_date="2026-12-17")
        assert result.record_count == 1
        assert result.sheets == ["奥康"]

    def test_only_unresolved_reports_no_exportable_records(self, tmp_path: Path):
        records = [
            make_record(1, status="needs_review", confidence=0.4),
        ]
        with pytest.raises(ExportValidationError):
            export_all_shops(records, tmp_path, export_date="2026-12-17")
