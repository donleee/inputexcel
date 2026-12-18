from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent
SUPPORTED_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png"}
APP_NAME = "手写退货单识别系统"
APP_VERSION = "1.0.0"


def _env_text(name: str) -> str:
    return os.environ.get(name, "").strip()


def _env_path(name: str, default: Path) -> Path:
    raw = _env_text(name)
    return Path(raw).expanduser().resolve() if raw else default.resolve()


def _env_float(name: str, default: float, minimum: float, maximum: float) -> float:
    raw = _env_text(name)
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError as exc:
        raise ValueError(f"环境变量 {name} 必须是数字，当前值：{raw!r}") from exc
    if not minimum <= value <= maximum:
        raise ValueError(f"环境变量 {name} 必须在 {minimum} 和 {maximum} 之间，当前值：{value}")
    return value


def _env_int(name: str, default: int, minimum: int, maximum: int) -> int:
    raw = _env_text(name)
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"环境变量 {name} 必须是整数，当前值：{raw!r}") from exc
    if not minimum <= value <= maximum:
        raise ValueError(f"环境变量 {name} 必须在 {minimum} 和 {maximum} 之间，当前值：{value}")
    return value


@dataclass(frozen=True)
class Settings:
    base_dir: Path
    data_dir: Path
    db_path: Path
    products_file: Path
    upload_dir: Path
    processed_dir: Path
    exports_dir: Path
    ocr_backend: str = "rapidocr"
    high_confidence: float = 0.98
    medium_confidence: float = 0.90
    default_year: int = field(default_factory=lambda: date.today().year)
    max_upload_mb: int = 20
    max_ocr_side: int = 2400

    @classmethod
    def for_base_dir(cls, base_dir: Path | str) -> "Settings":
        root = Path(base_dir).expanduser().resolve()
        data_dir = root / "data"
        return cls(
            base_dir=root,
            data_dir=data_dir,
            db_path=data_dir / "database.db",
            products_file=data_dir / "products.xlsx",
            upload_dir=root / "uploads",
            processed_dir=root / "processed",
            exports_dir=root / "exports",
        )

    @classmethod
    def from_env(cls, base_dir: Path | str | None = None) -> "Settings":
        root = (
            Path(base_dir).expanduser().resolve()
            if base_dir is not None
            else BASE_DIR
        )
        data_dir = root / "data"
        backend = _env_text("RETURN_APP_OCR_BACKEND").lower() or "rapidocr"
        if backend not in {"rapidocr", "paddleocr", "auto"}:
            raise ValueError(
                "RETURN_APP_OCR_BACKEND 仅支持 rapidocr、paddleocr 或 auto，"
                f"当前值：{backend!r}"
            )
        medium = _env_float("RETURN_APP_MEDIUM_CONFIDENCE", 0.90, 0.0, 1.0)
        high = _env_float("RETURN_APP_HIGH_CONFIDENCE", 0.98, 0.0, 1.0)
        if high < medium:
            raise ValueError("RETURN_APP_HIGH_CONFIDENCE 不能小于 RETURN_APP_MEDIUM_CONFIDENCE")
        return cls(
            base_dir=root,
            data_dir=_env_path("RETURN_APP_DATA_DIR", data_dir),
            db_path=_env_path("RETURN_APP_DB_PATH", data_dir / "database.db"),
            products_file=_env_path("RETURN_APP_PRODUCTS_FILE", data_dir / "products.xlsx"),
            upload_dir=_env_path("RETURN_APP_UPLOAD_DIR", root / "uploads"),
            processed_dir=_env_path("RETURN_APP_PROCESSED_DIR", root / "processed"),
            exports_dir=_env_path("RETURN_APP_EXPORTS_DIR", root / "exports"),
            ocr_backend=backend,
            high_confidence=high,
            medium_confidence=medium,
            default_year=_env_int("RETURN_APP_DEFAULT_YEAR", date.today().year, 2000, 2100),
            max_upload_mb=_env_int("RETURN_APP_MAX_UPLOAD_MB", 20, 1, 200),
        )

    def ensure_directories(self) -> None:
        for directory in (
            self.data_dir,
            self.upload_dir,
            self.processed_dir,
            self.exports_dir,
            self.db_path.parent,
            self.processed_dir / "cells",
        ):
            directory.mkdir(parents=True, exist_ok=True)


def get_settings() -> Settings:
    settings = Settings.from_env()
    settings.ensure_directories()
    return settings
