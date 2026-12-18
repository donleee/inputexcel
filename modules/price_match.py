from __future__ import annotations

import difflib
import math
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterable

from openpyxl import load_workbook
from openpyxl.utils.datetime import from_excel


HEADER_ALIASES = {
    "shop": "shop",
    "店铺": "shop",
    "店铺名称": "shop",
    "门店": "shop",
    "model": "model",
    "型号": "model",
    "货号": "model",
    "商品型号": "model",
    "商品货号": "model",
    "price": "price",
    "单价": "price",
    "价格": "price",
    "退货单价": "price",
    "effective_date": "effective_date",
    "生效日期": "effective_date",
    "有效日期": "effective_date",
    "日期": "effective_date",
}

GLOBAL_SHOP_VALUES = {"", "*", "all", "通用", "全部", "默认", "默认店铺"}


@dataclass
class PriceMatch:
    status: str
    price: float | None = None
    reason: str = ""
    candidates: list[dict[str, Any]] = field(default_factory=list)
    matched_entry: dict[str, Any] | None = None
    suggestions: list[str] = field(default_factory=list)


def normalize_shop(value: Any) -> str:
    if value is None:
        return ""
    text = unicodedata.normalize("NFKC", str(value)).strip()
    return re.sub(r"\s+", " ", text)


def is_global_shop(shop: str | None) -> bool:
    return normalize_shop(shop).lower() in GLOBAL_SHOP_VALUES


def _clean_model(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        raise ValueError("型号不能是布尔值")
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if not math.isfinite(value) or not value.is_integer():
            raise ValueError(f"型号无效：{value!r}")
        return str(int(value))
    text = unicodedata.normalize("NFKC", str(value)).strip()
    if not text:
        return ""
    if any(ch.isspace() for ch in text):
        raise ValueError(f"型号不能包含空格：{text!r}")
    return text


def _parse_price(value: Any) -> float:
    if value is None or isinstance(value, bool):
        raise ValueError("单价不能为空")
    if isinstance(value, str):
        cleaned = unicodedata.normalize("NFKC", value).strip().replace(",", "")
        if not cleaned:
            raise ValueError("单价不能为空")
        try:
            number = float(cleaned)
        except ValueError as exc:
            raise ValueError(f"单价不是数字：{value!r}") from exc
    else:
        try:
            number = float(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"单价不是数字：{value!r}") from exc
    if not math.isfinite(number) or number < 0:
        raise ValueError(f"单价必须是非负数字：{value!r}")
    return number


def _parse_effective_date(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if value <= 0:
            return None
        try:
            converted = from_excel(value)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError(f"生效日期无效：{value!r}") from exc
        if isinstance(converted, datetime):
            return converted.date().isoformat()
        if isinstance(converted, date):
            return converted.isoformat()
        raise ValueError(f"生效日期无效：{value!r}")
    text = unicodedata.normalize("NFKC", str(value)).strip()
    if not text:
        return None
    text = text.replace("/", "-").replace(".", "-").replace("年", "-").replace("月", "-").replace("日", "")
    text = re.sub(r"\s+", "", text)
    parts = text.split("-")
    if len(parts) != 3:
        raise ValueError(f"生效日期格式应为 YYYY-MM-DD：{value!r}")
    try:
        year, month, day = int(parts[0]), int(parts[1]), int(parts[2])
        return date(year, month, day).isoformat()
    except ValueError as exc:
        raise ValueError(f"生效日期无效：{value!r}") from exc


def load_price_entries(path: Path | str) -> list[dict[str, Any]]:
    file_path = Path(path)
    if not file_path.exists():
        raise FileNotFoundError(f"商品价格表不存在：{file_path}")
    workbook = load_workbook(file_path, data_only=True, read_only=True)
    try:
        sheet = workbook.active
        rows = list(sheet.iter_rows(values_only=True))
    finally:
        workbook.close()

    header_index = -1
    header_map: dict[int, str] = {}
    for index, row in enumerate(rows):
        if row is None or all(cell is None or str(cell).strip() == "" for cell in row):
            continue
        candidate_map: dict[int, str] = {}
        for col, value in enumerate(row):
            if value is None:
                continue
            key = unicodedata.normalize("NFKC", str(value)).strip().lower()
            mapped = HEADER_ALIASES.get(key)
            if mapped and mapped not in candidate_map.values():
                candidate_map[col] = mapped
        if "model" in candidate_map.values() and "price" in candidate_map.values():
            header_index = index
            header_map = candidate_map
            break
    if header_index < 0:
        raise ValueError("商品价格表必须包含“型号”和“单价”列")

    entries: list[dict[str, Any]] = []
    errors: list[str] = []
    for row_index, row in enumerate(rows[header_index + 1 :], start=header_index + 2):
        if row is None or all(cell is None or str(cell).strip() == "" for cell in row):
            continue
        values = {
            field_name: (row[col] if col < len(row) else None)
            for col, field_name in header_map.items()
        }
        try:
            model = _clean_model(values.get("model"))
            if not model:
                raise ValueError("型号不能为空")
            price = _parse_price(values.get("price"))
            shop = normalize_shop(values.get("shop"))
            effective_date = _parse_effective_date(values.get("effective_date"))
            entries.append(
                {
                    "shop": shop,
                    "model": model,
                    "price": price,
                    "effective_date": effective_date,
                }
            )
        except ValueError as exc:
            errors.append(f"第 {row_index} 行：{exc}")
    if errors:
        raise ValueError("商品价格表校验失败：" + "；".join(errors))
    if not entries:
        raise ValueError("商品价格表没有有效数据")
    return entries


def normalize_entries(entries: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for entry in entries:
        price = _parse_price(entry.get("price"))
        effective_date = entry.get("effective_date") or None
        if effective_date is not None:
            effective_date = _parse_effective_date(effective_date)
        normalized.append(
            {
                "shop": normalize_shop(entry.get("shop")),
                "model": _clean_model(entry.get("model")),
                "price": price,
                "effective_date": effective_date,
            }
        )
    return normalized


class PriceMatcher:
    def __init__(self, entries: Iterable[dict[str, Any]] | None = None) -> None:
        self.entries = normalize_entries(entries or [])
        self._models = sorted({entry["model"] for entry in self.entries if entry["model"]})

    @classmethod
    def from_excel(cls, path: Path | str) -> "PriceMatcher":
        return cls(load_price_entries(path))

    def suggest_models(self, model: str | None, limit: int = 5) -> list[str]:
        if not model:
            return []
        normalized = unicodedata.normalize("NFKC", str(model)).strip()
        if not normalized:
            return []
        if "?" in normalized:
            pattern = "^" + re.escape(normalized).replace(r"\?", ".") + "$"
            regex = re.compile(pattern, re.IGNORECASE)
            return [candidate for candidate in self._models if regex.match(candidate)][:limit]
        return difflib.get_close_matches(
            normalized, self._models, n=limit, cutoff=0.7
        )

    def match(
        self,
        shop: str | None,
        model: str | None,
        record_date: str | None,
    ) -> PriceMatch:
        if model is None or not str(model).strip():
            return PriceMatch(status="not_found", reason="型号为空，无法匹配单价")
        normalized_model = unicodedata.normalize("NFKC", str(model)).strip()
        normalized_shop = normalize_shop(shop)

        exact = [entry for entry in self.entries if entry["model"] == normalized_model]
        if not exact:
            return PriceMatch(
                status="not_found",
                reason=f"商品价格表中不存在型号「{normalized_model}」",
                suggestions=self.suggest_models(normalized_model),
            )

        shop_specific = [
            entry
            for entry in exact
            if not is_global_shop(entry["shop"]) and entry["shop"] == normalized_shop
        ]
        global_entries = [entry for entry in exact if is_global_shop(entry["shop"])]
        pool = shop_specific if shop_specific else global_entries
        if not pool:
            return PriceMatch(
                status="not_found",
                reason=f"店铺「{normalized_shop or '未指定'}」没有型号「{normalized_model}」的价格",
                suggestions=self.suggest_models(normalized_model),
            )

        if not record_date:
            return PriceMatch(
                status="not_found",
                reason="缺少单据日期，无法确定有效价格",
                candidates=list(pool),
            )
        try:
            record_day = date.fromisoformat(str(record_date))
        except ValueError:
            return PriceMatch(
                status="not_found",
                reason="单据日期格式无效，无法确定有效价格",
                candidates=list(pool),
            )
        record_iso = record_day.isoformat()

        applicable = [
            entry
            for entry in pool
            if entry["effective_date"] is None or entry["effective_date"] <= record_iso
        ]
        if not applicable:
            return PriceMatch(
                status="not_effective",
                reason=f"型号「{normalized_model}」的价格尚未到生效日期",
                candidates=list(pool),
            )

        latest_effective = max(
            (entry["effective_date"] or "") for entry in applicable
        )
        effective_entries = [
            entry
            for entry in applicable
            if (entry["effective_date"] or "") == latest_effective
        ]
        distinct_prices = sorted({round(entry["price"], 6) for entry in effective_entries})
        if len(distinct_prices) == 1:
            chosen = effective_entries[0]
            return PriceMatch(
                status="matched",
                price=float(chosen["price"]),
                matched_entry=dict(chosen),
                candidates=[dict(entry) for entry in effective_entries],
            )
        return PriceMatch(
            status="conflict",
            price=None,
            reason=f"型号「{normalized_model}」存在多个有效价格，请人工选择",
            candidates=[dict(entry) for entry in effective_entries],
        )
