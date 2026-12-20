"""Publish generated chart files from the current agent's workspace."""

import logging
import os
import re
import shutil
import uuid
from html import escape, unescape
from pathlib import Path
from urllib.parse import unquote, urlsplit
from urllib.request import url2pathname

logger = logging.getLogger(__name__)
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp"}
MARKDOWN_IMAGE_PATTERN = re.compile(
    r"(<(?:script|style|pre|code)\b[^>]*>.*?</(?:script|style|pre|code)\s*>"
    r"|<!--.*?-->|<[^>]*>)|!\[([^\]\r\n]*)\]\(([^)\r\n]+)\)",
    flags=re.IGNORECASE | re.DOTALL,
)


def image_roots(react_state):
    from dbgpt.configs.model_config import PILOT_PATH

    cid = react_state.get("conv_id") or "default"
    home = Path(os.environ.get("DBGPT_HOME", "~/.dbgpt")).expanduser()
    roots = [
        Path(PILOT_PATH) / "tmp" / cid,
        Path(PILOT_PATH) / "data" / cid,
        home / "workspace" / "op_snapshots" / cid,
    ]
    if react_state.get("output_dir"):
        roots.append(Path(react_state["output_dir"]) / cid)
    return tuple(dict.fromkeys(root.resolve() for root in roots))


def snapshot_images(roots):
    """Record timestamps as well as names so overwritten charts are detected."""
    images = {}
    for root in roots:
        for directory, _, files in os.walk(root):
            for name in files:
                path = Path(directory) / name
                if path.suffix.lower() not in IMAGE_EXTS:
                    continue
                try:
                    path = path.resolve()
                    if path.is_relative_to(root) and path.is_file():
                        stat = path.stat()
                        images[path] = (stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size)
                except (OSError, RuntimeError, ValueError):
                    continue
    return images


def publish_image(path, react_state):
    from dbgpt.configs.model_config import STATIC_MESSAGE_IMG_PATH

    static_dir = Path(STATIC_MESSAGE_IMG_PATH)
    static_dir.mkdir(parents=True, exist_ok=True)
    name = f"{uuid.uuid4().hex[:8]}_{path.name}"
    shutil.copy2(path, static_dir / name)
    url = f"/images/{name}"
    urls = react_state.setdefault("generated_images", [])
    path_urls = react_state.setdefault("generated_image_paths", {})
    previous = path_urls.get(str(path))
    if previous in urls:
        urls.remove(previous)
    if previous and previous == react_state.get("analysis_preview_image"):
        react_state["analysis_preview_image"] = url
    path_urls[str(path)] = url
    urls.append(url)
    return url


def publish_changed_images(roots, before, react_state):
    urls = []
    for path, version in sorted(
        snapshot_images(roots).items(),
        key=lambda item: (item[0].name.lower() != "analysis_preview.png", item[1][0]),
    ):
        if before.get(path) != version:
            try:
                url = publish_image(path, react_state)
                urls.append(url)
                if path.suffix.lower() == ".png" and not react_state.get("analysis_preview_image"):
                    react_state["analysis_preview_image"] = url
            except OSError:
                logger.warning("Could not publish generated chart %s", path, exc_info=True)
    return urls


def is_published_image_url(url: str) -> bool:
    """Check a local /images URL against the actual static directory."""
    from dbgpt.configs.model_config import STATIC_MESSAGE_IMG_PATH

    try:
        parsed = urlsplit(url)
        if parsed.scheme or parsed.netloc or not parsed.path.startswith("/images/"):
            return False
        name = unquote(parsed.path.removeprefix("/images/"))
        if not name or "/" in name or "\\" in name or Path(name).name != name:
            return False
        root = Path(STATIC_MESSAGE_IMG_PATH).resolve()
        path = (root / name).resolve()
        return path.is_relative_to(root) and path.is_file()
    except (OSError, RuntimeError, ValueError):
        return False


def published_image_urls(react_state):
    return [
        url
        for url in react_state.get("generated_images", [])
        if is_published_image_url(url)
    ]


def report_image_error(html: str, react_state) -> str | None:
    """Reject references to non-existent published charts before showing a report."""
    sources = [
        next(value for value in match.groups() if value is not None)
        for match in re.finditer(
            r"<img\b[^>]*?\s+src\s*=\s*(?:\"([^\"]*)\"|'([^']*)'|([^\s>]+))",
            html,
            flags=re.IGNORECASE,
        )
    ]
    sources.extend(
        match.group(3)
        for match in MARKDOWN_IMAGE_PATTERN.finditer(html)
        if match.group(3) is not None
    )
    missing = []
    for raw_src in sources:
        src = unescape(raw_src).strip()
        if src.startswith("/images/") and not is_published_image_url(src):
            if src not in missing:
                missing.append(src)
    if not missing:
        return None
    available = published_image_urls(react_state)
    logger.warning("Cannot render report: missing image URLs %s", missing)
    return (
        "HTML 报告尚未渲染，以下图表文件不存在：\n"
        + "\n".join(missing)
        + "\n请调用 code_interpreter 生成缺失图表，或使用实际已存在的对应图表 URL。"
        "必须使用工具返回的完整真实 URL，禁止猜测文件名。"
        "修正后重新调用 html_interpreter 提交完整报告，再结束任务。"
        + ("\n本轮已经生成的可用图片：\n" + "\n".join(available) if available else "")
    )


def resolve_report_images(html, react_state, file_path=""):
    """Rewrite local image references to browser-accessible chart URLs."""
    roots = image_roots(react_state)
    source_dirs = (Path(file_path).resolve().parent, *roots) if file_path else roots

    def resolve_source(raw_src: str) -> str | None:
        src = unescape(raw_src).strip()
        if re.match(r"^(?:https?:|data:|blob:|//)", src, re.IGNORECASE):
            return None
        if is_published_image_url(src):
            return src
        if src.lower().startswith("file://"):
            try:
                src = url2pathname(src[7:])
            except OSError:
                return None
        else:
            src = unquote(src)
        path = Path(src)
        if path.suffix.lower() not in IMAGE_EXTS:
            return None

        candidates = [path] if path.is_absolute() else [d / path for d in source_dirs]
        for candidate in candidates:
            try:
                candidate = candidate.resolve()
                if not any(candidate.is_relative_to(root) for root in roots):
                    continue
                if candidate.is_file():
                    url = react_state.get("generated_image_paths", {}).get(str(candidate))
                    if not url or not is_published_image_url(url):
                        url = publish_image(candidate, react_state)
                    return url
            except (OSError, RuntimeError, ValueError):
                logger.warning("Could not resolve report chart %s", candidate, exc_info=True)

        # Skills may already have published the image. Match only images from
        # this agent, since different conversations can use identical names.
        if not path.is_absolute() or src.startswith("/images/"):
            name = path.name.casefold()
            original_name = re.sub(r"^[0-9a-f]{8}_", "", name)
            matches = []
            for url in published_image_urls(react_state):
                served = url.rsplit("/", 1)[-1].casefold()
                original = re.sub(r"^[0-9a-f]{8}_", "", served)
                if name == served:
                    return url
                if original_name == original:
                    matches.append(url)
            if len(matches) == 1:
                return matches[0]
        return None

    def replace(match):
        prefix, quote, raw_src = match.groups()
        url = resolve_source(raw_src)
        if url:
            return f"{prefix}{quote}{escape(url, quote=True)}{quote}"
        return match.group(0)

    html = re.sub(
        r"(<img\b[^>]*?\s+src\s*=\s*)([\"'])(.*?)\2",
        replace,
        html,
        flags=re.IGNORECASE,
    )

    # A model occasionally embeds Markdown image syntax in HTML. Convert only
    # references resolved to this conversation's published images. Leave tags,
    # scripts, comments, and code examples untouched.
    def replace_markdown(match):
        alt, raw_src = match.group(2, 3)
        if alt is None or raw_src is None:
            return match.group(0)
        url = resolve_source(raw_src)
        if url:
            return (
                f'<img src="{escape(url, quote=True)}" '
                f'alt="{escape(unescape(alt), quote=True)}" '
                'style="max-width:100%;height:auto">'
            )
        return match.group(0)

    return MARKDOWN_IMAGE_PATTERN.sub(replace_markdown, html)
