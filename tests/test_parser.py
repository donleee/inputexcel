from __future__ import annotations

import pytest

from modules.data_parser import (
    assess_record_fields,
    confidence_level,
    is_ignored_text,
    is_valid_model,
    normalize_ocr_text,
    normalize_quantity,
    parse_cell_text,
)
from modules.date_parser import (
    associate_dates,
    extract_dates,
    extract_inline_date,
    parse_date_cell,
)


class TestQuantity:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            (2, -2),
            (-2, -2),
            ("2", -2),
            ("-2", -2),
            ("+3", -3),
            (" 4 ", -4),
            ("－5", -5),
            ("−6", -6),
            (0, 0),
            ("abc", None),
            ("2.5", None),
            (None, None),
            (True, None),
        ],
    )
    def test_normalize_quantity(self, raw, expected):
        assert normalize_quantity(raw) == expected


class TestCellParsing:
    def test_single_record(self):
        parsed = parse_cell_text("82831=2")
        assert parsed.kind == "records"
        assert len(parsed.records) == 1
        record = parsed.records[0]
        assert record.model == "82831"
        assert record.quantity == -2
        assert record.issues == []

    def test_already_negative_not_double_negated(self):
        parsed = parse_cell_text("82831=-2")
        assert parsed.records[0].quantity == -2

    def test_alphanumeric_and_hyphen_model(self):
        parsed = parse_cell_text("CSM26801-1=3")
        assert parsed.records[0].model == "CSM26801-1"
        assert parsed.records[0].quantity == -3

    def test_multiline_multiple_records(self):
        parsed = parse_cell_text("BG23569=1\n8666=2")
        assert parsed.kind == "records"
        assert [(r.model, r.quantity) for r in parsed.records] == [
            ("BG23569", -1),
            ("8666", -2),
        ]
        assert [r.sub_index for r in parsed.records] == [0, 1]

    def test_same_line_multiple_records(self):
        parsed = parse_cell_text("82831=2 / 8666 = 1")
        assert [(r.model, r.quantity) for r in parsed.records] == [
            ("82831", -2),
            ("8666", -1),
        ]

    def test_fullwidth_equals(self):
        parsed = parse_cell_text("82831＝2")
        assert parsed.records[0].model == "82831"
        assert parsed.records[0].quantity == -2

    def test_no_equals_defaults_quantity_to_one(self):
        parsed = parse_cell_text("82831")
        assert parsed.kind == "records"
        assert parsed.records[0].model == "82831"
        assert parsed.records[0].quantity == -1
        assert parsed.records[0].issues == []

    def test_no_equals_numeric_model_three_digits(self):
        parsed = parse_cell_text("6330")
        assert parsed.kind == "records"
        assert parsed.records[0].model == "6330"
        assert parsed.records[0].quantity == -1

    def test_no_equals_with_trailing_slash(self):
        parsed = parse_cell_text("6007/")
        assert parsed.kind == "records"
        assert parsed.records[0].model == "6007"
        assert parsed.records[0].quantity == -1

    def test_no_equals_alphanumeric_model(self):
        parsed = parse_cell_text("CSM26801-1")
        assert parsed.kind == "records"
        assert parsed.records[0].model == "CSM26801-1"
        assert parsed.records[0].quantity == -1

    def test_no_equals_newline_separated_models(self):
        parsed = parse_cell_text("6330\n60253")
        assert parsed.kind == "records"
        assert [(r.model, r.quantity) for r in parsed.records] == [
            ("6330", -1),
            ("60253", -1),
        ]

    @pytest.mark.parametrize("text", ["37", "12.7", "12.24", "A"])
    def test_ambiguous_no_equals_stays_unresolved(self, text):
        parsed = parse_cell_text(text)
        assert parsed.kind == "unresolved"
        assert parsed.records[0].model is None
        assert parsed.records[0].quantity is None

    def test_quantity_sum_expression(self):
        parsed = parse_cell_text("557=2+1")
        assert parsed.kind == "records"
        assert len(parsed.records) == 1
        assert parsed.records[0].model == "557"
        assert parsed.records[0].quantity == -3
        assert parsed.records[0].raw_text == "557=2+1"
        assert parsed.records[0].issues == []

    def test_quantity_sum_expression_multiple_terms(self):
        parsed = parse_cell_text("6281 = 2 + 1 + 1")
        assert parsed.kind == "records"
        assert len(parsed.records) == 1
        assert parsed.records[0].quantity == -4

    def test_partial_model_only(self):
        parsed = parse_cell_text("82831=")
        assert parsed.kind == "unresolved"
        assert parsed.records[0].model == "82831"
        assert parsed.records[0].quantity is None
        assert "数量无法识别" in parsed.records[0].issues

    def test_partial_quantity_only(self):
        parsed = parse_cell_text("=2")
        assert parsed.kind == "unresolved"
        assert parsed.records[0].quantity == -2
        assert parsed.records[0].model is None

    def test_zero_quantity_flagged(self):
        parsed = parse_cell_text("82831=0")
        assert parsed.records[0].quantity == 0
        assert "数量不能为0" in parsed.records[0].issues

    def test_extra_unparsed_content_creates_review_row(self):
        parsed = parse_cell_text("82831=2 ???")
        assert parsed.kind == "records"
        assert len(parsed.records) == 2
        assert parsed.records[1].model is None
        assert "存在无法解析的额外内容" in parsed.records[1].issues

    @pytest.mark.parametrize("text", ["", "   ", "\n"])
    def test_blank(self, text):
        assert parse_cell_text(text).kind == "blank"

    @pytest.mark.parametrize("text", ["/", "\\", "X", "—", "／", "xxx", "无"])
    def test_ignored_symbols(self, text):
        assert parse_cell_text(text).kind == "ignored"

    @pytest.mark.parametrize("text", ["合计", "总计", "小计", "汇总"])
    def test_summary_labels_ignored(self, text):
        parsed = parse_cell_text(text)
        assert parsed.kind == "ignored"
        assert parsed.ignore_reason == "汇总行"

    def test_pure_summary_number_is_review_not_record(self):
        parsed = parse_cell_text("37")
        assert parsed.kind == "unresolved"
        assert parsed.records[0].model is None
        assert parsed.records[0].quantity is None

    def test_header_labels_ignored(self):
        assert is_ignored_text("日期")[0]
        assert parse_cell_text("备注").kind == "ignored"

    def test_normalize_ocr_text(self):
        assert normalize_ocr_text(" ８２８３１＝２ ") == "82831=2"
        assert normalize_ocr_text("A—B") == "A-B"

    def test_model_validation(self):
        assert is_valid_model("BG23569")
        assert is_valid_model("CSM26801-1")
        assert is_valid_model("82831")
        assert is_valid_model("QZ26609退")
        assert is_valid_model("YSX12668退")
        assert is_valid_model("A")
        assert not is_valid_model("")
        assert not is_valid_model("A B")
        assert not is_valid_model("-ABC")
        assert not is_valid_model("A" * 41)
        assert not is_valid_model("退")

    def test_model_with_chinese_suffix(self):
        parsed = parse_cell_text("QZ26609退=1")
        assert parsed.kind == "records"
        assert parsed.records[0].model == "QZ26609退"
        assert parsed.records[0].quantity == -1
        assert parsed.records[0].issues == []


class TestRecordAssessment:
    def test_valid_return_record(self):
        assert assess_record_fields("2026-12-14", "82831", -2, 85) == []

    def test_positive_quantity_invalid_for_export(self):
        issues = assess_record_fields("2026-12-14", "82831", 2, 85)
        assert "退货数量必须为负数" in issues

    def test_missing_fields(self):
        issues = assess_record_fields(None, "", None, None)
        assert {"缺少日期", "缺少型号", "缺少数量", "未匹配单价"} <= set(issues)

    def test_invalid_date_and_price(self):
        issues = assess_record_fields("2026-13-40", "82831", -1, -5)
        assert "日期格式无效" in issues
        assert "单价无效" in issues

    def test_confidence_levels(self):
        assert confidence_level(0.985) == "high"
        assert confidence_level(0.95) == "medium"
        assert confidence_level(0.899) == "low"


class TestDateParsing:
    def test_extract_chinese_full_and_short(self):
        assert extract_dates("2026年12月14日", 2025)[0].iso == "2026-12-14"
        short = extract_dates("12月14日", 2026)
        assert short[0].iso == "2026-12-14"
        assert short[0].year_inferred is True

    def test_extract_numeric_formats(self):
        assert extract_dates("12/14", 2026)[0].iso == "2026-12-14"
        assert extract_dates("2026-12-15", 2026)[0].iso == "2026-12-15"
        assert extract_dates("12.14", 2026)[0].iso == "2026-12-14"

    def test_invalid_date_not_returned(self):
        assert extract_dates("13月40日", 2026) == []
        assert extract_dates("2月30日", 2026) == []

    def test_bare_four_digits_not_guessed_as_date(self):
        assert extract_dates("1214", 2026) == []

    def test_model_not_misread_as_date(self):
        assert extract_dates("CSM26801-1=3", 2026) == []

    def test_parse_date_cell(self):
        result = parse_date_cell("12月14日", 2026)
        assert result.is_date_cell
        assert result.date_value == "2026-12-14"

    def test_date_cell_with_prefix_label(self):
        result = parse_date_cell("日期：12月14日", 2026)
        assert result.is_date_cell
        assert result.date_value == "2026-12-14"

    def test_date_plus_record_is_not_date_cell(self):
        result = parse_date_cell("12月14日 82831=2", 2026)
        assert not result.is_date_cell

    def test_two_dates_not_auto_date_cell(self):
        result = parse_date_cell("12月14日 12月15日", 2026)
        assert not result.is_date_cell

    def test_inline_date_extraction(self):
        assert extract_inline_date("12月14日 82831=2", 2026) == "2026-12-14"


class TestDateAssociation:
    def test_column_header_dates(self):
        cells = [
            {"cell_id": "h0", "row": 0, "col": 0, "text": "12月14日", "is_data": False},
            {"cell_id": "h1", "row": 0, "col": 1, "text": "12月15日", "is_data": False},
            {"cell_id": "d0", "row": 1, "col": 0, "text": "82831=2", "is_data": True},
            {"cell_id": "d1", "row": 1, "col": 1, "text": "82511=3", "is_data": True},
            {"cell_id": "d2", "row": 2, "col": 0, "text": "8666=1", "is_data": True},
        ]
        result = associate_dates(cells, 2026)
        assert result["h0"] == "2026-12-14"
        assert result["h1"] == "2026-12-15"
        assert result["d0"] == "2026-12-14"
        assert result["d1"] == "2026-12-15"
        assert result["d2"] == "2026-12-14"

    def test_merged_header_spans_columns(self):
        cells = [
            {
                "cell_id": "h0",
                "row": 0,
                "col": 0,
                "col_span": 2,
                "text": "12月14日",
                "is_data": False,
            },
            {"cell_id": "d0", "row": 1, "col": 0, "text": "82831=2", "is_data": True},
            {"cell_id": "d1", "row": 1, "col": 1, "text": "8666=2", "is_data": True},
        ]
        result = associate_dates(cells, 2026)
        assert result["d0"] == "2026-12-14"
        assert result["d1"] == "2026-12-14"

    def test_section_header_row_propagates(self):
        cells = [
            {"cell_id": "s0", "row": 0, "col": 0, "text": "12月14日", "is_data": False},
            {"cell_id": "d0", "row": 1, "col": 0, "text": "82831=2", "is_data": True},
            {"cell_id": "d1", "row": 1, "col": 1, "text": "8666=2", "is_data": True},
            {"cell_id": "s1", "row": 2, "col": 0, "text": "12月15日", "is_data": False},
            {"cell_id": "d2", "row": 3, "col": 0, "text": "82511=3", "is_data": True},
            {"cell_id": "d3", "row": 3, "col": 1, "text": "KD8818=1", "is_data": True},
        ]
        result = associate_dates(cells, 2026)
        assert result["d0"] == "2026-12-14"
        assert result["d1"] == "2026-12-14"
        assert result["d2"] == "2026-12-15"
        assert result["d3"] == "2026-12-15"

    def test_row_local_date_column(self):
        cells = [
            {"cell_id": "h0", "row": 0, "col": 0, "text": "日期", "is_data": False},
            {"cell_id": "h1", "row": 0, "col": 1, "text": "货号", "is_data": False},
            {"cell_id": "d0", "row": 1, "col": 0, "text": "12月14日", "is_data": False},
            {"cell_id": "d1", "row": 1, "col": 1, "text": "82831=2", "is_data": True},
            {"cell_id": "d2", "row": 2, "col": 0, "text": "12月15日", "is_data": False},
            {"cell_id": "d3", "row": 2, "col": 1, "text": "82511=3", "is_data": True},
        ]
        result = associate_dates(cells, 2026)
        assert result["d1"] == "2026-12-14"
        assert result["d3"] == "2026-12-15"

    def test_merged_left_date_row_span(self):
        cells = [
            {
                "cell_id": "d0",
                "row": 0,
                "col": 0,
                "row_span": 4,
                "text": "12月10日",
                "is_data": False,
            },
            {"cell_id": "m0", "row": 0, "col": 1, "text": "BG23569=3", "is_data": True},
            {"cell_id": "m1", "row": 1, "col": 1, "text": "CSM26801-1=4", "is_data": True},
            {"cell_id": "m2", "row": 2, "col": 1, "text": "KD8818=3", "is_data": True},
            {"cell_id": "m3", "row": 3, "col": 1, "text": "HM8216=1", "is_data": True},
        ]
        result = associate_dates(cells, 2026)
        assert result["m0"] == "2026-12-10"
        assert result["m1"] == "2026-12-10"
        assert result["m2"] == "2026-12-10"
        assert result["m3"] == "2026-12-10"

    def test_blank_left_date_cells_inherit_previous_date(self):
        cells = [
            {"cell_id": "d0", "row": 0, "col": 0, "text": "12月10日", "is_data": False},
            {"cell_id": "m0", "row": 0, "col": 1, "text": "BG23569=3", "is_data": True},
            {"cell_id": "b1", "row": 1, "col": 0, "text": "", "is_data": False},
            {"cell_id": "m1", "row": 1, "col": 1, "text": "CSM26801-1=4", "is_data": True},
            {"cell_id": "d2", "row": 2, "col": 0, "text": "12月11日", "is_data": False},
            {"cell_id": "m2", "row": 2, "col": 1, "text": "KD8818=3", "is_data": True},
            {"cell_id": "m3", "row": 3, "col": 1, "text": "HM8216=1", "is_data": True},
        ]
        result = associate_dates(cells, 2026)
        assert result["m0"] == "2026-12-10"
        assert result["m1"] == "2026-12-10"
        assert result["m2"] == "2026-12-11"
        assert result["m3"] == "2026-12-11"

    def test_conflicting_merged_dates_are_not_guessed(self):
        cells = [
            {
                "cell_id": "d0",
                "row": 0,
                "col": 0,
                "row_span": 3,
                "text": "12月10日",
                "is_data": False,
            },
            {"cell_id": "d1", "row": 1, "col": 0, "text": "12月11日", "is_data": False},
            {"cell_id": "m0", "row": 1, "col": 1, "text": "BG23569=3", "is_data": True},
        ]
        result = associate_dates(cells, 2026)
        assert result["m0"] is None

    def test_top_header_band_dates(self):
        cells = [
            {
                "cell_id": "band0",
                "row": -1,
                "col": 0,
                "text": "12月14日",
                "is_data": False,
                "is_header_band": True,
            },
            {
                "cell_id": "band1",
                "row": -1,
                "col": 1,
                "text": "12月15日",
                "is_data": False,
                "is_header_band": True,
            },
            {"cell_id": "d0", "row": 0, "col": 0, "text": "82831=2", "is_data": True},
            {"cell_id": "d1", "row": 0, "col": 1, "text": "82511=3", "is_data": True},
        ]
        result = associate_dates(cells, 2026)
        assert result["d0"] == "2026-12-14"
        assert result["d1"] == "2026-12-15"

    def test_missing_or_invalid_date_leaves_none(self):
        cells = [
            {"cell_id": "h0", "row": 0, "col": 0, "text": "13月40日", "is_data": False},
            {"cell_id": "d0", "row": 1, "col": 0, "text": "82831=2", "is_data": True},
        ]
        result = associate_dates(cells, 2026)
        assert result["d0"] is None
