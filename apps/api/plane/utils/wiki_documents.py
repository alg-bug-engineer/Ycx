# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Build searchable passages from the HTML that the reader can actually open."""

import re
from collections import Counter

from bs4 import BeautifulSoup

_BLOCKS = ("h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "pre", "tr")
_UUID = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
# ECMAScript /\s/g (including BOM). Python \s also matches several C0 controls.
_SPACE = re.compile(r"[\t-\r \xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff]+")


def block_anchor(index: int, text: str) -> str:
    """Match the reader's FNV-1a over TextEncoder(node.textContent without whitespace)."""
    value = 2166136261
    for byte in _SPACE.sub("", text).encode("utf-8"):
        value = ((value ^ byte) * 16777619) & 0xFFFFFFFF
    return f"wiki-block-{index}-{value:08x}"


def _blocks(soup):
    for node in soup.find_all(_BLOCKS):
        if node.name != "tr" and node.find_parent("tr"):
            continue
        if node.name == "li" and node.find(["p", "li"]):
            continue
        yield node


def _table_row(node, headers):
    # Scope headers to their table. Retain empty cells to avoid shifting values
    # under a different column heading.
    cells = node.find_all(["th", "td"], recursive=False)
    values = [cell.get_text(" ", strip=True) for cell in cells]
    table = id(node.find_parent("table"))
    if not any(values):
        return "", ""
    if all(cell.name == "th" for cell in cells) or node.find_parent("thead"):
        headers[table] = values
        return "表头", " | ".join(values)
    names = headers.get(table, [])
    if names and len(values) == len(names):
        text = " | ".join(f"{name}：{value}" if name else value for name, value in zip(names, values, strict=True))
    else:
        text = " | ".join(values)
        if names:
            text = "表头 " + " | ".join(names) + "；本行 " + text
    return values[0] or "表格行", text


def page_terms(html: str, fallback: str, title: str) -> list[dict]:
    soup = BeautifulSoup(html or "", "html.parser")
    ids = Counter(node["data-id"] for node in soup.find_all(attrs={"data-id": True}))
    hierarchy = {}
    headers = {}
    terms = []
    for index, node in enumerate(_blocks(soup)):
        raw = node.get_text()
        text = node.get_text(" ", strip=True)
        if not text:
            continue
        label = f"段落 {index + 1}"
        if node.name.startswith("h"):
            level = int(node.name[1])
            hierarchy = {depth: heading for depth, heading in hierarchy.items() if depth < level}
            hierarchy[level] = text[:150]
            label = text
        elif node.name == "tr":
            label, text = _table_row(node, headers)
            if not text:
                continue
        anchor = block_anchor(index, raw)
        block_id = node.get("data-id", "")
        if not _UUID.fullmatch(block_id) or ids[block_id] != 1:
            block_id = ""
        terms.append(
            {
                "id": block_id or anchor,
                "block_id": block_id,
                "title": label[:150],
                "text": text,
                "aliases": [],
                "paths": [" / ".join(hierarchy.values())] if hierarchy else [],
                "anchor": anchor,
            }
        )
    if not terms:
        terms.append(
            {
                "id": "document",
                "block_id": "",
                "anchor": "",
                "title": title,
                "paths": [],
                "aliases": [],
                "text": soup.get_text(" ", strip=True) or fallback or title,
            }
        )
    return terms
