from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from typing import Any


@dataclass
class DateCandidate:
    iso: str
    raw: str
    start: int
    end: int
    year_inferred: bool = False


@dataclass
class DateCellResult:
    text: str
    candidates: list[DateCandidate] = field(default_factory=list)
    is_date_cell: bool = False
    date_value: str | None = None


_CN_FULL = re.compile(
    r"(?P<year>20\d{2})\s*年\s*(?P<month>\d{1,2})\s*月\s*(?P<day>\d{1,2})\s*[日号]?"
)
_NUM_FULL = re.compile(
    r"(?<![A-Za-z0-9])(?P<year>20\d{2})\s*[./-]\s*(?P<month>\d{1,2})\s*[./-]\s*(?P<day>\d{1,2})(?![A-Za-z0-9])"
)
_CN_SHORT = re.compile(
    r"(?<![A-Za-z0-9])(?P<month>\d{1,2})\s*月\s*(?P<day>\d{1,2})\s*[日号]?"
)
_NUM_SHORT = re.compile(
    r"(?<![A-Za-z0-9])(?P<month>\d{1,2})\s*[./]\s*(?P<day>\d{1,2})(?![A-Za-z0-9])"
)

_DATE_WRAPPER_WORDS = ("日期", "时间", "日", "号")
_DATE_WRAPPER_PUNCT = set(" \t\n:：,，.。;；/\\|_—–-()（）[]【】<>《》")


def _normalize(text: Any) -> str:
    if text is None:
        return ""
    value = unicodedata.normalize("NFKC", str(text))
    value = value.replace("\u200b", "").replace("\ufeff", "")
    value = value.replace("−", "-").replace("–", "-").replace("—", "-")
    return value.strip()


def _valid_date(year: int, month: int, day: int) -> str | None:
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return None


def extract_dates(text: Any, default_year: int) -> list[DateCandidate]:
    normalized = _normalize(text)
    if not normalized:
        return []

    candidates: list[DateCandidate] = []
    occupied: list[tuple[int, int]] = []

    def add_matches(pattern: re.Pattern[str], year_inferred: bool) -> None:
        for match in pattern.finditer(normalized):
            span = match.span()
            if any(span[0] < end and span[1] > start for start, end in occupied):
                continue
            month = int(match.group("month"))
            day = int(match.group("day"))
            year = int(match.group("year")) if "year" in match.groupdict() else default_year
            iso = _valid_date(year, month, day)
            if iso is None:
                continue
            candidates.append(
                DateCandidate(
                    iso=iso,
                    raw=match.group(0).strip(),
                    start=span[0],
                    end=span[1],
                    year_inferred=year_inferred,
                )
            )
            occupied.append(span)

    add_matches(_CN_FULL, False)
    add_matches(_NUM_FULL, False)
    add_matches(_CN_SHORT, True)
    add_matches(_NUM_SHORT, True)
    candidates.sort(key=lambda item: item.start)
    return candidates


def _strip_date_wrappers(text: str) -> str:
    remaining = text
    for word in _DATE_WRAPPER_WORDS:
        remaining = remaining.replace(word, "")
    return "".join(ch for ch in remaining if ch not in _DATE_WRAPPER_PUNCT and not ch.isspace())


def parse_date_cell(text: Any, default_year: int) -> DateCellResult:
    normalized = _normalize(text)
    candidates = extract_dates(normalized, default_year)
    result = DateCellResult(text=normalized, candidates=candidates)
    if len(candidates) != 1:
        return result

    candidate = candidates[0]
    leftover = normalized[: candidate.start] + normalized[candidate.end :]
    if _strip_date_wrappers(leftover):
        return result

    result.is_date_cell = True
    result.date_value = candidate.iso
    return result


def normalize_date_input(value: Any, default_year: int) -> str | None:
    result = parse_date_cell(value, default_year)
    return result.date_value if result.is_date_cell else None


def extract_inline_date(text: Any, default_year: int, record_spans: list[tuple[int, int]] | None = None) -> str | None:
    normalized = _normalize(text)
    if record_spans:
        parts: list[str] = []
        cursor = 0
        for start, end in record_spans:
            parts.append(normalized[cursor:start])
            cursor = end
        parts.append(normalized[cursor:])
        normalized = " ".join(parts)
    candidates = extract_dates(normalized, default_year)
    unique_dates = {candidate.iso for candidate in candidates}
    if len(unique_dates) == 1:
        return next(iter(unique_dates))
    return None


def _cell_span(cell: dict[str, Any], key: str, default: int = 1) -> int:
    value = cell.get(key, default)
    try:
        return max(1, int(value))
    except (TypeError, ValueError):
        return default


def associate_dates(cells: list[dict[str, Any]], default_year: int) -> dict[str, str | None]:
    """Associate dates to cells.

    Cell keys:
      cell_id: str
      row: int (negative row means above-table header band)
      col: int
      row_span / col_span: int
      text: str
      is_data: bool (record or unresolved candidate)
      is_header_band: bool (optional)
    """

    if not cells:
        return {}

    prepared: list[dict[str, Any]] = []
    pure_dates: dict[str, DateCellResult] = {}
    max_col = 0
    for cell in cells:
        cell_id = str(cell["cell_id"])
        row = int(cell.get("row", 0))
        col = int(cell.get("col", 0))
        row_span = _cell_span(cell, "row_span")
        col_span = _cell_span(cell, "col_span")
        text = _normalize(cell.get("text", ""))
        is_header_band = bool(cell.get("is_header_band", row < 0))
        is_data = bool(cell.get("is_data", False))
        date_result = parse_date_cell(text, default_year) if text else DateCellResult(text="")
        is_pure_date = date_result.is_date_cell and not is_data
        if is_pure_date:
            pure_dates[cell_id] = date_result
        prepared.append(
            {
                "cell_id": cell_id,
                "row": row,
                "col": col,
                "row_span": row_span,
                "col_span": col_span,
                "text": text,
                "is_header_band": is_header_band,
                "is_data": is_data,
                "is_pure_date": is_pure_date,
                "date_value": date_result.date_value if is_pure_date else None,
            }
        )
        if not is_header_band:
            max_col = max(max_col, col + col_span - 1)

    by_id = {cell["cell_id"]: cell for cell in prepared}
    result: dict[str, str | None] = {cell["cell_id"]: None for cell in prepared}

    data_rows = [cell["row"] for cell in prepared if cell["is_data"] and not cell["is_header_band"]]
    min_data_row = min(data_rows) if data_rows else None

    column_dates: dict[int, str] = {}
    ambiguous_columns: set[int] = set()

    def set_column_date(cols: range, iso: str) -> None:
        for col in cols:
            if col in ambiguous_columns:
                continue
            existing = column_dates.get(col)
            if existing is not None and existing != iso:
                column_dates.pop(col, None)
                ambiguous_columns.add(col)
            else:
                column_dates[col] = iso

    for cell in prepared:
        if cell["is_pure_date"] and cell["date_value"]:
            result[cell["cell_id"]] = cell["date_value"]
            if cell["is_header_band"]:
                set_column_date(
                    range(cell["col"], cell["col"] + cell["col_span"]),
                    cell["date_value"],
                )

    if min_data_row is not None:
        header_date_rows: dict[int, list[dict[str, Any]]] = {}
        for cell in prepared:
            if (
                cell["is_pure_date"]
                and cell["date_value"]
                and not cell["is_header_band"]
                and cell["row"] < min_data_row
            ):
                header_date_rows.setdefault(cell["row"], []).append(cell)
        for date_cells in header_date_rows.values():
            if (
                len(date_cells) == 1
                and date_cells[0]["col"] == 0
                and date_cells[0]["col_span"] == 1
                and max_col > 0
            ):
                continue
            for date_cell in date_cells:
                set_column_date(
                    range(
                        date_cell["col"],
                        date_cell["col"] + date_cell["col_span"],
                    ),
                    date_cell["date_value"],
                )

    row_override: dict[str, str] = {}
    section_override: dict[str, str] = {}
    section_dates: dict[int, str] = {}
    rows = sorted({cell["row"] for cell in prepared if not cell["is_header_band"]})
    for row in rows:
        row_cells = [cell for cell in prepared if not cell["is_header_band"] and cell["row"] == row]
        row_dates = [cell for cell in row_cells if cell["is_pure_date"] and cell["date_value"]]
        row_data = [cell for cell in row_cells if cell["is_data"]]

        if row_dates and not row_data:
            for date_cell in row_dates:
                iso = date_cell["date_value"]
                if date_cell["col"] == 0:
                    cols = range(0, max_col + 1)
                else:
                    cols = range(date_cell["col"], date_cell["col"] + date_cell["col_span"])
                for col in cols:
                    section_dates[col] = iso
            continue

        if row_dates and row_data:
            for date_cell in row_dates:
                iso = date_cell["date_value"]
                for data_cell in row_data:
                    row_override[data_cell["cell_id"]] = iso
            continue

        for data_cell in row_data:
            cols = list(range(data_cell["col"], data_cell["col"] + data_cell["col_span"]))
            section_values = {section_dates[col] for col in cols if col in section_dates}
            if len(section_values) == 1:
                section_override[data_cell["cell_id"]] = next(iter(section_values))

    # Excel-style left date column: a merged date applies to its row span, and a
    # blank date cell inherits the most recent date above it until a new date.
    body_date_cells = [
        cell
        for cell in prepared
        if not cell["is_header_band"] and cell["is_pure_date"] and cell["date_value"]
    ]
    anchor_override: dict[str, str] = {}
    anchor_conflict_ids: set[str] = set()
    if body_date_cells:
        anchor_col = min(cell["col"] for cell in body_date_cells)
        anchor_cells = [cell for cell in body_date_cells if cell["col"] == anchor_col]
        dates_by_row: dict[int, set[str]] = {}
        spans_by_row: dict[int, set[str]] = {}

        for date_cell in anchor_cells:
            iso = date_cell["date_value"]
            dates_by_row.setdefault(date_cell["row"], set()).add(iso)
            if date_cell["row_span"] > 1:
                for target_row in range(
                    date_cell["row"],
                    date_cell["row"] + date_cell["row_span"],
                ):
                    spans_by_row.setdefault(target_row, set()).add(iso)

        active_date: str | None = None
        active_is_ambiguous = False
        fill_dates_by_row: dict[int, str] = {}
        for row in rows:
            row_dates = dates_by_row.get(row, set())
            if len(row_dates) == 1:
                active_date = next(iter(row_dates))
                active_is_ambiguous = False
            elif len(row_dates) > 1:
                active_date = None
                active_is_ambiguous = True

            span_dates = spans_by_row.get(row, set())
            if len(span_dates) == 1:
                span_date = next(iter(span_dates))
                if row_dates and span_date not in row_dates:
                    for data_cell in prepared:
                        if (
                            data_cell["is_data"]
                            and not data_cell["is_header_band"]
                            and data_cell["row"] == row
                            and data_cell["col"] > anchor_col
                        ):
                            anchor_conflict_ids.add(data_cell["cell_id"])
                    continue
                fill_dates_by_row[row] = span_date
            elif len(span_dates) > 1:
                continue
            elif active_date is not None and not active_is_ambiguous:
                fill_dates_by_row[row] = active_date

        for cell in prepared:
            if (
                cell["is_data"]
                and not cell["is_header_band"]
                and cell["col"] > anchor_col
                and cell["row"] in fill_dates_by_row
            ):
                anchor_override[cell["cell_id"]] = fill_dates_by_row[cell["row"]]

    for cell in prepared:
        cell_id = cell["cell_id"]
        if cell["is_pure_date"]:
            continue
        if not cell["is_data"]:
            result[cell_id] = None
            continue
        if cell_id in anchor_conflict_ids:
            result[cell_id] = None
            continue
        if cell_id in row_override:
            result[cell_id] = row_override[cell_id]
            continue

        cols = list(range(cell["col"], cell["col"] + cell["col_span"]))
        col_values = {column_dates[col] for col in cols if col in column_dates}
        if len(col_values) == 1:
            result[cell_id] = next(iter(col_values))
            continue
        if len(col_values) > 1:
            result[cell_id] = None
            continue

        if cell_id in anchor_override:
            result[cell_id] = anchor_override[cell_id]
            continue

        if cell_id in section_override:
            result[cell_id] = section_override[cell_id]
        else:
            result[cell_id] = None

    return result


def get_cell_date_map(cells: list[dict[str, Any]], default_year: int) -> dict[str, str | None]:
    return associate_dates(cells, default_year)
