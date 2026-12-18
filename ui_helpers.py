from __future__ import annotations

from pathlib import Path
from typing import Any

import streamlit as st

from config import Settings, get_settings
from modules.data_parser import confidence_level
from modules.price_match import is_global_shop, normalize_shop
from pipeline import bootstrap_database
from storage import list_images, list_products


STATUS_LABELS = {
    "pending": "待确认",
    "needs_review": "需复核",
    "confirmed": "已确认",
    "ignored": "已忽略",
}

IMAGE_STATUS_LABELS = {
    "uploaded": "已上传",
    "processed": "已识别",
    "failed": "识别异常",
}

STATUS_ICONS = {
    "pending": "🟡 待确认",
    "needs_review": "🔴 需复核",
    "confirmed": "🟢 已确认",
    "ignored": "⚪ 已忽略",
}

CONFIDENCE_LABELS = {"high": "高", "medium": "中", "low": "低"}
CONFIDENCE_ICONS = {"high": "🟢", "medium": "🟡", "low": "🔴"}


def bootstrap_page() -> tuple[Settings, dict[str, Any]]:
    try:
        settings = get_settings()
        info = bootstrap_database(settings)
    except Exception as exc:
        st.error(f"系统初始化失败：{exc}")
        st.stop()
        raise
    if info.get("warning"):
        st.sidebar.warning(info["warning"])
    return settings, info


def status_label(status: str | None) -> str:
    return STATUS_LABELS.get(str(status or ""), str(status or "未知"))


def status_icon(status: str | None) -> str:
    return STATUS_ICONS.get(str(status or ""), str(status or "未知"))


def image_status_label(status: str | None) -> str:
    return IMAGE_STATUS_LABELS.get(str(status or ""), str(status or "未知"))


def confidence_text(
    confidence: float | None,
    settings: Settings,
) -> str:
    level = confidence_level(
        confidence,
        high=settings.high_confidence,
        medium=settings.medium_confidence,
    )
    value = float(confidence or 0.0) * 100
    return f"{CONFIDENCE_ICONS[level]} {CONFIDENCE_LABELS[level]}置信度 {value:.1f}%"


def confidence_level_text(
    confidence: float | None,
    settings: Settings,
) -> str:
    level = confidence_level(
        confidence,
        high=settings.high_confidence,
        medium=settings.medium_confidence,
    )
    return f"{CONFIDENCE_LABELS[level]} ({float(confidence or 0.0) * 100:.1f}%)"


def format_price(price: Any) -> str:
    if price is None:
        return "-"
    try:
        return f"{float(price):g}"
    except (TypeError, ValueError):
        return str(price)


def format_quantity(quantity: Any) -> str:
    if quantity is None:
        return "-"
    return str(int(quantity))


def shop_options(settings: Settings, db_path: Path | str) -> list[str]:
    shops: set[str] = set()
    for entry in list_products(db_path):
        shop = normalize_shop(entry.get("shop"))
        if shop and not is_global_shop(shop):
            shops.add(shop)
    for image in list_images(db_path):
        shop = normalize_shop(image.get("shop"))
        if shop and not is_global_shop(shop):
            shops.add(shop)
    return sorted(shops) or ["默认店铺"]


def selected_shop_label(shop: str | None) -> str:
    normalized = normalize_shop(shop)
    return normalized or "默认店铺"
