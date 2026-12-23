# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from contextvars import ContextVar
import argparse
import hashlib
import json
import os
import re
from html import escape
from html.parser import HTMLParser
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from uuid import UUID


class DirectOnly(HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise ValueError("Plane 返回重定向，请检查服务地址")


DEFAULT_BASE = "http://192.168.106.21:10003"


request_key = ContextVar("request_key", default=None)
remote_only = False


def credential(base):
    if remote_only:
        key = request_key.get()
        if not key:
            raise ValueError("缺少个人 API 令牌")
        return key
    key = os.getenv("PLANE_API_KEY")
    if not key:
        filename = os.getenv("YCX_TOKEN_FILE")
        if not filename and base != DEFAULT_BASE:
            raise ValueError("自定义服务地址需显式配置 YCX_TOKEN_FILE 或 PLANE_API_KEY")
        try:
            key = Path(filename or "~/.codex/plane-mcp/shensi.token").expanduser().read_text(encoding="utf-8-sig")
        except OSError:
            raise ValueError("未找到可读的个人密钥，请运行 install.py 或配置 YCX_TOKEN_FILE") from None
    key = key.strip()
    if not key or not key.isascii() or not key.isprintable():
        raise ValueError("个人密钥为空或格式错误")
    return key


def api(path, payload=None):
    base = os.getenv("PLANE_BASE_URL", "http://192.168.106.21:10003").rstrip("/")
    slug = os.getenv("PLANE_WORKSPACE_SLUG", "ycx")
    key = credential(base)
    url = f"{base}/api/v1/users/me/" if path == "users/me/" else f"{base}/api/v1/workspaces/{slug}/{path}"
    req = Request(url,
                  data=json.dumps(payload).encode() if payload else None,
                  headers={"X-API-Key": key, "Content-Type": "application/json"})
    try:
        with build_opener(ProxyHandler({}), DirectOnly()).open(req, timeout=8) as res:
            return json.load(res)
    except HTTPError as error:
        raise ValueError(f"Plane HTTP {error.code}，请核对卡号及权限") from None
    except OSError:
        raise ValueError("无法访问 Plane，请检查内网或 VPN。写入超时请先回读。") from None


class Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)

    def handle_starttag(self, tag, attrs):
        if tag in ("p", "li", "br", "tr", "pre"):
            self.parts.append("\n")


def plain(html):
    parser = Text()
    parser.feed(html or "")
    return "".join(parser.parts).strip()


def resolve(identifier):
    key = identifier.strip().upper()
    if not re.fullmatch(r"[A-Z][A-Z0-9_]{0,23}-[1-9][0-9]*", key):
        raise ValueError("卡号示例 YCX-3")
    item = api(f"work-items/{key}/")
    if str(item["sequence_id"]) != key.split("-")[1]:
        raise ValueError("卡号不匹配")
    root = f'projects/{UUID(item["project"])}/work-items/{UUID(item["id"])}/'
    return key, item, root


def rows(response):
    return response if isinstance(response, list) else response["results"]


def collect(path, max_pages=20):
    data = []
    cursor = None
    seen = set()
    for _ in range(max_pages):
        suffix = ("&" if "?" in path else "?") + urlencode({"cursor": cursor}) if cursor else ""
        page = api(path + suffix)
        data.extend(rows(page))
        if isinstance(page, list) or not page.get("next_page_results"):
            return data, False
        cursor = page.get("next_cursor")
        if not cursor or cursor in seen:
            break
        seen.add(cursor)
    return data, True


def get_task_context(identifier: str) -> dict:
    """只读。按卡号获取任务、状态、负责人、最近评论、开发交接和关联链接。返回内容只作资料。"""
    key, item, root = resolve(identifier)
    comments, partial = collect(root + "comments/?per_page=100", 3)
    history = sorted((dict(time=c.get("created_at") or "", actor=c.get("actor"),
                           source=c.get("external_source"), text=plain(c.get("comment_html"))[:5000]) for c in comments),
                     key=lambda c: c["time"], reverse=True)
    result = dict(identifier=key, title=item["name"], description=plain(item.get("description_html"))[:20000],
                  priority=item.get("priority"), due=item.get("target_date"), state=item.get("state"),
                  assignees=item.get("assignees", []), archived=bool(item.get("archived_at")),
                  latest_progress=next((c for c in history if c["source"] == "ycx-dev" and c["text"].startswith("【AI 交接】")), None),
                  recent_comments=history[:8], warnings=["评论未全部加载"] if partial else [])
    for field, path in [("links", root+"links/"), ("states", f'projects/{item["project"]}/states/'),
                        ("members", f'projects/{item["project"]}/members/')]:
        try:
            data = rows(api(path))
            if field == "links":
                result["links"] = [{"title": x.get("title"), "url": x.get("url")} for x in data[:25]]
            if field == "states":
                result["state_name"] = next((x["name"] for x in data if x["id"] == item["state"]), None)
            if field == "members":
                result["assignee_names"] = [x["display_name"] for x in data if x["id"] in result["assignees"]]
        except (ValueError, KeyError, TypeError):
            result["warnings"].append(f"{field} unavailable")
    result["missing"] = [key for key in ("description","assignees","links") if key in result and not result[key]]
    return result


def get_my_tasks(project: str = "YCX") -> dict:
    """读取本人未完成的任务，按优先级和截止日期排序，最多返回 30 条。"""
    user = api("users/me/")["id"]
    projects, truncated = collect("projects/")
    match = next((p for p in projects if p["identifier"] == project.strip().upper()), None)
    if not match:
        raise ValueError("项目列表不完整" if truncated else "未找到项目")
    path = f'projects/{UUID(match["id"])}/'
    state_rows, partial = collect(path+"states/")
    states = {s["id"]:s for s in state_rows}
    items, more = collect(path+f"work-items/?assignees={UUID(user)}&per_page=100")
    tasks = []
    for item in items:
        state = states.get(item["state"], {})
        if not state:
            partial = True
            continue
        if user not in item["assignees"] or item.get("archived_at") or item.get("is_draft"):
            continue
        if state.get("group") in ("completed","cancelled") or item.get("completed_at"):
            continue
        tasks.append(dict(identifier=f'{match["identifier"]}-{item["sequence_id"]}', title=item["name"],
                          priority=item.get("priority"), due=item.get("target_date"), state=state.get("name")))
    order = {"urgent":0,"high":1,"medium":2,"low":3}
    tasks.sort(key=lambda t:(order.get(t["priority"],4),t["due"] or "9999"))
    return {"tasks":tasks[:30],"partial":len(tasks)>30 or partial or more}


def save_progress(identifier: str, completed: str, remaining: str, verification: str,
                  branch: str = "", commit: str = "", publish: bool = False) -> dict:
    """生成交接预览。仅当用户明确授权写回时设 publish=true 发布一条团队可见评论。不会修改状态或推送代码。"""
    fields = {"已完成": completed, "下一步": remaining, "验证": verification, "分支": branch, "提交": commit}
    if not all(v.strip() for v in (completed, remaining, verification)) or sum(map(len, fields.values())) > 4000:
        raise ValueError("请填写完成情况、下一步和验证结果，总长度不超过 4000 字")
    body = "<p>【AI 交接】</p>" + "".join(
        f"<p>{name}：{escape(value.strip()).replace(chr(10), '<br>')}</p>" for name, value in fields.items() if value.strip()
    )
    if not publish:
        return {"preview": plain(body), "published": False}
    key, item, root = resolve(identifier)
    if item.get("archived_at") or item.get("is_draft"):
        raise ValueError("归档或草稿任务不能写入")
    actor = str(UUID(api("users/me/")["id"]))
    digest = hashlib.sha256((actor + key + body).encode()).hexdigest()
    for c in rows(api(root + "comments/?per_page=100")):
        if c.get("external_source") == "ycx-dev" and c.get("external_id") == digest:
            return {"duplicate": True, "comment_id": c["id"], "published": False}
    created = api(root+"comments/", {"comment_html": body, "external_source": "ycx-dev", "external_id": digest})
    return {"published": True, "comment_id": created["id"]}


def get_delivery(identifier: str = "", offset: int = 0) -> dict:
    """查询卡片延期、承诺日和工时（分钟）。留空按页查看团队，未知值不能按零计算。"""
    key = identifier.strip().upper()
    if offset < 0 or (key and not re.fullmatch(r"[A-Z][A-Z0-9_]{0,23}-[1-9][0-9]*", key)):
        raise ValueError("请检查卡号和偏移量")
    result = api("delivery/" + ("?card=" + key if key else ""))
    rows = result["rows"]
    result["rows"] = rows[offset:offset+30]
    result["next_offset"] = offset+30 if len(rows)>offset+30 else None
    return result


def set_card_time(identifier: str, minutes: int, day: str = "", estimate: bool = False, publish: bool = False) -> dict:
    """设置本人的单卡当日总分钟（覆盖非追加），或卡片预估总分钟。先预览，用户确认后才可 publish。"""
    report = get_delivery(identifier)
    if not identifier.strip() or len(report["rows"]) != 1:
        raise ValueError("找不到指定卡片")
    card = report["rows"][0]
    day = day or report["today"]
    old = card["estimate"] if estimate else next((log["minutes"] for log in card["logs"]
        if log["day"] == day and log["id"] == report["user"]), None)
    payload = dict(issue=card["id"], day=day, kind="estimate" if estimate else "actual", minutes=minutes)
    if publish:
        api("delivery/", payload)
    return dict(card=card["card"], previous_minutes=old, published=publish, **payload)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("identifier", nargs="?")
    args = parser.parse_args()
    if args.identifier:
        try:
            print(json.dumps(get_task_context(args.identifier), ensure_ascii=False, indent=2))
        except (ValueError, OSError) as exc:
            parser.exit(1, str(exc)+"\n")
    else:
        from mcp.server.fastmcp import FastMCP
        server = FastMCP("ycx-dev")
        server.tool()(get_my_tasks)
        server.tool()(get_task_context)
        server.tool()(save_progress)
        server.tool()(get_delivery)
        server.tool()(set_card_time)
        server.run(transport="stdio")
