from __future__ import annotations

import math
from datetime import date
from typing import Any, Iterable


MANUAL_POSITION_START = "__start__"
MANUAL_POSITION_END = "__end__"


def _valid_box(value: Any) -> tuple[float, float, float, float] | None:
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        return None
    try:
        left, top, right, bottom = [float(item) for item in value]
    except (TypeError, ValueError):
        return None
    values = (left, top, right, bottom)
    if not all(math.isfinite(item) for item in values):
        return None
    if right <= left or bottom <= top:
        return None
    return left, top, right, bottom


def _predict_column_x(
    items: list[dict[str, Any]],
    y: float,
    tolerance: float,
) -> float:
    xs = [float(item["left"]) for item in items]
    min_x = min(xs)
    max_x = max(xs)
    if len(items) < 2:
        return xs[0]

    count = len(items)
    sum_y = sum(float(item["top"]) for item in items)
    sum_x = sum(xs)
    sum_yy = sum(float(item["top"]) ** 2 for item in items)
    sum_yx = sum(
        float(item["top"]) * float(item["left"]) for item in items
    )
    denominator = count * sum_yy - sum_y * sum_y
    raw_slope = (
        (count * sum_yx - sum_x * sum_y) / denominator
        if denominator
        else 0.0
    )
    slope = min(0.9, max(-0.9, raw_slope))
    intercept = (sum_x - slope * sum_y) / count
    predicted = intercept + slope * y
    return min(max_x + tolerance, max(min_x - tolerance, predicted))


def _manual_anchor(record: dict[str, Any]) -> str | int | None:
    if _valid_box(record.get("coordinates")) is not None:
        return None
    if record.get("row_index") is not None:
        return None
    marker = record.get("col_index")
    if marker is None:
        return None
    try:
        value = int(marker)
    except (TypeError, ValueError):
        return None
    if value <= 0:
        return MANUAL_POSITION_START
    return value


def _record_identity(record: dict[str, Any], fallback: int) -> str | int:
    value = record.get("id")
    if isinstance(value, bool) or value is None:
        return f"__index__:{fallback}"
    try:
        return int(value)
    except (TypeError, ValueError):
        return str(value)


def _record_is_active(record: dict[str, Any]) -> bool:
    deleted = record.get("is_deleted", 0)
    if bool(deleted) and str(deleted) not in {"0", "False", "false"}:
        return False
    return record.get("status") != "ignored"


def _valid_iso_date(value: Any) -> str:
    try:
        return date.fromisoformat(str(value or "").strip()).isoformat()
    except ValueError:
        return ""


def suggest_manual_record_date(
    records: Iterable[dict[str, Any]],
    preferred_record_id: str | int | None = None,
) -> str:
    active = [record for record in records if _record_is_active(record)]
    if preferred_record_id is not None:
        preferred = next(
            (
                record
                for record in active
                if str(record.get("id")) == str(preferred_record_id)
            ),
            None,
        )
        preferred_date = _valid_iso_date(preferred.get("date") if preferred else "")
        if preferred_date:
            return preferred_date
    for record in reversed(active):
        candidate = _valid_iso_date(record.get("date"))
        if candidate:
            return candidate
    return ""


def _manual_sort_key(
    item: tuple[int, dict[str, Any], Any],
) -> tuple[str, str | int, int]:
    index, record = item[0], item[1]
    return (
        str(record.get("created_time") or ""),
        _record_identity(record, index),
        index,
    )


def sort_records_for_review(
    records: Iterable[dict[str, Any]],
) -> list[dict[str, Any]]:
    items = list(records)
    anchored: list[tuple[int, dict[str, Any], str | int]] = []
    base_records: list[dict[str, Any]] = []
    for index, record in enumerate(items):
        anchor = _manual_anchor(record)
        if anchor is None:
            base_records.append(record)
        else:
            anchored.append((index, record, anchor))

    positioned: list[dict[str, Any]] = []
    unpositioned: list[tuple[int, dict[str, Any]]] = []

    for index, record in enumerate(base_records):
        box = _valid_box(record.get("coordinates"))
        if box is None:
            unpositioned.append((index, record))
            continue
        left, top, right, _ = box
        positioned.append(
            {
                "record": record,
                "left": left,
                "top": top,
                "width": right - left,
                "index": index,
            }
        )

    if not positioned:
        base_ordered = [record for _, record in unpositioned]
    else:
        widths = sorted(float(item["width"]) for item in positioned)
        median_width = widths[len(widths) // 2] or 1.0
        tolerance = max(28.0, median_width * 0.45)
        row_ordered = sorted(
            positioned,
            key=lambda item: (
                float(item["top"]),
                float(item["left"]),
                int(item["index"]),
            ),
        )

        columns: list[list[dict[str, Any]]] = []
        for item in row_ordered:
            best_column: list[dict[str, Any]] | None = None
            best_distance = math.inf
            for column in columns:
                predicted = _predict_column_x(
                    column,
                    float(item["top"]),
                    tolerance,
                )
                distance = abs(predicted - float(item["left"]))
                if distance <= tolerance and distance < best_distance:
                    best_column = column
                    best_distance = distance
            if best_column is None:
                columns.append([item])
            else:
                best_column.append(item)

        reference_y = min(float(item["top"]) for item in positioned)

        def column_order(column: list[dict[str, Any]]) -> tuple[float, float, int]:
            order_x = _predict_column_x(column, reference_y, tolerance)
            average_x = sum(float(item["left"]) for item in column) / len(column)
            first_index = min(int(item["index"]) for item in column)
            return order_x, average_x, first_index

        columns.sort(key=column_order)
        base_ordered = []
        for column in columns:
            base_ordered.extend(
                item["record"]
                for item in sorted(
                    column,
                    key=lambda value: (
                        float(value["top"]),
                        float(value["left"]),
                        int(value["index"]),
                    ),
                )
            )
        base_ordered.extend(record for _, record in unpositioned)

    if not anchored:
        return base_ordered

    known_ids = {
        _record_identity(record, index)
        for index, record in enumerate(base_records)
        if _record_is_active(record)
    }
    known_ids.update(
        _record_identity(record, index)
        for index, record, _ in anchored
        if _record_is_active(record)
    )
    children: dict[str | int, list[tuple[int, dict[str, Any]]]] = {}
    for item in sorted(anchored, key=_manual_sort_key):
        index, record, anchor = item
        parent = anchor
        if anchor != MANUAL_POSITION_START and anchor not in known_ids:
            parent = MANUAL_POSITION_END
        children.setdefault(parent, []).append((index, record))

    ordered: list[dict[str, Any]] = []
    visited: set[str | int] = set()

    def append_children(parent: str | int) -> None:
        for index, record in children.get(parent, []):
            identity = _record_identity(record, index)
            if identity in visited:
                continue
            visited.add(identity)
            ordered.append(record)
            append_children(identity)

    append_children(MANUAL_POSITION_START)
    for index, record in enumerate(base_ordered):
        identity = _record_identity(record, index)
        if identity in visited:
            continue
        visited.add(identity)
        ordered.append(record)
        append_children(identity)
    append_children(MANUAL_POSITION_END)

    for index, record, _ in sorted(anchored, key=_manual_sort_key):
        identity = _record_identity(record, index)
        if identity in visited:
            continue
        visited.add(identity)
        ordered.append(record)
        append_children(identity)
    return ordered
