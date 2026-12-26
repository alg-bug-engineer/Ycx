# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import json
import stat
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile, ZipInfo

import pytest

from plane.utils.wiki_package import MAX_FILES, MAX_TEXT, MAX_UPLOAD, MIB, parse_package

pytestmark = pytest.mark.unit


def _zip(files, compression=ZIP_STORED):
    data = BytesIO()
    with ZipFile(data, "w", compression=compression) as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return data.getvalue()


def _encyclopedia(terms):
    data = json.dumps({"terms": terms}, ensure_ascii=False)
    return f"<title>测试百科</title><script>const B={data};</script>".encode()


def test_compiled_entry_and_independent_homonyms():
    rows = [
        {
            "id": key,
            "title": "相同标题",
            "cat": "link",
            "aliases": [alias],
            "paths": [f"{alias}/分类", f"{alias}/历史"],
            "definition": "规则定义",
            "logic": ["步骤一", "步骤二"],
            "example": "输入 5",
            "formula": "x ≥ 5",
        }
        for key, alias in [("first", "甲"), ("second", "乙"), ("third", "丙")]
    ]
    archive = _zip(
        {
            "demo/web/index.html": "<title>源码模板</title>",
            "demo/tools/build.py": "raise RuntimeError()",
            "demo/tools/check.cjs": "throw Error()",
            "demo/index.html": _encyclopedia(rows),
        },
        ZIP_DEFLATED,
    )
    parsed = parse_package("demo.ZIP", archive)
    assert parsed["entry"] == "demo/index.html"
    assert parsed["title"] == "测试百科"
    assert not parsed["warnings"]
    assert "RuntimeError" not in parsed["html"]
    assert len(parsed["terms"]) == 3
    for source, term in zip(rows, parsed["terms"], strict=True):
        assert term["anchor"] == f"view=link&id={source['id']}"
        assert term["paths"] == source["paths"]
        assert term["aliases"] == source["aliases"]
        assert all(word in term["text"] for word in ("规则定义", "步骤二", "输入 5", "x ≥ 5"))


def test_relative_assets_and_script_preservation():
    archive = _zip(
        {
            "site/start.htm": """
            <html><head><link rel="stylesheet" href="styles/demo.css?v=4">
            <script defer src="./js/page.js"></script></head>
            <body><p>正文</p><img src="images/%E5%9B%BE.png"></body></html>
        """,
            "site/styles/demo.css": '@import "common/bg.css";',
            "site/styles/common/bg.css": "p > span { background:url('../../images/图.png') }",
            "site/images/图.png": b"abc",
            "site/js/page.js": 'if (a < b && b > 0) console.log("</script>")',
        }
    )
    result = parse_package("demo.zip", archive)
    html = result["html"]
    assert html.count("data:image/png;base64,YWJj") == 2
    assert "p > span" in html and "if (a < b && b > 0)" in html
    assert "page.js" not in html and "demo.css" not in html
    assert html.index("<script") > html.index("</p>")
    assert html.count("</script>") == 1
    assert result["terms"][0]["text"] == "正文"
    assert any("动态" in warning for warning in result["warnings"])


def test_dynamic_page_warns_without_indexing_source():
    markup = b'<html><body><script src="https://example.org/script.js"></script><script>show();</script></body></html>'
    result = parse_package("app.htm", markup)
    assert result["terms"] == []
    assert any("动态" in warning for warning in result["warnings"])
    assert any("外部" in warning for warning in result["warnings"])


def test_remove_automatic_redirects_and_resource_hints():
    markup = """
        <meta http-equiv=" Refresh " content="0;url=https://example.org/">
        <meta name="description" content="keep">
        <link rel="preFetch" href="https://example.org/a">
        <link rel="PRECONNECT" href="//example.org">
        <link rel="dns-prefetch" href="//example.org">
        <link rel="prerender" href="https://example.org/b">
        <link rel="modulepreload" href="client.js">
        <link rel="alternate preload" href="img.jpg">
        <p>正文</p>
    """
    result = parse_package("app.html", markup.encode())
    assert "example.org" not in result["html"] and "<link" not in result["html"]
    assert "keep" in result["html"]
    assert any("跳转" in warning for warning in result["warnings"])
    assert any("预加载" in warning for warning in result["warnings"])


def test_native_heading_fragments_preserve_preamble_and_section_boundaries():
    markup = """
        <title>操作手册</title><p>开头 <em>说明</em></p>
        <section><h1 id="document">同名</h1><p>甲</p><h2>无锚点</h2><p>乙</p></section>
        <h6 id="图 /?%#&amp;+"><span>同名</span></h6><p>丙</p>
        <script>extra();</script><!-- hidden --><style>body{color:red}</style>
    """
    result = parse_package("app.html", markup.encode())
    preamble, first, last = result["terms"]
    assert (preamble["id"], preamble["title"], preamble["text"], preamble["anchor"]) == (
        "document",
        "操作手册",
        "开头 说明",
        "",
    )
    assert first["title"] == last["title"] == "同名"
    assert first["id"] == "section:document" and first["anchor"] == "document"
    assert first["text"] == "同名 甲 无锚点 乙"
    assert last["id"] == "section:图 /?%#&+"
    assert last["anchor"] == "%E5%9B%BE%20%2F%3F%25%23%26%2B"
    assert last["text"] == "同名 丙"


def test_section_id_survives_renaming_and_reordering_without_synthetic_preamble():
    first = parse_package("app.html", b'<title>title</title><h3 id="item">old</h3>')
    revised = parse_package("app.zip", _zip({"index.html": '<h5 id="other">a</h5><h4 id="item">new</h4>'}))
    assert len(first["terms"]) == 1
    assert first["terms"][0]["id"] == revised["terms"][1]["id"] == "section:item"
    assert revised["terms"][1]["title"] == "new"


def test_structured_terms_take_precedence_over_native_anchors():
    content = _encyclopedia([{"id": "demo", "title": "Entry"}]) + b'<h1 id="demo">App</h1>'
    result = parse_package("index.html", content)
    assert [term["id"] for term in result["terms"]] == ["demo"]


@pytest.mark.parametrize(
    "markup",
    [
        '<h1 id="a">one</h1><h2 id="a">two</h2>',
        '<div id="item"></div><h3 id="item">three</h3>',
        '<h1 id="a/b">one</h1><div id="a%2Fb"></div>',
        '<h2 id="">invalid</h2>',
        '<h1 id="a"><h2 id="b">nested</h2></h1>',
        f'<h1 id="{"x" * 248}">long</h1>',
        f'<h1 id="{"🌳" * 124}">long</h1>',
    ],
)
def test_invalid_native_heading_anchors(markup):
    with pytest.raises(ValueError, match="锚点"):
        parse_package("app.html", markup.encode())


def test_section_limits_and_truncation_warnings(monkeypatch):
    markup = f'<h1 id="one">{"x" * 256}</h1><p>{"y" * MAX_TEXT}</p><h2 id="two">next</h2>'
    result = parse_package("app.html", markup.encode())
    first, last = result["terms"]
    assert len(first["title"]) == 255 and len(first["text"]) == MAX_TEXT
    assert last["text"] == "next"
    assert any("255" in warning for warning in result["warnings"])
    assert any(str(MAX_TEXT) in warning for warning in result["warnings"])
    monkeypatch.setattr("plane.utils.wiki_package.MAX_TERMS", 2)
    with pytest.raises(ValueError, match="数量"):
        parse_package("app.html", ("<p>intro</p>" + markup).encode())


def test_css_cycle_rejected():
    package = _zip(
        {
            "index.html": '<link rel="stylesheet" href="main.css">',
            "main.css": '@import url("style.css");',
            "style.css": '@import "main.css";',
        }
    )
    with pytest.raises(ValueError, match="循环"):
        parse_package("demo.zip", package)


def test_plain_html_and_bounded_search_text():
    result = parse_package("demo.html", b"<p>" + b"x" * (MAX_TEXT + 1) + b"</p>")
    assert result["title"] == "demo"
    assert len(result["terms"][0]["text"]) == MAX_TEXT
    assert result["warnings"]
    result = parse_package("index.html", _encyclopedia([{"id": "abc", "title": "t", "text": "x" * 8000}]))
    assert len(result["terms"][0]["text"]) == MAX_TEXT
    assert result["terms"][0]["anchor"] == "id=abc"


@pytest.mark.parametrize("name", ["../index.html", "/index.html", r"C:\index.html", "x//index.html", "x/./index.html"])
def test_invalid_zip_paths(name):
    with pytest.raises(ValueError, match="路径"):
        parse_package("demo.zip", _zip({name: "<h1>bad</h1>"}))


def test_reject_links_and_duplicate_names():
    link = ZipInfo("alias.js")
    link.create_system = 3
    link.external_attr = (stat.S_IFLNK | 0o777) << 16
    with pytest.raises(ValueError, match="链接"):
        parse_package("demo.zip", _zip({"index.html": "<p>test</p>", link: "target.js"}))
    with pytest.raises(ValueError, match="重名"):
        parse_package("demo.zip", _zip({"index.html": "one", "INDEX.HTML": "two"}))


@pytest.mark.parametrize(
    "files,reason",
    [
        ({"a/index.html": "one", "b/index.html": "two"}, "入口"),
        ({"image.png": b"abc"}, "入口"),
        ({"index.html": "<img src='missing.png'>"}, "缺失"),
        ({"index.html": "<img src='%2E%2E/bad.png'>"}, "路径"),
        ({"index.html": "<p>hello</p>", "program.exe": b"abc"}, "文件类型"),
        ({"index.html": "<script src='image.png'></script>", "image.png": b"abc"}, "类型"),
    ],
)
def test_invalid_package(files, reason):
    with pytest.raises(ValueError, match=reason):
        parse_package("demo.zip", _zip(files))


@pytest.mark.parametrize(
    "rows",
    [
        [{"id": "same", "title": "a"}, {"id": "same", "title": "b"}],
        [{"id": "a", "title": "x", "aliases": [123]}],
        [{"id": "a", "title": "x", "definition": "\x00"}],
        [{"id": "a", "title": ""}],
    ],
)
def test_invalid_terms(rows):
    with pytest.raises(ValueError, match="词条"):
        parse_package("demo.html", _encyclopedia(rows))


def test_size_and_type_limits():
    with pytest.raises(ValueError, match="格式"):
        parse_package("demo.zip", b"not a zip")
    with pytest.raises(ValueError, match="HTML"):
        parse_package("demo.py", b"sample")
    with pytest.raises(ValueError, match="UTF-8"):
        parse_package("demo.html", b"\xff")
    with pytest.raises(ValueError, match="16 MiB"):
        parse_package("demo.zip", b"x" * (MAX_UPLOAD + 1))
    with pytest.raises(ValueError, match="压缩比例"):
        parse_package("demo.zip", _zip({"index.html": b"x" * (2 * MIB)}, ZIP_DEFLATED))
    with pytest.raises(ValueError, match="最多"):
        parse_package("demo.zip", _zip({f"{i}.txt": "" for i in range(MAX_FILES + 1)}))
