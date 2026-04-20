"""Vision 공용 유틸.

OpenCV 이미지에 한글 텍스트를 그리는 헬퍼.
OpenCV putText는 한글을 그리지 못하므로 Pillow로 렌더링한 뒤 합성.
"""

from __future__ import annotations

import platform
from functools import lru_cache

import cv2
import numpy as np


if platform.system() == "Windows":
    FONT_PATH = "C:/Windows/Fonts/malgun.ttf"
else:
    FONT_PATH = "/usr/share/fonts/truetype/nanum/NanumGothic.ttf"


@lru_cache(maxsize=8)
def _get_font(size: int):
    from PIL import ImageFont

    return ImageFont.truetype(FONT_PATH, size)


def put_korean(
    image: np.ndarray,
    text: str,
    pos: tuple[int, int],
    color: tuple[int, int, int] = (0, 255, 0),
    size: int = 20,
) -> np.ndarray:
    """한글 텍스트를 이미지에 그립니다. color는 OpenCV 규약(BGR)."""
    from PIL import Image, ImageDraw

    pil = Image.fromarray(cv2.cvtColor(image, cv2.COLOR_BGR2RGB))
    ImageDraw.Draw(pil).text(
        pos, text, font=_get_font(size), fill=(color[2], color[1], color[0])
    )
    return cv2.cvtColor(np.array(pil), cv2.COLOR_RGB2BGR)
