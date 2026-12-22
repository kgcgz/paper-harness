"""Reading text in images with RapidOCR: candidate screening, layout, and crops.

RapidOCR runs ONNX models that ship inside the pip package, so nothing is
downloaded at run time. The engine is created once per process and guarded by
a lock: it is not documented as thread-safe, and candidates are screened from
worker threads. ``rapidocr`` and ``onnxruntime`` are imported here, at their
use site, so the core works without the ``blueprint`` extra.

Boxes are axis-aligned and in the image's pixel coordinates.
"""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from figo.canvas.geometry import BBox
from figo.utils.images import open_rgb
from figo.utils.io import read_json

#: Inline math in a label, ``$...$``; an escaped ``\$`` is no delimiter.
FORMULA = re.compile(r"(?<!\\)\$[^$]*\$")

_ENGINE: Any = None
_LOCK = threading.Lock()


@dataclass(frozen=True)
class TextBox:
    """One line of text the OCR found."""

    text: str
    #: Axis-aligned box around the detected quadrilateral, in image pixels.
    box: BBox
    #: Recognition confidence, 0 to 1.
    score: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "box": self.box.to_list(),
            "score": round(self.score, 3),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TextBox:
        return cls(data["text"], BBox.from_list(data["box"]), float(data["score"]))


def _engine() -> Any:
    global _ENGINE
    if _ENGINE is None:
        try:
            from rapidocr import RapidOCR
        except ImportError as exc:
            raise RuntimeError(
                "reading text in images needs the 'blueprint' extra: "
                "pip install 'figo[blueprint]'"
            ) from exc
        # RapidOCR logs every model it loads at INFO, to its own console
        # handler; its config sets the level, so ask it for warnings only.
        _ENGINE = RapidOCR(params={"Global.log_level": "warning"})
    return _ENGINE


def read_text(png: bytes, *, min_score: float = 0.5) -> list[TextBox]:
    """The lines of text in an image, top to bottom.

    Args:
        png: The image, PNG or any format Pillow reads.
        min_score: Lines recognized with less confidence are dropped.
    """
    import numpy as np

    pixels = np.asarray(open_rgb(png))
    with _LOCK:
        result = _engine()(pixels)
    boxes = getattr(result, "boxes", None)
    if boxes is None:
        return []
    found = []
    for quad, text, score in zip(boxes, result.txts, result.scores, strict=True):
        if float(score) < min_score or not str(text).strip():
            continue
        found.append(
            TextBox(
                str(text).strip(),
                BBox.from_points((float(p[0]), float(p[1])) for p in quad),
                float(score),
            )
        )
    # Reading order: rows about 8 px apart count as one row, then left to right.
    return sorted(found, key=lambda item: (round(item.box.y / 8), item.box.x))


def load_ocr(path: Path) -> list[TextBox]:
    """The lines stored in an OCR file (``blueprint/ocr.json``); none if it is missing."""
    if not path.is_file():
        return []
    return [TextBox.from_dict(item) for item in read_json(path).get("lines", [])]


def words(text: str) -> list[str]:
    """Lowercase words of a label or an OCR line, for matching the two.

    Inline math (``$...$``) is dropped: the image model writes it as Unicode
    and the OCR reads it unreliably, so only the words around it are compared.
    """
    return re.findall(r"[a-z0-9]+", FORMULA.sub(" ", text).casefold())
