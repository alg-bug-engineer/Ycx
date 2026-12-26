# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import pytest

from plane.utils.wiki_documents import block_anchor, page_terms

pytestmark = pytest.mark.unit


def test_anchor_matches_js_textencoder_and_keeps_empty_indices():
    assert block_anchor(0, "hello") == "wiki-block-0-4f9f2cab"
    assert block_anchor(3, "超温\u00a0时间点   前后各 5 分钟🌳") == "wiki-block-3-cd31c6cd"
    source = """
        <h1>一级</h1><p></p><h2>二级</h2>
        <ul><li><p>超温&nbsp;时间点 <strong>前后各 5 分钟🌳</strong></p></li></ul>
        <h2>下节</h2><pre>sample()</pre>
    """
    terms = page_terms(source, "", "title")
    assert terms[2]["paths"] == ["一级 / 二级"]
    assert terms[2]["anchor"] == "wiki-block-3-cd31c6cd"
    assert terms[-1]["paths"] == ["一级 / 下节"]


def test_table_rows_keep_column_names_and_do_not_index_cell_paragraphs_twice():
    source = """
        <h3>机柜</h3>
        <table>
        <tr><th><p>类型</p></th><th><p>回放时间</p></th></tr>
        <tr><td><p>视频</p></td><td>前后 5 分钟</td></tr>
        <tr><td>轨迹</td><td>最近 30 秒</td></tr>
        </table><table><tr><td>不继承</td><td>另一张表</td></tr></table>
    """
    terms = page_terms(source, "", "title")
    assert len(terms) == 5
    assert terms[2]["text"] == "类型：视频 | 回放时间：前后 5 分钟"
    assert terms[2]["anchor"] == block_anchor(2, "视频前后5分钟")
    assert terms[3]["text"] == "类型：轨迹 | 回放时间：最近 30 秒"
    assert terms[4]["text"] == "不继承 | 另一张表"


def test_block_ids_are_stable_and_only_used_when_unique():
    key = "659b5282-b32c-491e-abe1-de80310f34be"
    block = f'<p data-id="{key}">有标识</p>'
    (old,) = page_terms(block, "", "title")
    moved = page_terms("<p>开头</p>" + block, "", "title")[-1]
    assert moved["block_id"] == old["id"] == key
    assert moved["anchor"] != old["anchor"]
    assert all(not term["block_id"] for term in page_terms(block * 2, "", "title"))
    assert page_terms("<div>其他内容</div>", "", "title")[0]["text"] == "其他内容"
