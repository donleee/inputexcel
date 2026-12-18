from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from storage import (
    add_export_log,
    add_manual_recognition,
    apply_recognition_change,
    count_products,
    create_image,
    find_image_by_hash,
    get_image,
    get_recognition,
    init_db,
    list_cells,
    list_corrections,
    list_export_logs,
    list_images,
    list_products,
    list_recognitions,
    log_correction,
    replace_image_cells_and_recognitions,
    replace_products,
    update_image,
)


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    path = tmp_path / "db" / "test.db"
    init_db(path)
    return path


def make_cell(cell_id: str = "r00c00", row: int = 0, col: int = 0) -> dict:
    return {
        "cell_id": cell_id,
        "date": "2026-12-14",
        "row_index": row,
        "col_index": col,
        "row_span": 1,
        "col_span": 1,
        "coordinates": [10, 20, 100, 80],
        "cell_path": f"cells/{cell_id}.png",
        "raw_text": "82831=2",
        "confidence": 0.99,
        "is_header": False,
    }


def make_recognition(cell_id: str = "r00c00", row: int = 0, col: int = 0) -> dict:
    return {
        "cell_id": cell_id,
        "date": "2026-12-14",
        "model": "82831",
        "quantity": -2,
        "price": 85.0,
        "price_source": "auto",
        "raw_text": "82831=2",
        "confidence": 0.99,
        "coordinates": [10, 20, 100, 80],
        "cell_path": f"cells/{cell_id}.png",
        "row_index": row,
        "col_index": col,
        "sub_index": 0,
        "status": "pending",
        "issues": [],
        "is_deleted": 0,
    }


def test_schema_tables_created(db_path: Path):
    connection = sqlite3.connect(str(db_path))
    try:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
    finally:
        connection.close()
    assert {
        "images",
        "cells",
        "recognition",
        "products",
        "corrections",
        "export_logs",
    } <= tables


def test_create_image_duplicate_hash_preserves_first(db_path: Path):
    first, created_first = create_image(
        db_path,
        image_path="uploads/a.png",
        image_hash="hash-1",
        original_filename="a.png",
        shop="奥康",
        width=1000,
        height=800,
        blur_score=120.5,
        warnings=["提示一"],
    )
    second, created_second = create_image(
        db_path,
        image_path="uploads/b.png",
        image_hash="hash-1",
        original_filename="b.png",
        shop="犀牛世佳",
    )
    assert created_first is True
    assert created_second is False
    assert first["id"] == second["id"]
    assert first["warnings"] == ["提示一"]
    assert find_image_by_hash(db_path, "hash-1")["id"] == first["id"]
    assert len(list_images(db_path)) == 1

    updated = update_image(
        db_path,
        first["id"],
        {"shop": "犀牛世佳", "status": "processed", "warnings": []},
    )
    assert updated["shop"] == "犀牛世佳"
    assert updated["status"] == "processed"
    assert get_image(db_path, first["id"])["warnings"] == []


def test_replace_cells_and_recognitions_allows_re_recognition(db_path: Path):
    image, _ = create_image(
        db_path, "uploads/a.png", "hash-2", "a.png", "奥康", 1000, 800, 100.0
    )
    cells = [make_cell("r00c00"), make_cell("r00c01", 0, 1)]
    recognitions = [
        make_recognition("r00c00"),
        {**make_recognition("r00c01", 0, 1), "model": "8666", "sub_index": 1},
    ]
    inserted = replace_image_cells_and_recognitions(
        db_path,
        image["id"],
        cells,
        recognitions,
        {"status": "processed", "processed_path": "processed/a.png"},
    )
    assert inserted == 2
    stored_cells = list_cells(db_path, image["id"])
    assert len(stored_cells) == 2
    assert stored_cells[0]["coordinates"] == [10, 20, 100, 80]
    assert stored_cells[0]["is_empty"] == 0
    stored = list_recognitions(db_path, image_id=image["id"])
    assert len(stored) == 2
    assert stored[0]["shop"] == "奥康"
    assert stored[0]["issues"] == []
    assert get_image(db_path, image["id"])["status"] == "processed"

    apply_recognition_change(
        db_path, stored[0]["id"], {"status": "confirmed", "issues": []}
    )
    replace_image_cells_and_recognitions(
        db_path,
        image["id"],
        [make_cell()],
        [{**make_recognition(), "status": "confirmed", "issues": []}],
    )
    assert len(list_cells(db_path, image["id"])) == 1
    replaced = list_recognitions(db_path, image_id=image["id"])
    assert len(replaced) == 1
    assert replaced[0]["status"] == "confirmed"


def test_init_db_migrates_cells_is_empty_column(tmp_path: Path):
    path = tmp_path / "legacy.db"
    connection = sqlite3.connect(str(path))
    try:
        connection.execute(
            """
            CREATE TABLE cells (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                image_id INTEGER NOT NULL,
                cell_id TEXT NOT NULL,
                "date" TEXT,
                row_index INTEGER NOT NULL,
                col_index INTEGER NOT NULL,
                row_span INTEGER NOT NULL DEFAULT 1,
                col_span INTEGER NOT NULL DEFAULT 1,
                coordinates TEXT NOT NULL DEFAULT '[]',
                cell_path TEXT,
                raw_text TEXT NOT NULL DEFAULT '',
                confidence REAL,
                is_header INTEGER NOT NULL DEFAULT 0,
                UNIQUE(image_id, cell_id)
            )
            """
        )
        connection.execute(
            """
            INSERT INTO cells (
                image_id, cell_id, row_index, col_index,
                coordinates, raw_text, confidence
            ) VALUES (1, 'r00c00', 0, 0, '[10,20,100,80]', '82831=2', 0.95)
            """
        )
        connection.execute(
            """
            INSERT INTO cells (
                image_id, cell_id, row_index, col_index,
                coordinates, raw_text, confidence
            ) VALUES (1, 'r00c01', 0, 1, '[100,20,200,80]', '', 0)
            """
        )
        connection.commit()
    finally:
        connection.close()

    init_db(path)

    connection = sqlite3.connect(str(path))
    try:
        columns = {
            row[1] for row in connection.execute("PRAGMA table_info(cells)")
        }
        assert "is_empty" in columns
        rows = connection.execute(
            "SELECT cell_id, is_empty FROM cells ORDER BY cell_id"
        ).fetchall()
    finally:
        connection.close()
    assert rows == [("r00c00", 0), ("r00c01", 1)]

    stored = list_cells(path, 1)
    assert [cell["is_empty"] for cell in stored] == [0, 1]


def test_changes_corrections_and_manual_add(db_path: Path):
    image, _ = create_image(
        db_path, "uploads/a.png", "hash-3", "a.png", "奥康", 1000, 800, 100.0
    )
    replace_image_cells_and_recognitions(
        db_path,
        image["id"],
        [make_cell()],
        [make_recognition()],
        {"status": "processed"},
    )
    record = list_recognitions(db_path, image_id=image["id"])[0]
    updated = apply_recognition_change(
        db_path,
        record["id"],
        {
            "model": "82831",
            "date": "2026-12-14",
            "status": "confirmed",
            "issues": [],
        },
        [
            {
                "field": "status",
                "original_value": "pending",
                "corrected_value": "confirmed",
                "action": "confirm",
            },
            {
                "field": "model",
                "original_value": "8283",
                "corrected_value": "82831",
                "action": "edit",
            },
        ],
    )
    assert updated["status"] == "confirmed"
    history = list_corrections(db_path, recognition_id=record["id"])
    assert len(history) == 2
    assert history[0]["field"] == "model"
    assert history[1]["action"] == "confirm"

    manual = add_manual_recognition(
        db_path,
        image["id"],
        {
            **make_recognition("manual_1"),
            "status": "confirmed",
            "confidence": 1.0,
            "raw_text": "人工补录",
        },
        [
            {
                "field": "record",
                "original_value": "",
                "corrected_value": "manual",
                "action": "add",
            }
        ],
    )
    assert manual["cell_id"] == "manual_1"
    assert manual["status"] == "confirmed"
    assert any(
        item["action"] == "add"
        for item in list_corrections(db_path, recognition_id=manual["id"])
    )
    log_correction(db_path, manual["id"], "note", "a", "b", action="edit")
    assert len(list_corrections(db_path, recognition_id=manual["id"])) == 2


def test_filtering_deletion_and_statuses(db_path: Path):
    image, _ = create_image(db_path, "uploads/a.png", "hash-4", "a.png", "奥康")
    replace_image_cells_and_recognitions(
        db_path,
        image["id"],
        [make_cell("c1"), make_cell("c2", 0, 1), make_cell("c3", 1, 0)],
        [
            make_recognition("c1"),
            {**make_recognition("c2", 0, 1), "status": "ignored"},
            {**make_recognition("c3", 1, 0), "status": "needs_review"},
        ],
    )
    all_records = list_recognitions(db_path, image_id=image["id"])
    assert len(all_records) == 3
    assert len(list_recognitions(db_path, image_id=image["id"], include_ignored=False)) == 2
    assert len(list_recognitions(db_path, statuses=["needs_review"])) == 1
    assert len(list_recognitions(db_path, shop="其他")) == 0

    apply_recognition_change(db_path, all_records[0]["id"], {"is_deleted": 1})
    assert len(list_recognitions(db_path, image_id=image["id"])) == 2
    assert len(list_recognitions(db_path, image_id=image["id"], include_deleted=True)) == 3
    assert get_recognition(db_path, all_records[0]["id"])["is_deleted"] == 1


def test_products_and_export_logs(db_path: Path):
    assert count_products(db_path) == 0
    entries = [
        {"shop": "奥康", "model": "82831", "price": 85, "effective_date": "2026-01-01"},
        {"shop": "", "model": "GLOBAL", "price": 10, "effective_date": None},
    ]
    assert replace_products(db_path, entries) == 2
    assert count_products(db_path) == 2
    products = list_products(db_path)
    assert [item["model"] for item in products] == ["GLOBAL", "82831"]
    assert replace_products(db_path, entries[:1]) == 1
    assert count_products(db_path) == 1

    log_id = add_export_log(
        db_path, "exports/退货明细_奥康_20261217.xlsx", 5, "奥康", "退货明细_奥康_20261217.xlsx"
    )
    assert log_id > 0
    logs = list_export_logs(db_path)
    assert len(logs) == 1
    assert logs[0]["record_count"] == 5
    assert logs[0]["shop"] == "奥康"


def test_invalid_update_field_rejected(db_path: Path):
    image, _ = create_image(db_path, "uploads/a.png", "hash-5", "a.png", "奥康")
    with pytest.raises(ValueError):
        update_image(db_path, image["id"], {"not_a_column": 1})
    with pytest.raises(ValueError):
        apply_recognition_change(db_path, 1, {"not_a_column": 1})
