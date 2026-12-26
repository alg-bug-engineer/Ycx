# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Read offline Wiki packages without running their code or contacting external resources.

The returned HTML is untrusted executable content for the isolated viewer only.
"""

import base64
import io
import json
import posixpath
import re
import stat
import unicodedata
import zlib
from collections import Counter
from pathlib import PurePosixPath
from urllib.parse import quote, unquote, urlencode, urlsplit
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile

from bs4 import BeautifulSoup
from bs4.builder import ParserRejectedMarkup
from bs4.element import CData, NavigableString, Script, Stylesheet

MIB = 1024 * 1024
MAX_UPLOAD = 16 * MIB
MAX_EXPANDED = 48 * MIB
MAX_FILES = 512
MAX_TERMS = 5000
MAX_TEXT = 6000
MAX_TAGS = 50000
HTML = {".html", ".htm"}
HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
RESOURCE_HINTS = {"prefetch", "preconnect", "dns-prefetch", "prerender", "modulepreload", "preload"}
SCRIPTS = {".js", ".mjs"}
MEDIA = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".avif": "image/avif",
    ".ico": "image/x-icon",
    ".svg": "image/svg+xml",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".ttf": "font/ttf",
    ".otf": "font/otf",
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".ogg": "audio/ogg",
}
ALLOWED = HTML | SCRIPTS | MEDIA.keys() | {".css", ".json", ".md", ".txt", ".map"}
CSS_URL = re.compile(r"""url\(\s*(?:"([^"]*)"|'([^']*)'|([^'"()\s]+))\s*\)""", re.I)
CSS_IMPORT = re.compile(r"""@import\s+(?:url\(\s*)?["']?([^'"\s()]+)["']?\s*\)?\s*;""", re.I)
ASSIGNMENT = re.compile(r"(?:const|var|let)\s+[\w$]+\s*=\s*|window\.[\w$]+\s*=\s*")
INVALID_TEXT = re.compile(r"[\x00\ud800-\udfff]")
TEXT_FIELDS = (
    "definition",
    "logic",
    "formula",
    "example",
    "text",
    "description",
    "scope",
    "window",
    "unit",
    "context",
    "plain",
    "diagnostic",
    "guide",
    "fields",
)


def _name(value: str) -> str:
    value = unicodedata.normalize("NFC", value)
    if (
        not value
        or len(value) > 512
        or not value.isprintable()
        or any(c in value for c in "\\:?#")
        or any(part in ("", ".", "..") for part in value.split("/"))
    ):
        raise ValueError("文件路径无效，请检查压缩包内的文件名。")
    return value


def _unpack(content: bytes) -> tuple[str, dict[str, bytes]]:
    files = {}
    seen = set()
    total = 0
    with ZipFile(io.BytesIO(content)) as archive:
        if len(archive.infolist()) > MAX_FILES:
            raise ValueError(f"压缩包内最多允许 {MAX_FILES} 个文件和目录。")
        for item in archive.infolist():
            name = _name(item.orig_filename.removesuffix("/"))
            kind = stat.S_IFMT(item.external_attr >> 16)
            if (
                kind not in (0, stat.S_IFDIR if item.is_dir() else stat.S_IFREG)
                or item.flag_bits & 1
                or item.compress_type not in (ZIP_STORED, ZIP_DEFLATED)
            ):
                raise ValueError("压缩包包含链接、特殊文件、加密文件或不支持的压缩方式。")
            if name.casefold() in seen:
                raise ValueError("压缩包中存在重名路径。")
            seen.add(name.casefold())
            total += item.file_size
            if total > MAX_EXPANDED or item.file_size > max(MIB, item.compress_size * 200):
                raise ValueError("压缩包展开后超过 48 MiB 或压缩比例异常。")
            if item.is_dir():
                continue
            path = PurePosixPath(name)
            # Ignore build tools and platform metadata. Neither can be referenced as viewer assets.
            if path.name == ".DS_Store" or path.parts[0] == "__MACOSX":
                continue
            if path.suffix.lower() in {".py", ".cjs"} and "tools" in path.parts[:-1]:
                continue
            if path.suffix.lower() not in ALLOWED:
                raise ValueError("压缩包包含不支持的文件类型，请上传离线网页所需的资源。")
            # Bound each inflate operation even if size declarations in the central directory are incorrect.
            with archive.open(item) as stream:
                raw = stream.read(item.file_size + 1)
            if len(raw) != item.file_size:
                raise ValueError("压缩包内的文件长度异常。")
            files[name] = raw
    pages = [name for name in files if PurePosixPath(name).suffix.lower() in HTML]
    indexes = [name for name in pages if posixpath.basename(name).lower() in {"index.html", "index.htm"}]
    if indexes:
        depth = min(name.count("/") for name in indexes)
        pages = [name for name in indexes if name.count("/") == depth]
    if len(pages) != 1:
        raise ValueError("请在压缩包的项目根目录提供唯一的 index.html 入口。")
    return pages[0], files


def _decode(data: bytes) -> str:
    text = data.decode("utf-8-sig")
    if "\x00" in text:
        raise ValueError("网页或脚本包含无效字符。")
    return text


def _inline(soup: BeautifulSoup, files: dict[str, bytes], entry: str, warnings: set[str]) -> None:
    remaining = MAX_EXPANDED - len(files[entry])

    def resolve(url: str, source: str, extensions: set | dict) -> str | None:
        nonlocal remaining
        url = url.strip()
        if not url or url.startswith(("#", "data:")):
            return None
        try:
            target = urlsplit(url)
        except ValueError as exc:
            raise ValueError("网页中的资源地址无效。") from exc
        if target.scheme or target.netloc or url.startswith("//"):
            warnings.add("网页引用了外部资源，离线预览可能不完整。")
            return None
        path = unquote(target.path, errors="strict")
        base = posixpath.dirname(entry if path.startswith("/") else source)
        name = _name(posixpath.normpath(posixpath.join(base, path.lstrip("/"))))
        if name not in files or PurePosixPath(name).suffix.lower() not in extensions:
            raise ValueError("网页引用的本地资源缺失或类型不匹配，请检查文件路径。")
        # Bound repeated references before materializing data URLs or script strings.
        remaining -= 4 * ((len(files[name]) + 2) // 3) + 64
        if remaining < 0:
            raise ValueError("内联资源后的网页过大，请减少重复引用。")
        return name

    def media(url: str, source: str) -> str:
        name = resolve(url, source, MEDIA)
        if not name:
            return url
        mime = MEDIA[PurePosixPath(name).suffix.lower()]
        fragment = urlsplit(url).fragment
        data = base64.b64encode(files[name]).decode("ascii")
        return f"data:{mime};base64,{data}" + (f"#{quote(fragment)}" if fragment else "")

    def css(text: str, source: str, parents: tuple[str, ...] = ()) -> str:
        def replace(match):
            url = next(value for value in match.groups() if value is not None)
            if not url or url.startswith(("#", "data:")):
                return match[0]
            return f'url("{media(url, source)}")'

        def include(match):
            name = resolve(match[1], source, {".css"})
            if not name:
                return ""
            if name == source or name in parents or len(parents) >= 8:
                raise ValueError("CSS 文件循环引用或嵌套层级过深。")
            return css(_decode(files[name]), name, (*parents, source))

        text = CSS_IMPORT.sub(include, text)
        if re.search(r"@import\b", text, re.I):
            raise ValueError("无法处理此样式引用，请先将 CSS 合并为单个文件。")
        return CSS_URL.sub(replace, text)

    for node in soup.find_all("base"):
        node.decompose()
    for node in soup.find_all("meta", attrs={"http-equiv": True}):
        if node["http-equiv"].strip().lower() == "refresh":
            node.decompose()
            warnings.add("已移除网页的自动跳转标签。")
    for node in soup.find_all("link", rel=True):
        # Even relative hints would target the viewer host. Only inline resources are needed.
        if RESOURCE_HINTS.intersection(rel.lower() for rel in node["rel"]):
            node.decompose()
            warnings.add("已移除网页的预加载标签。")
    for node in soup.find_all("style"):
        if node.string:
            node.string = Stylesheet(css(str(node.string), entry))
    for node in soup.find_all(style=True):
        node["style"] = css(node["style"], entry)
    for node in soup.find_all("link", href=True):
        if "stylesheet" in node.get("rel", []):
            name = resolve(node["href"], entry, {".css"})
            if name:
                style = soup.new_tag("style")
                if node.has_attr("media"):
                    style["media"] = node["media"]
                style.string = Stylesheet(re.sub(r"</style", r"<\\/style", css(_decode(files[name]), name), flags=re.I))
                node.replace_with(style)
        elif "icon" in node.get("rel", []):
            node["href"] = media(node["href"], entry)
    for node in soup.find_all("script", src=True):
        name = resolve(node["src"], entry, SCRIPTS)
        if name:
            script = _decode(files[name])
            for attr in ("src", "crossorigin", "integrity"):
                node.attrs.pop(attr, None)
            node.string = Script(re.sub(r"</script", r"<\\/script", script, flags=re.I))
            if node.has_attr("defer") and soup.body and node.get("type") != "module":
                soup.body.append(node.extract())
    for node in soup.find_all(["img", "source", "video", "audio", "track", "input"]):
        for attr in ("src", "poster"):
            if node.has_attr(attr):
                node[attr] = media(node[attr], entry)
        if node.has_attr("srcset") and "data:" not in node["srcset"]:
            items = []
            for candidate in node["srcset"].split(","):
                parts = candidate.split(maxsplit=1)
                if parts:
                    items.append(" ".join([media(parts[0], entry), *parts[1:]]))
            node["srcset"] = ", ".join(items)


def _text(value, depth=0):
    if depth > 8 or value is None:
        return ""
    if isinstance(value, (list, dict)):
        items = value.values() if isinstance(value, dict) else value
        return " ".join(_text(item, depth + 1) for item in items)[:MAX_TEXT]
    return " ".join(str(value).split())[:MAX_TEXT]


def _list(value) -> list[str]:
    if not isinstance(value, list) or len(value) > 128 or any(not isinstance(item, str) for item in value):
        raise ValueError("词条的路径和别名应为字符串列表，最多各 128 项。")
    return [item.strip()[:512] for item in value if item.strip()]


def _structured_terms(soup: BeautifulSoup) -> list[dict]:
    # Read only literal JSON, never evaluate assignments or use a JavaScript runtime.
    for node in soup.find_all("script"):
        script = str(node.string or "").strip()
        match = ASSIGNMENT.match(script)
        start = match.end() if match else 0
        if not script.startswith("{", start):
            continue
        try:
            data, _ = json.JSONDecoder().raw_decode(script, start)
        except ValueError:
            continue
        if not isinstance(data.get("terms"), list):
            continue
        rows = data["terms"]
        if len(rows) > MAX_TERMS:
            raise ValueError(f"词条数量不能超过 {MAX_TERMS}。")
        terms = []
        seen = set()
        for row in rows:
            if not isinstance(row, dict):
                raise ValueError("词条格式无效。")
            key, title = row.get("id"), row.get("title")
            if not isinstance(key, str) or not re.fullmatch(r"[\w.-]{1,128}", key) or key in seen:
                raise ValueError("词条 ID 缺失、重复或格式无效。")
            if not isinstance(title, str) or not title.strip():
                raise ValueError("词条缺少标题。")
            seen.add(key)
            category = row.get("cat")
            params = {"view": category} if isinstance(category, str) and 0 < len(category) <= 128 else {}
            params["id"] = key
            terms.append(
                {
                    "id": key,
                    "title": title.strip()[:255],
                    "paths": _list(row.get("paths", [])),
                    "aliases": _list(row.get("aliases", [])),
                    "text": "\n".join(_text(row[k]) for k in TEXT_FIELDS if k in row)[:MAX_TEXT],
                    "anchor": urlencode(params),
                }
            )
        return terms
    return []


def _static_terms(soup: BeautifulSoup, title: str, warnings: set[str]) -> list[dict]:
    """Use native heading IDs for links, keeping any preamble at the document root."""
    body = soup.body or soup
    sections = body.find(HEADINGS, id=True) is not None
    counts = Counter(tag["id"] for tag in soup.find_all(id=True)) if sections else {}
    terms = []
    parts = []
    raw_id = ""
    label = title

    def finish():
        text = " ".join(parts)
        if not raw_id and not text:
            return
        if len(terms) >= MAX_TERMS:
            raise ValueError(f"词条数量不能超过 {MAX_TERMS}。")
        if len(text) > MAX_TEXT:
            warnings.add(f"静态正文过长，每个词条仅索引前 {MAX_TEXT} 个字符。")
        if len(label) > 255:
            warnings.add("静态词条标题过长，仅索引前 255 个字符。")
        terms.append(
            {
                "id": f"section:{raw_id}" if raw_id else "document",
                "title": label[:255],
                "paths": [],
                "aliases": [],
                "text": text[:MAX_TEXT],
                "anchor": quote(raw_id, safe=""),
            }
        )

    for node in body.descendants:
        if node.name in HEADINGS and node.has_attr("id"):
            finish()
            parts.clear()
            raw_id = node["id"]
            # Match the viewer's 255 UTF-16 code unit limit. Never truncate identifiers.
            if not raw_id.strip() or not raw_id.isprintable() or len(f"section:{raw_id}".encode("utf-16-le")) > 510:
                raise ValueError("标题锚点 ID 为空、过长或包含无效字符。")
            fragment = quote(raw_id, safe="")
            if counts[raw_id] != 1 or (fragment != raw_id and fragment in counts):
                raise ValueError("标题锚点 ID 重复或与其他元素的地址冲突。")
            if node.find(HEADINGS, id=True):
                raise ValueError("带锚点的标题不能互相嵌套。")
            label = node.get_text(" ", strip=True) or raw_id
        # Match BeautifulSoup.get_text, excluding scripts, comments, styles and template strings.
        elif type(node) in (NavigableString, CData) and not (sections and node.parent.name == "title"):
            if word := node.strip():
                parts.append(word)
    finish()
    return terms


def _parse(filename: str, content: bytes) -> dict:
    extension = PurePosixPath(filename).suffix.lower()
    if not content or len(content) > MAX_UPLOAD:
        raise ValueError("文件为空或超过 16 MiB。")
    if extension == ".zip":
        entry, files = _unpack(content)
    elif extension in HTML:
        entry = _name(filename)
        files = {entry: content}
    else:
        raise ValueError("请上传 HTML 或 ZIP 离线网页。")
    if len(files[entry]) > MAX_UPLOAD:
        raise ValueError("入口 HTML 不能超过 16 MiB。")
    markup = _decode(files[entry])
    if sum(1 for _ in re.finditer(r"<[a-zA-Z]", markup)) > MAX_TAGS:
        raise ValueError("网页标签数量过多。")
    soup = BeautifulSoup(markup, "html.parser")
    if not soup.find(True):
        raise ValueError("网页没有有效标签或结构过大。")
    title = (soup.title.get_text(" ", strip=True) if soup.title else "") or PurePosixPath(entry).stem
    warnings = set()
    _inline(soup, files, entry, warnings)
    terms = _structured_terms(soup)
    if not terms:
        if soup.find("script"):
            warnings.add("未识别结构化词条，仅索引静态正文，脚本动态生成的内容可能无法检索。")
        terms = _static_terms(soup, title, warnings)
        if not terms:
            warnings.add("未找到可索引的静态正文。")
    html = str(soup)
    if len(html.encode("utf-8")) > MAX_EXPANDED:
        raise ValueError("内联资源后的网页超过 48 MiB。")
    # JSON literals can contain escaped nulls/surrogates that PostgreSQL cannot store.
    if any(
        INVALID_TEXT.search(value)
        for term in terms
        for value in (term["title"], term["text"], *term["paths"], *term["aliases"])
    ):
        raise ValueError("词条包含无效字符。")
    return {"title": title[:150], "entry": entry, "html": html, "terms": terms, "warnings": sorted(warnings)}


def parse_package(filename: str, content: bytes) -> dict:
    """Parse UTF-8 HTML or an offline ZIP. Reject invalid packages with a user-facing error."""
    try:
        return _parse(filename, content)
    except UnicodeError as exc:
        raise ValueError("请使用 UTF-8 编码的网页和资源文件名。") from exc
    except (
        BadZipFile,
        zlib.error,
        NotImplementedError,
        EOFError,
        RecursionError,
        OSError,
        ParserRejectedMarkup,
    ) as exc:
        raise ValueError("压缩包或网页格式无效，请检查文件是否完整。") from exc
