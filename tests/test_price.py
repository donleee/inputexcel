from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from openpyxl import Workbook

from modules.price_match import (
    PriceMatcher,
    is_global_shop,
    load_price_entries,
    normalize_shop,
)


def write_price_workbook(path: Path, rows: list[list[object]], headers=None) -> Path:
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(list(headers or ["店铺", "型号", "单价", "生效日期"]))
    for row in rows:
        sheet.append(row)
    workbook.save(path)
    workbook.close()
    return path


class TestPriceWorkbook:
    def test_load_entries_normalizes_types(self, tmp_path: Path):
        path = write_price_workbook(
            tmp_path / "products.xlsx",
            [
                ["奥康", 82831, 85, date(2026, 1, 1)],
                ["奥康", "00123", "76.5", "2026/06/01"],
                [None, "BG23569", 58, None],
            ],
        )
        entries = load_price_entries(path)
        assert len(entries) == 3
        assert entries[0] == {
            "shop": "奥康",
            "model": "82831",
            "price": 85.0,
            "effective_date": "2026-01-01",
        }
        assert entries[1]["model"] == "00123"
        assert entries[1]["price"] == 76.5
        assert entries[1]["effective_date"] == "2026-06-01"
        assert entries[2]["shop"] == ""
        assert entries[2]["price"] == 58.0
        assert entries[2]["effective_date"] is None

    def test_english_headers_supported(self, tmp_path: Path):
        path = write_price_workbook(
            tmp_path / "products_en.xlsx",
            [["奥康", "A1", 10, "2026-01-01"]],
            headers=["shop", "model", "price", "effective_date"],
        )
        entries = load_price_entries(path)
        assert entries[0]["model"] == "A1"

    def test_missing_required_headers_raises(self, tmp_path: Path):
        path = write_price_workbook(
            tmp_path / "bad.xlsx",
            [["奥康", 85, "2026-01-01"]],
            headers=["店铺", "价格", "日期"],
        )
        with pytest.raises(ValueError, match="型号"):
            load_price_entries(path)

    def test_invalid_rows_are_reported(self, tmp_path: Path):
        path = write_price_workbook(
            tmp_path / "bad_rows.xlsx",
            [
                ["奥康", "A1", -5, "2026-01-01"],
                ["奥康", "A 2", 10, "2026-01-01"],
                ["奥康", "A3", 10, "不是日期"],
            ],
        )
        with pytest.raises(ValueError) as error:
            load_price_entries(path)
        message = str(error.value)
        assert "第 2 行" in message
        assert "第 3 行" in message
        assert "第 4 行" in message

    def test_missing_file_raises(self, tmp_path: Path):
        with pytest.raises(FileNotFoundError):
            load_price_entries(tmp_path / "missing.xlsx")


class TestPriceMatcher:
    @pytest.fixture
    def matcher(self) -> PriceMatcher:
        return PriceMatcher(
            [
                {"shop": "奥康", "model": "82831", "price": 85, "effective_date": "2026-01-01"},
                {"shop": "犀牛世佳", "model": "82831", "price": 87, "effective_date": "2026-01-01"},
                {"shop": "奥康", "model": "BG23569", "price": 85, "effective_date": "2026-01-01"},
                {"shop": "", "model": "GLOBAL1", "price": 10, "effective_date": None},
                {"shop": "奥康", "model": "GLOBAL1", "price": 12, "effective_date": "2026-01-01"},
            ]
        )

    def test_exact_shop_match(self, matcher: PriceMatcher):
        aokang = matcher.match("奥康", "82831", "2026-12-14")
        assert aokang.status == "matched"
        assert aokang.price == 85
        rhino = matcher.match("犀牛世佳", "82831", "2026-12-14")
        assert rhino.status == "matched"
        assert rhino.price == 87

    def test_no_fuzzy_price_matching(self, matcher: PriceMatcher):
        result = matcher.match("奥康", "8283", "2026-12-14")
        assert result.status == "not_found"
        assert result.price is None
        assert "82831" in result.suggestions

    def test_wildcard_candidate_suggestion(self, matcher: PriceMatcher):
        assert "82831" in matcher.suggest_models("8283?")

    def test_unknown_shop_does_not_guess(self, matcher: PriceMatcher):
        result = matcher.match("新店铺", "82831", "2026-12-14")
        assert result.status == "not_found"
        assert result.price is None

    def test_global_fallback_and_shop_override(self, matcher: PriceMatcher):
        global_only = matcher.match("犀牛世佳", "GLOBAL1", "2026-12-14")
        assert global_only.status == "matched"
        assert global_only.price == 10
        shop_specific = matcher.match("奥康", "GLOBAL1", "2026-12-14")
        assert shop_specific.status == "matched"
        assert shop_specific.price == 12

    def test_missing_date_does_not_match(self, matcher: PriceMatcher):
        result = matcher.match("奥康", "82831", None)
        assert result.status == "not_found"
        assert result.price is None
        assert result.candidates

    def test_effective_date_history(self):
        matcher = PriceMatcher(
            [
                {"shop": "奥康", "model": "A", "price": 80, "effective_date": "2026-01-01"},
                {"shop": "奥康", "model": "A", "price": 90, "effective_date": "2026-06-01"},
            ]
        )
        assert matcher.match("奥康", "A", "2026-03-01").price == 80
        assert matcher.match("奥康", "A", "2026-06-01").price == 90
        assert matcher.match("奥康", "A", "2026-12-31").price == 90
        before = matcher.match("奥康", "A", "2025-12-31")
        assert before.status == "not_effective"
        assert before.price is None

    def test_same_latest_date_conflict_requires_manual_choice(self):
        matcher = PriceMatcher(
            [
                {"shop": "奥康", "model": "DUP", "price": 80, "effective_date": "2026-01-01"},
                {"shop": "奥康", "model": "DUP", "price": 85, "effective_date": "2026-01-01"},
            ]
        )
        result = matcher.match("奥康", "DUP", "2026-12-14")
        assert result.status == "conflict"
        assert result.price is None
        assert len(result.candidates) == 2

    def test_same_price_duplicate_rows_are_not_conflict(self):
        matcher = PriceMatcher(
            [
                {"shop": "奥康", "model": "DUP", "price": 80, "effective_date": "2026-01-01"},
                {"shop": "奥康", "model": "DUP", "price": 80, "effective_date": "2026-01-01"},
            ]
        )
        result = matcher.match("奥康", "DUP", "2026-12-14")
        assert result.status == "matched"
        assert result.price == 80

    def test_shop_specific_not_effective_does_not_fall_back_to_global(self):
        matcher = PriceMatcher(
            [
                {"shop": "奥康", "model": "X", "price": 90, "effective_date": "2026-06-01"},
                {"shop": "", "model": "X", "price": 70, "effective_date": "2026-01-01"},
            ]
        )
        result = matcher.match("奥康", "X", "2026-03-01")
        assert result.status == "not_effective"
        assert result.price is None

    def test_helpers(self):
        assert normalize_shop("  奥康  ") == "奥康"
        assert is_global_shop("通用")
        assert is_global_shop("")
        assert is_global_shop("*")
        assert not is_global_shop("奥康")

    def test_case_sensitive_exact_match(self, matcher: PriceMatcher):
        result = matcher.match("奥康", "bg23569", "2026-12-14")
        assert result.status == "not_found"
