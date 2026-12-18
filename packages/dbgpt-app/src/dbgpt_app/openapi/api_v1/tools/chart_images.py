"""Publish generated chart files from the current agent's workspace."""

import logging
import os
import re
import shutil
import uuid
from html import escape, unescape
from pathlib import Path
from urllib.parse import unquote
from urllib.request import url2pathname

logger = logging.getLogger(__name__)
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp"}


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


def resolve_report_images(html, react_state, file_path=""):
    """Rewrite local image references to browser-accessible chart URLs."""
    roots = image_roots(react_state)
    source_dirs = (Path(file_path).resolve().parent, *roots) if file_path else roots

    def resolve_source(raw_src: str) -> str | None:
        src = unescape(raw_src).strip()
        if re.match(r"^(?:https?:|data:|blob:|//)", src, re.IGNORECASE):
            return None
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
                    if not url:
                        url = publish_image(candidate, react_state)
                    return url
            except (OSError, RuntimeError, ValueError):
                logger.warning("Could not resolve report chart %s", candidate, exc_info=True)

        # Skills may already have published the image. Match only images from
        # this agent, since different conversations can use identical names.
        if not path.is_absolute() or src.startswith("/images/"):
            name = path.name.casefold()
            for url in reversed(react_state.get("generated_images", [])):
                served = url.rsplit("/", 1)[-1]
                original = re.sub(r"^[0-9a-f]{8}_", "", served)
                if name in {served.casefold(), original.casefold()}:
                    return url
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

    return re.sub(
        r"(<(?:script|style|pre|code)\b[^>]*>.*?</(?:script|style|pre|code)\s*>"
        r"|<!--.*?-->|<[^>]*>)|!\[([^\]\r\n]*)\]\(([^)\r\n]+)\)",
        replace_markdown,
        html,
        flags=re.IGNORECASE | re.DOTALL,
    )
