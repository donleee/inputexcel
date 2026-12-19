from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from typing import Any


MODEL_PATTERN = (
    r"[A-Za-z0-9](?:[A-Za-z0-9._-]{0,34}[A-Za-z0-9])?"
    r"[\u4e00-\u9fff]{0,4}"
)
MODEL_RE = re.compile(rf"^{MODEL_PATTERN}$")
RECORD_RE = re.compile(
    rf"(?P<model>{MODEL_PATTERN})\s*=+\s*"
    r"(?P<qty>[+-]?\s*\d{1,6}(?:\s*\+\s*\d{1,6})*)(?!\d)"
)
PARTIAL_MODEL_RE = re.compile(rf"(?P<model>{MODEL_PATTERN})\s*=+\s*$")
PARTIAL_QTY_RE = re.compile(r"^=+\s*(?P<qty>[+-]?\s*\d{1,6})\s*$")
DATE_LIKE_RE = re.compile(
    r"^(?:\d{1,4}[./-]\d{1,2}(?:[./-]\d{1,2})?|\d{1,2}[./-]\d{1,2})$"
)
QUANTITY_EXPR_RE = re.compile(r"^[+-]?\d{1,6}(?:\+\d{1,6})*$")

IGNORED_SYMBOLS = set("/\\|_—–−-×xX✓✔✗✘~^*+.,，。;；:：、")
SUMMARY_KEYWORDS = ("合计", "总计", "小计", "汇总")
HEADER_LABELS = {
    "日期",
    "备注",
    "型号",
    "货号",
    "数量",
    "单价",
    "店铺",
    "商品",
    "退货",
    "退货明细",
}


@dataclass
class ParsedRecord:
    model: str | None
    quantity: int | None
    raw_text: str
    issues: list[str] = field(default_factory=list)
    sub_index: int = 0


@dataclass
class ParsedCell:
    kind: str
    records: list[ParsedRecord] = field(default_factory=list)
    raw_text: str = ""
    ignore_reason: str | None = None


def normalize_ocr_text(text: str | None) -> str:
    if text is None:
        return ""
    normalized = unicodedata.normalize("NFKC", str(text))
    normalized = normalized.replace("\u200b", "").replace("\ufeff", "")
    normalized = normalized.replace("−", "-").replace("–", "-").replace("—", "-")
    normalized = normalized.replace("－", "-").replace("＝", "=")
    normalized = normalized.replace("\r\n", "\n").replace("\r", "\n")
    return normalized.strip()


def normalize_quantity(raw: Any) -> int | None:
    if raw is None:
        return None
    if isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return -raw if raw > 0 else raw
    if isinstance(raw, float):
        if not math.isfinite(raw) or not raw.is_integer():
            return None
        value = int(raw)
        return -value if value > 0 else value
    text = normalize_ocr_text(str(raw)).replace(" ", "")
    if not re.fullmatch(r"[+-]?\d+", text):
        return None
    value = int(text)
    return -value if value > 0 else value


def normalize_quantity_expression(raw: Any) -> int | None:
    """Parse a quantity written as a single number or an addition like 2+1."""
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        return normalize_quantity(raw)
    text = normalize_ocr_text(str(raw)).replace(" ", "")
    if not QUANTITY_EXPR_RE.fullmatch(text):
        return None
    negative = text.startswith("-")
    body = text.lstrip("+-")
    total = sum(int(part) for part in body.split("+"))
    return normalize_quantity(-total if negative else total)


def is_valid_model(model: Any, max_length: int = 40) -> bool:
    if not isinstance(model, str):
        return False
    value = unicodedata.normalize("NFKC", model).strip()
    if not value or len(value) > max_length:
        return False
    return bool(MODEL_RE.fullmatch(value))


def is_ignored_text(text: str | None) -> tuple[bool, str | None]:
    normalized = normalize_ocr_text(text)
    if not normalized:
        return True, "空白"
    compact = re.sub(r"\s+", "", normalized)
    if compact in {"无", "无退货", "空"}:
        return True, "无内容"
    if all(char in IGNORED_SYMBOLS for char in compact):
        return True, "斜线/划线/符号"
    if "=" not in compact and any(keyword in compact for keyword in SUMMARY_KEYWORDS):
        return True, "汇总行"
    if compact.rstrip(":：") in HEADER_LABELS:
        return True, "表头/标签"
    return False, None


def _meaningful_leftover(text: str) -> str:
    return re.sub(r"[\s,，;；/\\|]+", "", text)


def _add_zero_issue(record: ParsedRecord) -> None:
    if record.quantity == 0:
        record.issues.append("数量不能为0")
    elif record.quantity is not None and record.quantity > 0:
        record.issues.append("退货数量必须为负数")


def _looks_like_model_only(token: str) -> bool:
    if not token or len(token) < 2:
        return False
    if DATE_LIKE_RE.fullmatch(token):
        return False
    if not is_valid_model(token):
        return False
    if token.isdigit() and len(token) < 3:
        return False
    return True


def _model_only_tokens(normalized: str) -> list[str]:
    text = normalized.strip()
    if not text:
        return []
    parts = [
        part.strip()
        for part in re.split(r"[\n,，;；]+", text)
        if part.strip()
    ]
    if len(parts) == 1 and any(char.isspace() for char in parts[0]):
        space_parts = parts[0].split()
        if (
            len(space_parts) > 1
            and all(part.isdigit() and _looks_like_model_only(part) for part in space_parts)
        ):
            parts = space_parts
    tokens: list[str] = []
    for part in parts:
        token = re.sub(r"\s+", "", part).strip("._-/\\|")
        if not _looks_like_model_only(token):
            return []
        tokens.append(token)
    return tokens


def parse_cell_text(text: str | None) -> ParsedCell:
    raw_text = "" if text is None else str(text).strip()
    normalized = normalize_ocr_text(text)
    if not normalized:
        return ParsedCell(kind="blank", raw_text=raw_text)

    ignored, reason = is_ignored_text(normalized)
    if ignored:
        return ParsedCell(kind="ignored", raw_text=raw_text, ignore_reason=reason)

    records: list[ParsedRecord] = []
    matched_spans: list[tuple[int, int]] = []

    for match in RECORD_RE.finditer(normalized):
        model = match.group("model").strip("._-")
        qty = normalize_quantity_expression(match.group("qty"))
        issues: list[str] = []
        if not model or not is_valid_model(model):
            issues.append("货号无效")
            model = None
        if qty is None:
            issues.append("数量无法识别")
        record = ParsedRecord(
            model=model,
            quantity=qty,
            raw_text=match.group(0).strip(),
            issues=issues,
            sub_index=len(records),
        )
        _add_zero_issue(record)
        records.append(record)
        matched_spans.append(match.span())

    if records:
        leftover_parts: list[str] = []
        cursor = 0
        for start, end in matched_spans:
            leftover_parts.append(normalized[cursor:start])
            cursor = end
        leftover_parts.append(normalized[cursor:])
        leftover = _meaningful_leftover(" ".join(leftover_parts))
        if leftover:
            records.append(
                ParsedRecord(
                    model=None,
                    quantity=None,
                    raw_text=leftover,
                    issues=["存在无法解析的额外内容"],
                    sub_index=len(records),
                )
            )
        return ParsedCell(kind="records", records=records, raw_text=raw_text)

    model_only = _model_only_tokens(normalized)
    if model_only:
        return ParsedCell(
            kind="records",
            raw_text=raw_text,
            records=[
                ParsedRecord(
                    model=token,
                    quantity=-1,
                    raw_text=token,
                    sub_index=index,
                )
                for index, token in enumerate(model_only)
            ],
        )

    partial_model = PARTIAL_MODEL_RE.match(normalized)
    if partial_model:
        model = partial_model.group("model").strip("._-")
        return ParsedCell(
            kind="unresolved",
            raw_text=raw_text,
            records=[
                ParsedRecord(
                    model=model if is_valid_model(model) else None,
                    quantity=None,
                    raw_text=raw_text,
                    issues=["数量无法识别"],
                    sub_index=0,
                )
            ],
        )

    partial_qty = PARTIAL_QTY_RE.match(normalized)
    if partial_qty:
        qty = normalize_quantity(partial_qty.group("qty"))
        return ParsedCell(
            kind="unresolved",
            raw_text=raw_text,
            records=[
                ParsedRecord(
                    model=None,
                    quantity=qty,
                    raw_text=raw_text,
                    issues=["货号无法识别"],
                    sub_index=0,
                )
            ],
        )

    return ParsedCell(
        kind="unresolved",
        raw_text=raw_text,
        records=[
            ParsedRecord(
                model=None,
                quantity=None,
                raw_text=raw_text,
                issues=["缺少等号或无法解析"],
                sub_index=0,
            )
        ],
    )


def confidence_level(confidence: float | None, high: float = 0.98, medium: float = 0.90) -> str:
    value = float(confidence or 0.0)
    if value >= high:
        return "high"
    if value >= medium:
        return "medium"
    return "low"


def is_valid_iso_date(value: Any) -> bool:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value.strip()):
        return False
    try:
        date.fromisoformat(value.strip())
    except ValueError:
        return False
    return True


def normalize_model(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    normalized = unicodedata.normalize("NFKC", str(value)).strip()
    return re.sub(r"\s+", "", normalized) if " " in normalized else normalized


def assess_model_quantity_fields(
    model: Any,
    quantity: Any,
) -> list[str]:
    issues: list[str] = []
    if not model or not str(model).strip():
        issues.append("缺少型号")
    elif not is_valid_model(str(model).strip()):
        issues.append("型号格式无效")

    if quantity is None:
        issues.append("缺少数量")
    else:
        try:
            qty_int = int(quantity)
        except (TypeError, ValueError):
            issues.append("数量无效")
        else:
            if isinstance(quantity, float) and not quantity.is_integer():
                issues.append("数量必须为整数")
            elif qty_int == 0:
                issues.append("数量不能为0")
            elif qty_int > 0:
                issues.append("退货数量必须为负数")
    return issues


def assess_record_fields(
    date_value: Any,
    model: Any,
    quantity: Any,
    price: Any,
) -> list[str]:
    issues = assess_date_model_quantity_fields(date_value, model, quantity)
    if price is None:
        issues.append("未匹配单价")
    else:
        try:
            price_value = float(price)
        except (TypeError, ValueError):
            issues.append("单价无效")
        else:
            if not math.isfinite(price_value) or price_value < 0:
                issues.append("单价无效")

    return issues


def assess_date_model_quantity_fields(
    date_value: Any,
    model: Any,
    quantity: Any,
) -> list[str]:
    issues: list[str] = []
    if not date_value:
        issues.append("缺少日期")
    elif not is_valid_iso_date(date_value):
        issues.append("日期格式无效")
    issues.extend(assess_model_quantity_fields(model, quantity))
    return issues
