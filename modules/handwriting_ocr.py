from __future__ import annotations

import importlib.util
from dataclasses import dataclass, field
from typing import Any

import cv2
import numpy as np


@dataclass
class OcrLine:
    text: str
    confidence: float
    box: list[list[float]] | None = None


@dataclass
class OcrResult:
    text: str = ""
    confidence: float = 0.0
    lines: list[OcrLine] = field(default_factory=list)
    backend: str = ""

    @property
    def is_empty(self) -> bool:
        return not self.text.strip()


def _to_bgr(image: np.ndarray) -> np.ndarray:
    if image.ndim == 2:
        return cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    if image.shape[2] == 4:
        return cv2.cvtColor(image, cv2.COLOR_BGRA2BGR)
    return image


def _box_bounds(box: Any) -> tuple[float, float, float, float]:
    if box is None:
        return 0.0, 0.0, 0.0, 0.0
    try:
        points = np.asarray(box, dtype=np.float32).reshape(-1, 2)
    except (TypeError, ValueError):
        return 0.0, 0.0, 0.0, 0.0
    if points.size == 0:
        return 0.0, 0.0, 0.0, 0.0
    x1 = float(points[:, 0].min())
    y1 = float(points[:, 1].min())
    x2 = float(points[:, 0].max())
    y2 = float(points[:, 1].max())
    return x1, y1, x2, y2


def _combine_lines(lines: list[OcrLine]) -> OcrResult:
    if not lines:
        return OcrResult()
    non_empty = [line for line in lines if line.text.strip()]
    if not non_empty:
        return OcrResult()
    heights = []
    for line in non_empty:
        x1, y1, x2, y2 = _box_bounds(line.box)
        if y2 > y1:
            heights.append(y2 - y1)
    median_height = float(np.median(heights)) if heights else 24.0
    row_tolerance = max(8.0, median_height * 0.6)

    decorated: list[tuple[OcrLine, float, float, float]] = []
    for line in non_empty:
        x1, y1, x2, y2 = _box_bounds(line.box)
        center_y = (y1 + y2) / 2.0 if y2 > y1 else 0.0
        decorated.append((line, x1, center_y, y2 - y1))
    decorated.sort(key=lambda item: (item[2], item[1]))

    grouped: list[list[tuple[OcrLine, float, float, float]]] = []
    for item in decorated:
        if not grouped:
            grouped.append([item])
            continue
        current_center = sum(entry[2] for entry in grouped[-1]) / len(grouped[-1])
        if abs(item[2] - current_center) <= row_tolerance:
            grouped[-1].append(item)
        else:
            grouped.append([item])

    text_lines: list[str] = []
    combined_lines: list[OcrLine] = []
    total_weight = 0.0
    weighted_confidence = 0.0
    for group in grouped:
        group.sort(key=lambda item: item[1])
        texts = [item[0].text.strip() for item in group if item[0].text.strip()]
        joined = " ".join(texts)
        if not joined:
            continue
        group_score = sum(item[0].confidence for item in group) / len(group)
        text_lines.append(joined)
        combined_lines.append(
            OcrLine(
                text=joined,
                confidence=round(group_score, 6),
                box=group[0][0].box,
            )
        )
        for line in (item[0] for item in group):
            weight = max(1, len(line.text.strip()))
            weighted_confidence += line.confidence * weight
            total_weight += weight

    confidence = weighted_confidence / total_weight if total_weight else 0.0
    return OcrResult(
        text="\n".join(text_lines),
        confidence=round(float(confidence), 6),
        lines=combined_lines,
    )


class BaseOCRBackend:
    name = "base"

    def recognize(self, image: np.ndarray) -> OcrResult:
        raise NotImplementedError

    def recognize_cell_line(self, image: np.ndarray) -> OcrResult:
        return self.recognize(prepare_cell_image(image))


class RapidOCRBackend(BaseOCRBackend):
    name = "rapidocr"

    def __init__(self, engine: Any | None = None) -> None:
        self._engine = engine

    def _get_engine(self) -> Any:
        if self._engine is None:
            try:
                from rapidocr_onnxruntime import RapidOCR
            except ImportError as exc:
                raise RuntimeError(
                    "未安装 RapidOCR。请执行：python -m pip install rapidocr-onnxruntime"
                ) from exc
            self._engine = RapidOCR()
        return self._engine

    def recognize(self, image: np.ndarray) -> OcrResult:
        bgr = _to_bgr(image)
        engine = self._get_engine()
        output = engine(bgr)
        raw_result = output[0] if isinstance(output, tuple) and output else output
        lines: list[OcrLine] = []
        if raw_result:
            for item in raw_result:
                if not item or len(item) < 2:
                    continue
                box = item[0]
                text = str(item[1]).strip()
                try:
                    confidence = float(item[2]) if len(item) >= 3 else 0.0
                except (TypeError, ValueError):
                    confidence = 0.0
                if text:
                    lines.append(OcrLine(text=text, confidence=confidence, box=box))
        result = _combine_lines(lines)
        result.backend = self.name
        return result

    def recognize_cell_line(self, image: np.ndarray) -> OcrResult:
        engine = self._get_engine()
        if not hasattr(engine, "text_rec"):
            return super().recognize_cell_line(image)
        prepared = prepare_cell_image(_to_bgr(image))
        raw = engine.text_rec(prepared)
        payload = raw[0] if isinstance(raw, tuple) else raw
        if isinstance(payload, str):
            items: list[Any] = [(payload, 0.0)]
        elif (
            isinstance(payload, tuple)
            and len(payload) == 2
            and isinstance(payload[0], str)
        ):
            items = [payload]
        else:
            items = list(payload or [])
        lines: list[OcrLine] = []
        for item in items:
            if isinstance(item, str):
                text, confidence = item, 0.0
            elif isinstance(item, (list, tuple)) and len(item) >= 2:
                text = str(item[0])
                try:
                    confidence = float(item[1])
                except (TypeError, ValueError):
                    confidence = 0.0
            else:
                continue
            text = text.strip()
            if text:
                lines.append(OcrLine(text=text, confidence=confidence))
        if not lines:
            result = OcrResult()
        else:
            total_weight = sum(max(1, len(line.text)) for line in lines)
            confidence = sum(
                line.confidence * max(1, len(line.text)) for line in lines
            ) / total_weight
            result = OcrResult(
                text=" ".join(line.text for line in lines),
                confidence=round(confidence, 6),
                lines=lines,
            )
        result.backend = self.name
        return result


class PaddleOCRBackend(BaseOCRBackend):
    name = "paddleocr"

    def __init__(self, engine: Any | None = None) -> None:
        self._engine = engine

    def _get_engine(self) -> Any:
        if self._engine is None:
            try:
                from paddleocr import PaddleOCR
            except ImportError as exc:
                raise RuntimeError(
                    "未安装 PaddleOCR。默认请使用 rapidocr 后端；"
                    "或按 PaddleOCR 官方文档安装 paddleocr 与 paddlepaddle。"
                ) from exc
            try:
                self._engine = PaddleOCR(use_angle_cls=False, lang="ch", show_log=False)
            except TypeError:
                self._engine = PaddleOCR(lang="ch")
        return self._engine

    def recognize(self, image: np.ndarray) -> OcrResult:
        bgr = _to_bgr(image)
        engine = self._get_engine()
        try:
            raw = engine.ocr(bgr, cls=False)
        except TypeError:
            raw = engine.ocr(bgr)

        lines: list[OcrLine] = []
        if raw:
            page = raw[0] if isinstance(raw, list) and raw else raw
            if page:
                for item in page:
                    if isinstance(item, dict):
                        texts = item.get("rec_texts") or []
                        scores = item.get("rec_scores") or []
                        boxes = item.get("rec_polys") or item.get("dt_polys") or []
                        for index, text in enumerate(texts):
                            score = float(scores[index]) if index < len(scores) else 0.0
                            box = boxes[index] if index < len(boxes) else None
                            lines.append(OcrLine(text=str(text), confidence=score, box=box))
                    elif isinstance(item, (list, tuple)) and len(item) >= 2:
                        box = item[0]
                        payload = item[1]
                        if isinstance(payload, (list, tuple)) and len(payload) >= 2:
                            lines.append(
                                OcrLine(
                                    text=str(payload[0]),
                                    confidence=float(payload[1]),
                                    box=box,
                                )
                            )
        result = _combine_lines(lines)
        result.backend = self.name
        return result


_BACKEND_CACHE: dict[str, BaseOCRBackend] = {}


def resolve_backend_name(name: str | None) -> str:
    requested = (name or "rapidocr").strip().lower()
    if requested == "auto":
        return "paddleocr" if importlib.util.find_spec("paddleocr") else "rapidocr"
    if requested not in {"rapidocr", "paddleocr"}:
        raise ValueError(f"不支持的 OCR 后端：{name!r}")
    return requested


def create_backend(name: str | None = "rapidocr", force_new: bool = False) -> BaseOCRBackend:
    resolved = resolve_backend_name(name)
    if resolved in _BACKEND_CACHE and not force_new:
        return _BACKEND_CACHE[resolved]
    if resolved == "rapidocr":
        backend: BaseOCRBackend = RapidOCRBackend()
    elif resolved == "paddleocr":
        backend = PaddleOCRBackend()
    else:
        raise ValueError(f"不支持的 OCR 后端：{name!r}")
    _BACKEND_CACHE[resolved] = backend
    return backend


def clear_backend_cache() -> None:
    _BACKEND_CACHE.clear()


def prepare_cell_image(cell_image: np.ndarray) -> np.ndarray:
    if cell_image is None or cell_image.size == 0:
        return np.full((64, 64, 3), 255, dtype=np.uint8)
    if cell_image.ndim == 3:
        gray = cv2.cvtColor(cell_image, cv2.COLOR_BGR2GRAY)
    else:
        gray = cell_image
    height, width = gray.shape[:2]
    scale = 1.0
    if height < 108:
        scale = min(3.0, 108.0 / max(1, height))
    if width * scale > 1800:
        scale = max(1.0, 1800.0 / max(1, width))
    if scale > 1.01:
        gray = cv2.resize(
            gray,
            (max(1, int(round(width * scale))), max(1, int(round(height * scale)))),
            interpolation=cv2.INTER_CUBIC,
        )
    denoised = cv2.bilateralFilter(gray, d=5, sigmaColor=40, sigmaSpace=40)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    enhanced = clahe.apply(denoised)
    padded = cv2.copyMakeBorder(
        enhanced, 14, 14, 14, 14, cv2.BORDER_CONSTANT, value=255
    )
    return cv2.cvtColor(padded, cv2.COLOR_GRAY2BGR)


def cell_has_ink(cell_image: np.ndarray, ink_ratio_threshold: float = 0.002) -> bool:
    if cell_image is None or cell_image.size == 0:
        return False
    gray = (
        cv2.cvtColor(cell_image, cv2.COLOR_BGR2GRAY)
        if cell_image.ndim == 3
        else cell_image
    )
    if float(gray.std()) < 2.0:
        return False
    _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    ink_ratio = float(np.count_nonzero(binary)) / float(binary.size)
    return ink_ratio >= ink_ratio_threshold


def recognize_cell(
    backend: BaseOCRBackend,
    cell_image: np.ndarray,
    medium_threshold: float = 0.90,
) -> OcrResult:
    if not cell_has_ink(cell_image):
        return OcrResult(backend=backend.name)
    prepared = prepare_cell_image(cell_image)
    primary = backend.recognize(prepared)
    if primary.text.strip() and primary.confidence >= medium_threshold:
        return primary
    raw = backend.recognize(_to_bgr(cell_image))
    if raw.text.strip() and (
        not primary.text.strip() or raw.confidence > primary.confidence + 0.005
    ):
        return raw
    return primary
