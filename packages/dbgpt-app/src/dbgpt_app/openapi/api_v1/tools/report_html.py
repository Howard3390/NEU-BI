"""Repair incorrectly escaped report markup and detect truncated documents."""

import json
import re

_ESCAPED_ATTRIBUTE = re.compile(r"<[a-z][^<>]*?=\s*\\+[\"']", re.IGNORECASE)


def normalize_report_html(html: str) -> str:
    """Decode a leaked JSON string or repair only malformed tag delimiters."""
    if not _ESCAPED_ATTRIBUTE.search(html):
        return html
    try:
        return json.loads('"' + html + '"')
    except json.JSONDecodeError:
        # A mixed document may contain normal markup alongside escaped markup.
        # Repair its tags without modifying intentional escapes in JS/CSS bodies.
        return re.sub(
            r"<[a-z][^<>]*>",
            lambda match: re.sub(r"\\+([\"'])", r"\1", match.group())
            if _ESCAPED_ATTRIBUTE.search(match.group())
            else match.group(),
            html,
            flags=re.IGNORECASE,
        )


def report_html_error(html: str) -> str | None:
    """Require a complete report before reporting successful rendering."""
    full_document = re.search(r"<!doctype\s+html\b|<html\b", html, re.IGNORECASE)
    has_end = re.search(r"</(?:body|html)\s*>", html, re.IGNORECASE)
    incomplete_tag = re.search(r"</?[a-z][^<>]*$", html.rstrip(), re.IGNORECASE)
    if (full_document and not has_end) or incomplete_tag:
        return (
            "HTML 报告内容未生成完整，可能已达到模型单次输出长度限制。"
            "请不要结束任务。对于长报告，使用 code_interpreter 在 PLOT_DIR 下"
            "创建 report.html，可分多次追加完整章节，最后补齐 </body></html>，"
            "再调用 html_interpreter(file_path=报告绝对路径) 一次性渲染。"
            "也可以精简 HTML 后重新提交完整报告。"
        )
    if _ESCAPED_ATTRIBUTE.search(html):
        return "HTML 属性引号转义错误，报告尚未渲染。请修正 HTML 后重新提交完整报告。"
    return None
