"""Prepare a shared PNG preview and a report from successful database results."""

import asyncio
import math
import re
from decimal import Decimal
from html import escape
from numbers import Real
from pathlib import Path
from typing import Any, Dict, Sequence
from uuid import uuid4

from .chart_fonts import apply_chart_font_fallback, find_chart_font
from .chart_images import publish_image

PREVIEW_ATTRIBUTE = "data-neu-chart-preview"


def remember_query_result(
    state: Dict[str, Any], columns: Sequence[str], rows: Sequence[Any]
) -> None:
    """Keep a bounded sample of the most recent successful SQL result."""
    state["analysis_query_result"] = {
        "columns": list(columns),
        "rows": [list(row) for row in rows[:50]],
        "total_rows": len(rows),
    }


def _numeric(value: Any) -> bool:
    return (
        isinstance(value, (Real, Decimal))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _draw_preview(result: Dict[str, Any], path: Path) -> None:
    # FigureCanvasAgg avoids opening a desktop matplotlib window.
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    from matplotlib.font_manager import FontProperties

    font_path = find_chart_font()
    font = FontProperties(fname=font_path) if font_path else FontProperties()

    columns, rows = result["columns"], result["rows"]
    value_index = next(
        (
            i
            for i in range(len(columns))
            if rows and all(i < len(row) and _numeric(row[i]) for row in rows)
        ),
        None,
    )
    if value_index is None:
        labels = ["结果行数"]
        values = [result["total_rows"]]
        title = "查询结果行数"
    else:
        label_index = next(
            (
                i
                for i in range(len(columns))
                if i != value_index
                and rows
                and all(i < len(row) and not _numeric(row[i]) for row in rows)
            ),
            None,
        )
        labels = [
            str(row[label_index])[:24]
            if label_index is not None
            else columns[value_index]
            if len(rows) == 1
            else str(i + 1)
            for i, row in enumerate(rows[:12])
        ]
        values = [float(row[value_index]) for row in rows[:12]]
        title = "查询结果指标对比"
        if result["total_rows"] > len(values):
            title += f"（前{len(values)}行）"

    figure = Figure(figsize=(8, 4.5), dpi=140, layout="constrained")
    FigureCanvasAgg(figure)
    ax = figure.subplots()
    bars = ax.bar(range(len(values)), values, color="#447bc4")
    ax.set_xticks(
        range(len(labels)),
        labels,
        fontproperties=font,
        rotation=25 if len(labels) > 5 else 0,
    )
    ax.set_title(title, fontproperties=font, fontsize=14)
    if value_index is not None:
        ax.set_ylabel(str(columns[value_index]), fontproperties=font)
    ax.bar_label(bars, fmt="%.4g", padding=3, fontsize=9)
    ax.margins(y=0.15)
    ax.grid(axis="y", alpha=0.2)
    path.parent.mkdir(parents=True, exist_ok=True)
    if font_path:
        apply_chart_font_fallback(figure, font_path)
    figure.savefig(path, format="png")
    figure.clear()


async def ensure_analysis_preview(state: Dict[str, Any]) -> str | None:
    """Reuse the model's first Python PNG or draw a basic chart from SQL data."""
    from dbgpt.configs.model_config import PILOT_PATH, STATIC_MESSAGE_IMG_PATH

    existing = state.get("analysis_preview_image")
    if existing and existing.startswith("/images/"):
        name = existing.removeprefix("/images/")
        if Path(name).name == name and name.lower().endswith(".png"):
            try:
                with (Path(STATIC_MESSAGE_IMG_PATH) / name).open("rb") as image:
                    if image.read(8) == b"\x89PNG\r\n\x1a\n":
                        return existing
            except OSError:
                pass
    result = state.get("analysis_query_result")
    if result is None:
        return None

    path = (
        Path(PILOT_PATH)
        / "tmp"
        / (state.get("conv_id") or "default")
        / f"analysis_preview_{uuid4().hex[:8]}.png"
    )
    await asyncio.to_thread(_draw_preview, result, path)
    url = publish_image(path, state)
    state["analysis_preview_image"] = url
    return url


def has_primary_chart(html: str) -> bool:
    return bool(
        re.search(r"<img\b[^>]*\bdata-neu-chart-preview=[\"']true[\"']", html, re.I)
    )


def place_primary_chart(html: str, url: str) -> str:
    """Put the same PNG first in the report and mark it for the chat preview."""
    image_pattern = re.compile(r"<img\b[^>]*>", re.I)
    source_pattern = re.compile(r"\bsrc\s*=\s*([\"'])(.*?)\1", re.I)
    primary = None
    for match in image_pattern.finditer(html):
        source = source_pattern.search(match.group())
        if source and source.group(2) == escape(url, quote=True):
            primary = match
            break
    if primary:
        tag = re.sub(
            r"\s+data-neu-chart-preview\s*=\s*([\"']).*?\1",
            "",
            primary.group(),
            flags=re.I,
        )
        tag = re.sub(
            r"^<img", f'<img {PREVIEW_ATTRIBUTE}="true"', tag, count=1, flags=re.I
        )
        if not re.search(r"<(?:svg|canvas|img)\b", html[: primary.start()], re.I):
            return html[: primary.start()] + tag + html[primary.end() :]
        html = html[: primary.start()] + html[primary.end() :]
    else:
        tag = (
            f'<img {PREVIEW_ATTRIBUTE}="true" src="{escape(url, quote=True)}" '
            'alt="分析图表" style="max-width:100%;height:auto">'
        )
    block = f'<figure style="margin:16px 0;text-align:center">{tag}</figure>'
    body = re.search(r"<body\b[^>]*>", html, re.I)
    if body:
        offset = body.end()
        heading = re.search(r"<h1\b[^>]*>.*?</h1\s*>", html[offset:], re.I | re.S)
        if heading and not re.search(
            r"<(?:svg|canvas|img)\b", html[offset : offset + heading.end()], re.I
        ):
            offset += heading.end()
        return html[:offset] + block + html[offset:]
    return block + html


def build_basic_report(state: Dict[str, Any], summary: str) -> str:
    """Provide a readable data report if the agent omitted its HTML report."""
    result = state["analysis_query_result"]
    header = "".join(f"<th>{escape(str(column))}</th>" for column in result["columns"])
    rows = "".join(
        "<tr>" + "".join(f"<td>{escape(str(cell))}</td>" for cell in row) + "</tr>"
        for row in result["rows"]
    )
    return (
        '<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">'
        "<style>body{font-family:Microsoft YaHei,sans-serif;padding:24px;color:#24364b}"
        "table{border-collapse:collapse;width:100%}"
        "th,td{padding:8px;border:1px solid #d9e2ec}"
        "th{background:#eef4fb}p{white-space:pre-wrap}</style></head><body>"
        "<h1>数据分析报告</h1><h2>查询结果</h2>"
        f"<p>查询共返回 {result['total_rows']} 行，"
        f"展示前 {len(result['rows'])} 行。</p>"
        f"<table><thead><tr>{header}</tr></thead><tbody>{rows}</tbody></table>"
        f"<h2>分析结论</h2><p>{escape(summary)}</p></body></html>"
    )
