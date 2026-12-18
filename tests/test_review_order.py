from __future__ import annotations

from modules.review_order import sort_records_for_review, suggest_manual_record_date


def _record(
    model: str,
    left: float,
    top: float,
    *,
    width: float = 100,
    height: float = 20,
) -> dict:
    return {
        "model": model,
        "coordinates": [left, top, left + width, top + height],
    }


def test_column_first_order_handles_slanted_columns_and_shuffled_input():
    records = [
        _record("右2", 456, 520),
        _record("左2", 256, 520),
        _record("右1", 500, 300),
        _record("左1", 300, 300),
        _record("右3", 412, 740),
        _record("左3", 212, 740),
    ]
    ordered = sort_records_for_review(records)
    assert [item["model"] for item in ordered] == [
        "左1",
        "左2",
        "左3",
        "右1",
        "右2",
        "右3",
    ]


def test_missing_coordinates_go_last_and_keep_original_order():
    positioned = _record("有坐标", 100, 100)
    manual_one = {"model": "补录一", "coordinates": []}
    manual_two = {"model": "补录二", "coordinates": None}
    ordered = sort_records_for_review(
        [manual_one, positioned, manual_two]
    )
    assert [item["model"] for item in ordered] == [
        "有坐标",
        "补录一",
        "补录二",
    ]


def test_single_column_and_single_row_fall_back_naturally():
    vertical = [_record("下", 120, 400), _record("上", 120, 100)]
    assert [
        item["model"] for item in sort_records_for_review(vertical)
    ] == ["上", "下"]

    horizontal = [
        _record("右", 400, 100),
        _record("左", 100, 100),
        _record("中", 250, 100),
    ]
    assert [
        item["model"] for item in sort_records_for_review(horizontal)
    ] == ["左", "中", "右"]


def test_no_coordinates_preserves_input_order():
    records = [
        {"model": "第一条", "coordinates": None},
        {"model": "第二条"},
    ]
    assert sort_records_for_review(records) == records


def _manual_record(
    model: str,
    record_id: int,
    *,
    after: str | int | None = None,
    created_time: str = "",
) -> dict:
    return {
        "id": record_id,
        "model": model,
        "coordinates": [],
        "row_index": None,
        "col_index": -1 if after == "start" else after,
        "created_time": created_time,
    }


def test_manual_records_can_be_inserted_at_start_and_after_anchor():
    records = [
        _manual_record("补录后", 20, after=10, created_time="2026-12-17T10:00:00"),
        _record("右", 300, 100),
        _manual_record("补录最前", 30, after="start"),
        {**_record("左", 100, 100), "id": 10},
    ]
    ordered = sort_records_for_review(records)
    assert [item["model"] for item in ordered] == [
        "补录最前",
        "左",
        "补录后",
        "右",
    ]


def test_manual_records_after_same_anchor_sort_stably():
    records = [
        _manual_record(
            "后补",
            22,
            after=10,
            created_time="2026-12-17T10:00:02",
        ),
        _manual_record(
            "先补",
            21,
            after=10,
            created_time="2026-12-17T10:00:01",
        ),
        {**_record("锚点", 100, 100), "id": 10},
    ]
    ordered = sort_records_for_review(records)
    assert [item["model"] for item in ordered] == ["锚点", "先补", "后补"]


def test_nested_manual_anchor_inserts_child_subtree():
    records = [
        _manual_record(
            "第二层",
            32,
            after=31,
            created_time="2026-12-17T10:00:02",
        ),
        _manual_record(
            "第一层",
            31,
            after=10,
            created_time="2026-12-17T10:00:01",
        ),
        {**_record("锚点", 100, 100), "id": 10},
        _record("后续", 300, 100),
    ]
    ordered = sort_records_for_review(records)
    assert [item["model"] for item in ordered] == [
        "锚点",
        "第一层",
        "第二层",
        "后续",
    ]


def test_missing_manual_anchor_and_legacy_records_go_last():
    records = [
        _manual_record("锚点缺失", 41, after=999),
        {**_record("锚点", 100, 100), "id": 10},
        _manual_record("旧补录", 42),
        _record("后续", 300, 100),
    ]
    ordered = sort_records_for_review(records)
    assert [item["model"] for item in ordered] == [
        "锚点",
        "后续",
        "旧补录",
        "锚点缺失",
    ]


def test_ignored_anchor_falls_back_to_end():
    records = [
        _manual_record("插在忽略项后", 51, after=10),
        {
            **_record("已忽略", 100, 100),
            "id": 10,
            "status": "ignored",
        },
        {**_record("后续", 300, 100), "id": 11},
    ]
    ordered = sort_records_for_review(records)
    assert [item["model"] for item in ordered] == [
        "已忽略",
        "后续",
        "插在忽略项后",
    ]


def test_manual_date_prefers_anchor_and_falls_back_to_last_active_date():
    records = [
        {"id": 1, "date": "2026-12-14", "status": "confirmed"},
        {"id": 2, "date": "2026-12-15", "status": "needs_review"},
        {"id": 3, "date": "", "status": "needs_review"},
        {"id": 4, "date": "2026-12-16", "status": "ignored"},
        {"id": 5, "date": "2026-12-17", "status": "confirmed", "is_deleted": 1},
    ]

    assert suggest_manual_record_date(records, preferred_record_id=1) == "2026-12-14"
    assert suggest_manual_record_date(records, preferred_record_id=3) == "2026-12-15"
    assert suggest_manual_record_date(records) == "2026-12-15"


def test_manual_date_is_empty_when_no_active_record_has_a_valid_date():
    records = [
        {"id": 1, "date": "", "status": "needs_review"},
        {"id": 2, "date": "2026-12-16", "status": "ignored"},
    ]

    assert suggest_manual_record_date(records) == ""
