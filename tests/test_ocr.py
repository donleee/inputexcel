from __future__ import annotations

import re

import cv2
import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from modules.handwriting_ocr import (
    BaseOCRBackend,
    OcrLine,
    OcrResult,
    PaddleOCRBackend,
    RapidOCRBackend,
    _combine_lines,
    cell_has_ink,
    create_backend,
    prepare_cell_image,
    recognize_cell,
    resolve_backend_name,
)
from tests.helpers import text_font_path


def render_text(text: str, *, width: int = 420, height: int = 140, size: int = 64) -> np.ndarray:
    image = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype(text_font_path(text), size)
    draw.text((width / 2, height / 2), text, font=font, fill=(20, 20, 20), anchor="mm")
    return cv2.cvtColor(np.array(image), cv2.COLOR_RGB2BGR)


class FakeEngine:
    def __init__(self, result):
        self.result = result
        self.calls = 0

    def __call__(self, image):
        self.calls += 1
        return self.result, [0.1]


class FakeRecognitionEngine(FakeEngine):
    def text_rec(self, image):
        self.calls += 1
        return [("6281=1", 0.91)], 0.02


class StubBackend(BaseOCRBackend):
    name = "stub"

    def __init__(self, responses: list[OcrResult]):
        self.responses = list(responses)
        self.calls = 0

    def recognize(self, image: np.ndarray) -> OcrResult:
        self.calls += 1
        if self.responses:
            return self.responses.pop(0)
        return OcrResult(backend=self.name)


class TestOcrResultCombination:
    def test_sort_lines_and_same_line_segments(self):
        lines = [
            OcrLine("8666=2", 0.98, [[10, 100], [200, 100], [200, 160], [10, 160]]),
            OcrLine("82831=2", 0.90, [[10, 20], [200, 20], [200, 80], [10, 80]]),
            OcrLine("BG23569=1", 1.00, [[10, 40], [220, 40], [220, 90], [10, 90]]),
        ]
        combined = _combine_lines(lines)
        assert combined.text == "82831=2 BG23569=1\n8666=2"
        assert 0.94 < combined.confidence < 0.97

    def test_empty_lines(self):
        assert _combine_lines([]).is_empty


class TestBackends:
    def test_rapid_backend_parses_fake_engine_result(self):
        result = [
            [[[10, 10], [200, 10], [200, 60], [10, 60]], "82831=2", 0.99],
            [[[10, 80], [200, 80], [200, 130], [10, 130]], "8666=1", 0.97],
        ]
        engine = FakeEngine(result)
        backend = RapidOCRBackend(engine=engine)
        ocr = backend.recognize(np.full((140, 240, 3), 255, dtype=np.uint8))
        assert ocr.backend == "rapidocr"
        assert ocr.text == "82831=2\n8666=1"
        assert ocr.confidence == pytest.approx(0.98, abs=1e-3)
        assert engine.calls == 1

    def test_paddle_backend_parses_v2_shape(self):
        class PaddleEngine:
            def __init__(self):
                self.calls = 0

            def ocr(self, image, cls=False):
                self.calls += 1
                return [
                    [
                        (
                            [[10, 10], [200, 10], [200, 60], [10, 60]],
                            ("82511=3", 0.96),
                        )
                    ]
                ]

        engine = PaddleEngine()
        backend = PaddleOCRBackend(engine=engine)
        ocr = backend.recognize(np.full((100, 200, 3), 255, dtype=np.uint8))
        assert ocr.backend == "paddleocr"
        assert ocr.text == "82511=3"
        assert ocr.confidence == pytest.approx(0.96)
        assert engine.calls == 1

    def test_rapid_backend_uses_line_recognition_for_cell_crops(self):
        engine = FakeRecognitionEngine([])
        backend = RapidOCRBackend(engine=engine)
        ocr = backend.recognize_cell_line(
            np.full((120, 320, 3), 255, dtype=np.uint8)
        )
        assert ocr.text == "6281=1"
        assert ocr.confidence == pytest.approx(0.91)
        assert ocr.backend == "rapidocr"
        assert engine.calls == 1

    def test_resolve_backend_name(self):
        assert resolve_backend_name("rapidocr") == "rapidocr"
        assert resolve_backend_name("auto") in {"rapidocr", "paddleocr"}
        with pytest.raises(ValueError):
            resolve_backend_name("unknown")


class TestCellRecognition:
    def test_prepare_cell_image_upscales_and_pads(self):
        small = np.full((32, 120, 3), 255, dtype=np.uint8)
        prepared = prepare_cell_image(small)
        assert prepared.shape[0] >= 96 + 28
        assert prepared.shape[2] == 3

    def test_cell_has_ink(self):
        text_image = render_text("82831=2", width=320, height=120)
        assert cell_has_ink(text_image)
        blank = np.full((120, 320, 3), 250, dtype=np.uint8)
        assert not cell_has_ink(blank)

    def test_recognize_cell_uses_raw_fallback_for_low_confidence(self):
        text_image = render_text("82831=2", width=320, height=120)
        backend = StubBackend(
            [
                OcrResult(text="8283", confidence=0.55, backend="stub"),
                OcrResult(text="82831=2", confidence=0.99, backend="stub"),
            ]
        )
        result = recognize_cell(backend, text_image, medium_threshold=0.90)
        assert result.text == "82831=2"
        assert backend.calls == 2

    def test_recognize_cell_stops_at_high_confidence(self):
        text_image = render_text("82831=2", width=320, height=120)
        backend = StubBackend(
            [OcrResult(text="82831=2", confidence=0.99, backend="stub")]
        )
        result = recognize_cell(backend, text_image, medium_threshold=0.90)
        assert result.text == "82831=2"
        assert backend.calls == 1

    def test_recognize_cell_skips_blank(self):
        backend = StubBackend([])
        blank = np.full((120, 320, 3), 255, dtype=np.uint8)
        result = recognize_cell(backend, blank)
        assert result.is_empty
        assert backend.calls == 0

    def test_real_rapidocr_recognizes_rendered_cells(self):
        pytest.importorskip("rapidocr_onnxruntime")
        backend = create_backend("rapidocr")
        digit_image = render_text("82831=2", size=60)
        digits = recognize_cell(backend, digit_image, medium_threshold=0.90)
        compact = re.sub(r"\s+", "", digits.text)
        assert "82831=2" in compact
        assert digits.confidence >= 0.85

        date_image = render_text("12月14日", size=58)
        date_result = recognize_cell(backend, date_image, medium_threshold=0.90)
        date_compact = re.sub(r"\s+", "", date_result.text)
        assert "12月14日" in date_compact
