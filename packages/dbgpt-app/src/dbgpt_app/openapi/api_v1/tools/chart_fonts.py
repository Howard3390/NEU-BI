"""Matplotlib defaults and glyph fallback for Chinese chart labels."""

import os
import re
from functools import lru_cache, wraps
from pathlib import Path

_CJK_TEXT = re.compile(r"[\u2e80-\u9fff\uf900-\ufaff\uff00-\uffef]")


@lru_cache(maxsize=32)
def _font_characters(path: str) -> frozenset[int]:
    from matplotlib.ft2font import FT2Font

    return frozenset(FT2Font(path).get_charmap())


@lru_cache(maxsize=1)
def find_chart_font() -> str | None:
    """Prefer Microsoft YaHei and fall back to an installed Chinese font."""
    from matplotlib import font_manager

    windows_fonts = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    for filename in ("msyh.ttc", "msyh.ttf", "simhei.ttf", "simsun.ttc"):
        path = windows_fonts / filename
        if path.is_file():
            try:
                if ord("月") in _font_characters(str(path)):
                    return str(path)
            except (OSError, RuntimeError):
                continue
    for family in (
        "Microsoft YaHei",
        "Noto Sans CJK SC",
        "Noto Sans SC",
        "Source Han Sans SC",
        "SimHei",
        "SimSun",
        "PingFang SC",
        "WenQuanYi Micro Hei",
    ):
        try:
            path = font_manager.findfont(
                font_manager.FontProperties(family=family), fallback_to_default=False
            )
            if ord("月") in _font_characters(path):
                return path
        except (ValueError, OSError, RuntimeError):
            continue
    return None


def apply_chart_font_fallback(figure, font_path: str) -> None:
    """Fill missing Chinese glyphs while keeping the artist's size and style."""
    from matplotlib import font_manager
    from matplotlib.text import Text

    # Materialize lazily generated major/minor tick text before inspecting it.
    for axes in figure.axes:
        for axis in (axes.xaxis, axes.yaxis):
            axis.get_ticklabels(which="both")
    fallback_characters = _font_characters(font_path)
    for text in figure.findobj(match=Text):
        required = {ord(char) for char in _CJK_TEXT.findall(text.get_text())}
        if not required or not required.issubset(fallback_characters):
            continue
        properties = text.get_fontproperties()
        try:
            selected_font = font_manager.findfont(properties, fallback_to_default=False)
            if required.issubset(_font_characters(selected_font)):
                continue
        except (ValueError, OSError, RuntimeError):
            pass
        replacement = properties.copy()
        replacement.set_file(font_path)
        text.set_fontproperties(replacement)


def configure_chart_fonts() -> None:
    """Set a Chinese default and protect generated figures at save time."""
    try:
        import matplotlib
        from matplotlib import font_manager
        from matplotlib.figure import Figure
    except ImportError:
        return

    font_path = find_chart_font()
    if font_path is None:
        return
    font_manager.fontManager.addfont(font_path)
    family = font_manager.FontProperties(fname=font_path).get_name()
    matplotlib.rcParams["font.family"] = [family]
    matplotlib.rcParams["font.sans-serif"] = [family, "DejaVu Sans"]
    matplotlib.rcParams["axes.unicode_minus"] = False

    # This runs inside an isolated Python tool subprocess, so it cannot change
    # Matplotlib settings for other conversations or the web server.
    savefig = Figure.savefig
    if getattr(savefig, "_neu_cjk_fallback", False):
        return

    @wraps(savefig)
    def save_with_chart_fonts(figure, *args, **kwargs):
        apply_chart_font_fallback(figure, font_path)
        return savefig(figure, *args, **kwargs)

    save_with_chart_fonts._neu_cjk_fallback = True
    Figure.savefig = save_with_chart_fonts
