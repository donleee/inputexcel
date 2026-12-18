from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Iterator


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS images (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    image_path TEXT NOT NULL,
    image_hash TEXT NOT NULL UNIQUE,
    upload_time TEXT NOT NULL,
    original_filename TEXT NOT NULL DEFAULT '',
    processed_path TEXT,
    shop TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'uploaded',
    width INTEGER,
    height INTEGER,
    blur_score REAL,
    warnings TEXT NOT NULL DEFAULT '[]',
    error_message TEXT,
    processed_time TEXT
);

CREATE TABLE IF NOT EXISTS cells (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    image_id INTEGER NOT NULL REFERENCES images(id) ON DELETE CASCADE,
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
    is_empty INTEGER NOT NULL DEFAULT 0,
    UNIQUE(image_id, cell_id)
);

CREATE TABLE IF NOT EXISTS recognition (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    image_id INTEGER NOT NULL REFERENCES images(id) ON DELETE CASCADE,
    cell_id TEXT NOT NULL,
    "date" TEXT,
    model TEXT,
    quantity INTEGER,
    price REAL,
    price_source TEXT,
    raw_text TEXT NOT NULL DEFAULT '',
    confidence REAL NOT NULL DEFAULT 0,
    coordinates TEXT NOT NULL DEFAULT '[]',
    cell_path TEXT,
    row_index INTEGER,
    col_index INTEGER,
    sub_index INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'needs_review',
    issues TEXT NOT NULL DEFAULT '[]',
    is_deleted INTEGER NOT NULL DEFAULT 0,
    created_time TEXT NOT NULL,
    updated_time TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    shop TEXT NOT NULL DEFAULT '',
    model TEXT NOT NULL,
    price REAL NOT NULL,
    effective_date TEXT
);

CREATE TABLE IF NOT EXISTS corrections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    recognition_id INTEGER NOT NULL,
    field TEXT NOT NULL DEFAULT '',
    original_value TEXT,
    corrected_value TEXT,
    action TEXT NOT NULL DEFAULT 'edit',
    correction_time TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS export_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    export_path TEXT NOT NULL,
    export_time TEXT NOT NULL,
    record_count INTEGER NOT NULL,
    shop TEXT NOT NULL DEFAULT '',
    filename TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_cells_image ON cells(image_id);
CREATE INDEX IF NOT EXISTS idx_recognition_image ON recognition(image_id);
CREATE INDEX IF NOT EXISTS idx_recognition_status ON recognition(status);
CREATE INDEX IF NOT EXISTS idx_corrections_recognition ON corrections(recognition_id);
CREATE INDEX IF NOT EXISTS idx_products_model ON products(model);
"""


def now_iso() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


@contextmanager
def connect(db_path: Path | str) -> Iterator[sqlite3.Connection]:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(str(path), timeout=30)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def init_db(db_path: Path | str) -> None:
    with connect(db_path) as connection:
        connection.executescript(SCHEMA_SQL)
        _apply_schema_migrations(connection)


def _apply_schema_migrations(connection: sqlite3.Connection) -> None:
    cell_columns = {
        row[1] for row in connection.execute("PRAGMA table_info(cells)")
    }
    if "is_empty" not in cell_columns:
        connection.execute(
            "ALTER TABLE cells ADD COLUMN is_empty INTEGER NOT NULL DEFAULT 0"
        )
        connection.execute(
            """
            UPDATE cells
            SET is_empty = 1
            WHERE COALESCE(raw_text, '') = ''
              AND COALESCE(confidence, 0) = 0
            """
        )


def _decode_json(value: Any, default: Any) -> Any:
    if value is None or value == "":
        return default
    if not isinstance(value, str):
        return value
    try:
        return json.loads(value)
    except (json.JSONDecodeError, TypeError):
        return default


def _encode_json(value: Any, default: Any) -> str:
    if value is None:
        value = default
    return json.dumps(value, ensure_ascii=False)


def _stringify(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list, tuple)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def _image_row(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    data = dict(row)
    data["warnings"] = _decode_json(data.get("warnings"), [])
    return data


def _cell_row(row: sqlite3.Row) -> dict[str, Any]:
    data = dict(row)
    data["coordinates"] = _decode_json(data.get("coordinates"), [])
    data["is_empty"] = int(data.get("is_empty") or 0)
    return data


def _recognition_row(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    data = dict(row)
    data["issues"] = _decode_json(data.get("issues"), [])
    data["coordinates"] = _decode_json(data.get("coordinates"), [])
    data["is_deleted"] = int(data.get("is_deleted") or 0)
    return data


def find_image_by_hash(db_path: Path | str, image_hash: str) -> dict[str, Any] | None:
    with connect(db_path) as connection:
        row = connection.execute(
            "SELECT * FROM images WHERE image_hash = ?", (image_hash,)
        ).fetchone()
    return _image_row(row)


def create_image(
    db_path: Path | str,
    image_path: Path | str,
    image_hash: str,
    original_filename: str,
    shop: str,
    width: int | None = None,
    height: int | None = None,
    blur_score: float | None = None,
    warnings: list[str] | None = None,
    status: str = "uploaded",
) -> tuple[dict[str, Any], bool]:
    with connect(db_path) as connection:
        existing = connection.execute(
            "SELECT * FROM images WHERE image_hash = ?", (image_hash,)
        ).fetchone()
        if existing is not None:
            return _image_row(existing), False
        cursor = connection.execute(
            """
            INSERT INTO images (
                image_path, image_hash, upload_time, original_filename,
                shop, status, width, height, blur_score, warnings
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(image_path),
                image_hash,
                now_iso(),
                original_filename,
                shop,
                status,
                width,
                height,
                blur_score,
                _encode_json(warnings or [], []),
            ),
        )
        row = connection.execute(
            "SELECT * FROM images WHERE id = ?", (cursor.lastrowid,)
        ).fetchone()
    return _image_row(row), True


def get_image(db_path: Path | str, image_id: int) -> dict[str, Any] | None:
    with connect(db_path) as connection:
        row = connection.execute(
            "SELECT * FROM images WHERE id = ?", (int(image_id),)
        ).fetchone()
    return _image_row(row)


def list_images(db_path: Path | str, shop: str | None = None) -> list[dict[str, Any]]:
    where = ""
    params: list[Any] = []
    if shop is not None:
        where = "WHERE i.shop = ?"
        params.append(shop)
    query = f"""
        SELECT i.*,
            (SELECT COUNT(*) FROM recognition r
             WHERE r.image_id = i.id AND r.is_deleted = 0 AND r.status != 'ignored') AS record_count,
            (SELECT COUNT(*) FROM recognition r
             WHERE r.image_id = i.id AND r.is_deleted = 0 AND r.status = 'pending') AS pending_count,
            (SELECT COUNT(*) FROM recognition r
             WHERE r.image_id = i.id AND r.is_deleted = 0 AND r.status = 'needs_review') AS needs_review_count,
            (SELECT COUNT(*) FROM recognition r
             WHERE r.image_id = i.id AND r.is_deleted = 0 AND r.status = 'confirmed') AS confirmed_count,
            (SELECT COUNT(*) FROM recognition r
             WHERE r.image_id = i.id AND (r.is_deleted = 1 OR r.status = 'ignored')) AS ignored_count
        FROM images i
        {where}
        ORDER BY i.id DESC
    """
    with connect(db_path) as connection:
        rows = connection.execute(query, params).fetchall()
    return [_image_row(row) for row in rows]


_IMAGE_UPDATE_FIELDS = {
    "processed_path",
    "shop",
    "status",
    "width",
    "height",
    "blur_score",
    "warnings",
    "error_message",
    "processed_time",
}


def update_image(
    db_path: Path | str,
    image_id: int,
    fields: dict[str, Any],
    *,
    connection: sqlite3.Connection | None = None,
) -> dict[str, Any] | None:
    updates: dict[str, Any] = {}
    for key, value in fields.items():
        if key not in _IMAGE_UPDATE_FIELDS:
            raise ValueError(f"不允许更新图片字段：{key}")
        if key == "warnings":
            updates[key] = _encode_json(value, [])
        else:
            updates[key] = value
    if not updates:
        return get_image(db_path, image_id)
    assignments = ", ".join(f"{key} = ?" for key in updates)
    params = list(updates.values()) + [int(image_id)]
    if connection is not None:
        connection.execute(
            f"UPDATE images SET {assignments} WHERE id = ?", params
        )
        row = connection.execute(
            "SELECT * FROM images WHERE id = ?", (int(image_id),)
        ).fetchone()
        return _image_row(row)
    with connect(db_path) as local_connection:
        local_connection.execute(
            f"UPDATE images SET {assignments} WHERE id = ?", params
        )
        row = local_connection.execute(
            "SELECT * FROM images WHERE id = ?", (int(image_id),)
        ).fetchone()
    return _image_row(row)


def replace_image_cells_and_recognitions(
    db_path: Path | str,
    image_id: int,
    cells: Iterable[dict[str, Any]],
    recognitions: Iterable[dict[str, Any]],
    image_fields: dict[str, Any] | None = None,
) -> int:
    with connect(db_path) as connection:
        connection.execute(
            """
            DELETE FROM corrections
            WHERE recognition_id IN (
                SELECT id FROM recognition WHERE image_id = ?
            )
            """,
            (int(image_id),),
        )
        connection.execute("DELETE FROM cells WHERE image_id = ?", (int(image_id),))
        connection.execute(
            "DELETE FROM recognition WHERE image_id = ?", (int(image_id),)
        )
        for cell in cells:
            connection.execute(
                """
                INSERT INTO cells (
                    image_id, cell_id, "date", row_index, col_index, row_span, col_span,
                    coordinates, cell_path, raw_text, confidence, is_header, is_empty
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    int(image_id),
                    str(cell["cell_id"]),
                    cell.get("date"),
                    int(cell.get("row_index", 0)),
                    int(cell.get("col_index", 0)),
                    int(cell.get("row_span", 1)),
                    int(cell.get("col_span", 1)),
                    _encode_json(cell.get("coordinates"), []),
                    cell.get("cell_path"),
                    cell.get("raw_text") or "",
                    cell.get("confidence"),
                    1 if cell.get("is_header") else 0,
                    1 if cell.get("is_empty") else 0,
                ),
            )
        inserted = 0
        for record in recognitions:
            _insert_recognition(connection, image_id, record)
            inserted += 1
        if image_fields:
            updates: dict[str, Any] = {}
            for key, value in image_fields.items():
                if key not in _IMAGE_UPDATE_FIELDS:
                    raise ValueError(f"不允许更新图片字段：{key}")
                updates[key] = _encode_json(value, []) if key == "warnings" else value
            if updates:
                assignments = ", ".join(f"{key} = ?" for key in updates)
                connection.execute(
                    f"UPDATE images SET {assignments} WHERE id = ?",
                    list(updates.values()) + [int(image_id)],
                )
    return inserted


def _insert_recognition(
    connection: sqlite3.Connection,
    image_id: int,
    record: dict[str, Any],
) -> int:
    timestamp = now_iso()
    cursor = connection.execute(
        """
        INSERT INTO recognition (
            image_id, cell_id, "date", model, quantity, price, price_source,
            raw_text, confidence, coordinates, cell_path, row_index, col_index,
            sub_index, status, issues, is_deleted, created_time, updated_time
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            int(image_id),
            str(record.get("cell_id") or "manual"),
            record.get("date"),
            record.get("model"),
            record.get("quantity"),
            record.get("price"),
            record.get("price_source"),
            record.get("raw_text") or "",
            float(record.get("confidence") or 0.0),
            _encode_json(record.get("coordinates"), []),
            record.get("cell_path"),
            record.get("row_index"),
            record.get("col_index"),
            int(record.get("sub_index", 0) or 0),
            str(record.get("status") or "needs_review"),
            _encode_json(record.get("issues"), []),
            1 if record.get("is_deleted") else 0,
            timestamp,
            timestamp,
        ),
    )
    return int(cursor.lastrowid)


_RECOGNITION_SELECT = """
    SELECT r.*, i.shop AS shop, i.original_filename AS original_filename,
           i.image_path AS image_path
    FROM recognition r
    JOIN images i ON i.id = r.image_id
"""


def get_recognition(db_path: Path | str, recognition_id: int) -> dict[str, Any] | None:
    with connect(db_path) as connection:
        row = connection.execute(
            f"{_RECOGNITION_SELECT} WHERE r.id = ?", (int(recognition_id),)
        ).fetchone()
    return _recognition_row(row)


def list_recognitions(
    db_path: Path | str,
    image_id: int | None = None,
    *,
    statuses: Iterable[str] | None = None,
    include_deleted: bool = False,
    include_ignored: bool = True,
    shop: str | None = None,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if image_id is not None:
        clauses.append("r.image_id = ?")
        params.append(int(image_id))
    if statuses is not None:
        status_list = list(statuses)
        if status_list:
            placeholders = ", ".join("?" for _ in status_list)
            clauses.append(f"r.status IN ({placeholders})")
            params.extend(status_list)
        else:
            return []
    if not include_deleted:
        clauses.append("r.is_deleted = 0")
    if not include_ignored:
        clauses.append("r.status != 'ignored'")
    if shop is not None:
        clauses.append("i.shop = ?")
        params.append(shop)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    order = (
        "ORDER BY COALESCE(r.row_index, 999999), COALESCE(r.col_index, 999999), "
        "r.sub_index, r.id"
        if image_id is not None
        else "ORDER BY r.image_id DESC, COALESCE(r.row_index, 999999), "
        "COALESCE(r.col_index, 999999), r.sub_index, r.id"
    )
    query = f"{_RECOGNITION_SELECT} {where} {order}"
    with connect(db_path) as connection:
        rows = connection.execute(query, params).fetchall()
    return [_recognition_row(row) for row in rows]


def add_manual_recognition(
    db_path: Path | str,
    image_id: int,
    record: dict[str, Any],
    corrections: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    with connect(db_path) as connection:
        record_id = _insert_recognition(connection, image_id, record)
        for correction in corrections or []:
            _insert_correction(connection, record_id, correction)
    row = get_recognition(db_path, record_id)
    if row is None:
        raise RuntimeError("补录记录保存失败")
    return row


_RECOGNITION_UPDATE_FIELDS = {
    "cell_id",
    "date",
    "model",
    "quantity",
    "price",
    "price_source",
    "raw_text",
    "confidence",
    "coordinates",
    "cell_path",
    "row_index",
    "col_index",
    "sub_index",
    "status",
    "issues",
    "is_deleted",
}


def _insert_correction(
    connection: sqlite3.Connection,
    recognition_id: int,
    correction: dict[str, Any],
) -> None:
    connection.execute(
        """
        INSERT INTO corrections (
            recognition_id, field, original_value, corrected_value, action, correction_time
        ) VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            int(recognition_id),
            str(correction.get("field") or ""),
            _stringify(correction.get("original_value")),
            _stringify(correction.get("corrected_value")),
            str(correction.get("action") or "edit"),
            now_iso(),
        ),
    )


def apply_recognition_change(
    db_path: Path | str,
    recognition_id: int,
    fields: dict[str, Any],
    corrections: Iterable[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    updates: dict[str, Any] = {}
    for key, value in fields.items():
        if key not in _RECOGNITION_UPDATE_FIELDS:
            raise ValueError(f"不允许更新识别字段：{key}")
        if key == "issues":
            updates[key] = _encode_json(value, [])
        elif key == "coordinates":
            updates[key] = _encode_json(value, [])
        elif key == "is_deleted":
            updates[key] = 1 if value else 0
        else:
            updates[key] = value
    updates["updated_time"] = now_iso()
    assignments = ", ".join(f'"{key}" = ?' for key in updates)
    with connect(db_path) as connection:
        connection.execute(
            f"UPDATE recognition SET {assignments} WHERE id = ?",
            list(updates.values()) + [int(recognition_id)],
        )
        for correction in corrections or []:
            _insert_correction(connection, recognition_id, correction)
    updated = get_recognition(db_path, recognition_id)
    if updated is None:
        raise KeyError(f"识别记录不存在：{recognition_id}")
    return updated


def log_correction(
    db_path: Path | str,
    recognition_id: int,
    field: str,
    original_value: Any,
    corrected_value: Any,
    action: str = "edit",
) -> None:
    with connect(db_path) as connection:
        _insert_correction(
            connection,
            recognition_id,
            {
                "field": field,
                "original_value": original_value,
                "corrected_value": corrected_value,
                "action": action,
            },
        )


def list_corrections(
    db_path: Path | str,
    recognition_id: int | None = None,
    image_id: int | None = None,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if recognition_id is not None:
        clauses.append("c.recognition_id = ?")
        params.append(int(recognition_id))
    if image_id is not None:
        clauses.append("r.image_id = ?")
        params.append(int(image_id))
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    query = f"""
        SELECT c.*, r.image_id AS image_id, r.model AS current_model,
               r."date" AS current_date
        FROM corrections c
        LEFT JOIN recognition r ON r.id = c.recognition_id
        {where}
        ORDER BY c.id DESC
    """
    with connect(db_path) as connection:
        rows = connection.execute(query, params).fetchall()
    return [dict(row) for row in rows]


def list_cells(db_path: Path | str, image_id: int) -> list[dict[str, Any]]:
    with connect(db_path) as connection:
        rows = connection.execute(
            """
            SELECT * FROM cells WHERE image_id = ?
            ORDER BY row_index, col_index, id
            """,
            (int(image_id),),
        ).fetchall()
    return [_cell_row(row) for row in rows]


def replace_products(db_path: Path | str, entries: Iterable[dict[str, Any]]) -> int:
    rows = [
        (
            str(entry.get("shop") or ""),
            str(entry["model"]),
            float(entry["price"]),
            entry.get("effective_date"),
        )
        for entry in entries
    ]
    with connect(db_path) as connection:
        connection.execute("DELETE FROM products")
        connection.executemany(
            "INSERT INTO products (shop, model, price, effective_date) VALUES (?, ?, ?, ?)",
            rows,
        )
    return len(rows)


def list_products(db_path: Path | str) -> list[dict[str, Any]]:
    with connect(db_path) as connection:
        rows = connection.execute(
            """
            SELECT id, shop, model, price, effective_date
            FROM products
            ORDER BY shop, model, COALESCE(effective_date, ''), id
            """
        ).fetchall()
    return [dict(row) for row in rows]


def count_products(db_path: Path | str) -> int:
    with connect(db_path) as connection:
        return int(connection.execute("SELECT COUNT(*) FROM products").fetchone()[0])


def add_export_log(
    db_path: Path | str,
    export_path: Path | str,
    record_count: int,
    shop: str,
    filename: str,
) -> int:
    with connect(db_path) as connection:
        cursor = connection.execute(
            """
            INSERT INTO export_logs (export_path, export_time, record_count, shop, filename)
            VALUES (?, ?, ?, ?, ?)
            """,
            (str(export_path), now_iso(), int(record_count), shop, filename),
        )
    return int(cursor.lastrowid)


def list_export_logs(db_path: Path | str) -> list[dict[str, Any]]:
    with connect(db_path) as connection:
        rows = connection.execute(
            "SELECT * FROM export_logs ORDER BY id DESC"
        ).fetchall()
    return [dict(row) for row in rows]
